"""Authenticated email notification endpoints backed by SMTP and Supabase."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from assistant_api import AuthenticatedUser, _db_request, current_user
from fireguard_notifications import SMTPConfig, build_email, notification_config_status, send_email

logger = logging.getLogger("fireguard.notifications.api")
router = APIRouter(prefix="/api/notifications", tags=["notifications"])
fire_locks: dict[str, asyncio.Lock] = {}
test_attempts: dict[str, list[float]] = {}
test_attempts_lock = asyncio.Lock()


class FireNotificationRequest(BaseModel):
    detection_event_id: UUID


def _event_lock(event_id: str) -> asyncio.Lock:
    return fire_locks.setdefault(event_id, asyncio.Lock())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _send(config: SMTPConfig, message) -> None:
    try:
        send_email(config, message)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _history_for_user(user_id: UUID, limit: int = 50) -> list[dict]:
    return await _db_request(
        "GET", "fireguard_notifications",
        params={
            "user_id": f"eq.{user_id}",
            "select": "id,kind,status,source,confidence,recipient_masked,created_at,sent_at,error",
            "order": "created_at.desc", "limit": str(limit),
        },
    )


async def _record_failure(notification_id: str, user_id: UUID, message: str) -> None:
    await _db_request(
        "PATCH", "fireguard_notifications",
        params={"id": f"eq.{notification_id}", "user_id": f"eq.{user_id}"},
        body={"status": "failed", "error": message[:300]},
    )


async def _record_success(notification_id: str, user_id: UUID, sent_at: datetime) -> None:
    await _db_request(
        "PATCH", "fireguard_notifications",
        params={"id": f"eq.{notification_id}", "user_id": f"eq.{user_id}"},
        body={"status": "sent", "sent_at": _iso(sent_at), "error": None},
    )


async def _save_suppressed(user_id: UUID, event_key: str, event: dict, config: SMTPConfig,
                           existing: list[dict], message: str) -> None:
    if existing:
        await _db_request(
            "PATCH", "fireguard_notifications",
            params={"id": f"eq.{existing[0]['id']}", "user_id": f"eq.{user_id}"},
            body={"status": "suppressed", "error": message, "created_at": _iso(_now())},
        )
        return
    await _db_request(
        "POST", "fireguard_notifications",
        body={"id": str(uuid4()), "user_id": str(user_id), "detection_event_id": event_key,
              "kind": "fire", "status": "suppressed", "source": str(event.get("source") or "Other"),
              "confidence": max(0, min(1, float(event.get("confidence") or 0))),
              "recipient_masked": config.masked_recipient(), "error": message, "created_at": _iso(_now())},
        prefer="return=minimal",
    )


async def _claim_test_email(user_id: UUID) -> None:
    now = time.monotonic()
    async with test_attempts_lock:
        recent = [stamp for stamp in test_attempts.get(str(user_id), []) if now - stamp < 3600]
        if recent and now - recent[-1] < 60:
            raise HTTPException(status_code=429, detail="Wait 60 seconds before requesting another test email.")
        if len(recent) >= 5:
            raise HTTPException(status_code=429, detail="The test-email limit is five per hour for this account.")
        recent.append(now)
        test_attempts[str(user_id)] = recent

    cutoff = _iso(_now() - timedelta(hours=1))
    persisted = await _db_request(
        "GET", "fireguard_notifications",
        params={"user_id": f"eq.{user_id}", "kind": "eq.test", "created_at": f"gte.{cutoff}",
                "select": "created_at", "order": "created_at.desc", "limit": "5"},
    )
    if persisted:
        last = datetime.fromisoformat(str(persisted[0]["created_at"]).replace("Z", "+00:00"))
        if _now() - last < timedelta(seconds=60):
            raise HTTPException(status_code=429, detail="Wait 60 seconds before requesting another test email.")
    if len(persisted) >= 5:
        raise HTTPException(status_code=429, detail="The test-email limit is five per hour for this account.")


@router.get("/status")
async def notification_status(user: AuthenticatedUser = Depends(current_user)):
    config = notification_config_status()
    result = {
        **config,
        "provider": "SMTP",
        "history_available": True,
        "latest_status": None,
        "last_success_at": None,
    }
    try:
        rows = await _history_for_user(user.id, 50)
        result["latest_status"] = rows[0] if rows else None
        result["last_success_at"] = next((row.get("sent_at") for row in rows if row.get("status") == "sent"), None)
    except HTTPException as exc:
        logger.warning("Notification status history unavailable (%s)", exc.status_code)
        result["history_available"] = False
    return result


@router.get("/history")
async def notification_history(user: AuthenticatedUser = Depends(current_user)):
    try:
        return await _history_for_user(user.id)
    except HTTPException as exc:
        if exc.status_code == 503:
            raise HTTPException(status_code=503, detail="Notification history is unavailable. Apply the FireGuard notification database migration.") from exc
        raise


@router.post("/test")
async def send_test_email(user: AuthenticatedUser = Depends(current_user)):
    try:
        await _claim_test_email(user.id)
    except HTTPException as exc:
        if exc.status_code == 503:
            raise HTTPException(status_code=503, detail="Email rate limits are unavailable. Apply migration 004_email_notifications.sql and check Supabase connectivity.") from exc
        raise
    try:
        config = SMTPConfig.from_env()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    notification_id = str(uuid4())
    created_at = _now()
    await _db_request(
        "POST", "fireguard_notifications",
        body={"id": notification_id, "user_id": str(user.id), "kind": "test", "status": "pending",
              "recipient_masked": config.masked_recipient(), "created_at": _iso(created_at)},
        prefer="return=minimal",
    )
    try:
        message = build_email(
            subject="FIREGUARD AI — TEST EMAIL", title="Email notification test",
            source="Notification settings", confidence=None, detected_at=_iso(created_at), test=True,
        )
        await asyncio.to_thread(_send, config, message)
    except HTTPException as exc:
        await _record_failure(notification_id, user.id, exc.detail)
        raise
    sent_at = _now()
    await _record_success(notification_id, user.id, sent_at)
    return {"status": "sent", "recipient": config.masked_recipient(), "sent_at": _iso(sent_at)}


@router.post("/fire")
async def send_fire_notification(body: FireNotificationRequest, user: AuthenticatedUser = Depends(current_user)):
    detection_event_id = body.detection_event_id
    event_key = str(detection_event_id)
    async with _event_lock(str(user.id)):
        try:
            config = SMTPConfig.from_env()
        except ValueError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        rows = await _db_request(
            "GET", "detection_events",
            params={"id": f"eq.{event_key}", "user_id": f"eq.{user.id}",
                    "select": "id,type,source,detected_at,confidence", "limit": "1"},
        )
        if not rows or rows[0].get("type") != "fire":
            raise HTTPException(status_code=404, detail="A fire detection event for this account was not found.")
        event = rows[0]
        existing = await _db_request(
            "GET", "fireguard_notifications",
            params={"detection_event_id": f"eq.{event_key}", "user_id": f"eq.{user.id}",
                    "select": "id,status,created_at", "limit": "1"},
        )
        if existing and existing[0].get("status") == "sent":
            return {"status": "sent", "duplicate": True}
        if existing and existing[0].get("status") == "pending":
            try:
                created = datetime.fromisoformat(str(existing[0].get("created_at", "")).replace("Z", "+00:00"))
            except ValueError:
                created = _now() - timedelta(minutes=5)
            if _now() - created < timedelta(minutes=5):
                return {"status": "pending", "duplicate": True}

        if config.incident_reset_seconds > 0:
            reset_cutoff = _iso(_now() - timedelta(seconds=config.incident_reset_seconds))
            active_incident = await _db_request(
                "GET", "fireguard_notifications",
                params={"user_id": f"eq.{user.id}", "kind": "eq.fire",
                        "status": "in.(pending,sent,failed,suppressed)", "created_at": f"gte.{reset_cutoff}",
                        "select": "id,created_at", "order": "created_at.desc", "limit": "1"},
            )
            if active_incident:
                last_activity = datetime.fromisoformat(str(active_incident[0]["created_at"]).replace("Z", "+00:00"))
                remaining = max(0, config.incident_reset_seconds - int((_now() - last_activity).total_seconds()))
                await _save_suppressed(user.id, event_key, event, config, existing,
                                       "Suppressed because this fire is part of the active incident.")
                return {"status": "cooldown", "reason": "incident_active", "retry_after": remaining}

        cutoff = _iso(_now() - timedelta(seconds=config.cooldown_seconds))
        recent = await _db_request(
            "GET", "fireguard_notifications",
            params={"user_id": f"eq.{user.id}", "kind": "eq.fire", "status": "eq.sent",
                    "sent_at": f"gte.{cutoff}", "select": "id,sent_at", "order": "sent_at.desc", "limit": "1"},
        )
        if recent:
            await _save_suppressed(user.id, event_key, event, config, existing,
                                   "Suppressed by the configured fire-alert cooldown.")
            return {"status": "cooldown", "retry_after": config.cooldown_seconds,
                    "last_success_at": recent[0].get("sent_at")}

        if existing:
            notification_id = str(existing[0]["id"])
            await _db_request(
                "PATCH", "fireguard_notifications",
                params={"id": f"eq.{notification_id}", "user_id": f"eq.{user.id}"},
                body={"status": "pending", "error": None, "created_at": _iso(_now())},
            )
        else:
            notification_id = str(uuid4())
            await _db_request(
                "POST", "fireguard_notifications",
                body={"id": notification_id, "user_id": str(user.id), "detection_event_id": event_key,
                      "kind": "fire", "status": "pending", "source": str(event.get("source") or "Other"),
                      "confidence": max(0, min(1, float(event.get("confidence") or 0))),
                      "recipient_masked": config.masked_recipient(), "created_at": _iso(_now())},
                prefer="return=minimal",
            )
        source = {"Camera": "Live Camera", "Image": "Image Upload", "Video": "Video Analysis"}.get(
            str(event.get("source") or ""), str(event.get("source") or "Other"))
        message = build_email(
            subject="🚨 FIREGUARD AI — FIRE DETECTED", title="🚨 FIREGUARD AI — FIRE DETECTED",
            source=source, confidence=float(event.get("confidence") or 0),
            detected_at=str(event.get("detected_at") or "Time unavailable"),
        )
        try:
            await asyncio.to_thread(_send, config, message)
        except HTTPException as exc:
            await _record_failure(notification_id, user.id, exc.detail)
            raise
        sent_at = _now()
        await _record_success(notification_id, user.id, sent_at)
        logger.info("Accepted fire notification for account %s, event %s", user.id, event_key)
        return {"status": "sent", "duplicate": False, "sent_at": _iso(sent_at)}
