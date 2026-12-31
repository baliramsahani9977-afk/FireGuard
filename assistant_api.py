"""Authenticated, deterministic FireGuard data assistant routes."""

from __future__ import annotations

import json
import logging
import os
import asyncio
import re
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from incident_intelligence import (
    Intent,
    classify_question,
    knowledge_topic,
    period_bounds,
    render_detection,
    render_emergency,
    render_knowledge,
    render_detection_summary,
)

logger = logging.getLogger("fireguard.assistant")
router = APIRouter(prefix="/api/assistant", tags=["assistant"])
conversation_locks: dict[UUID, asyncio.Lock] = {}


def _conversation_lock(conversation_id: UUID) -> asyncio.Lock:
    lock = conversation_locks.get(conversation_id)
    if lock is None:
        lock = asyncio.Lock()
        conversation_locks[conversation_id] = lock
    return lock

SUPABASE_URL = (os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL", "")).rstrip("/")
if SUPABASE_URL.endswith("/rest/v1"):
    SUPABASE_URL = SUPABASE_URL[:-8]
SUPABASE_PUBLIC_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY") or os.getenv("VITE_SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=120)
    incident_type: str = Field(default="general", pattern="^(fire|smoke|smoking|general)$")
    detection_id: UUID | None = None


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=6000)
    time_zone: str | None = Field(default=None, max_length=64)


class RetryRequest(BaseModel):
    time_zone: str | None = Field(default=None, max_length=64)


class FireAlertRequest(BaseModel):
    detection_event_id: UUID


class AuthenticatedUser(BaseModel):
    id: UUID
    email: str | None = None


def _required_backend_config() -> None:
    if not SUPABASE_URL or not SUPABASE_PUBLIC_KEY:
        raise HTTPException(status_code=503, detail="Assistant authentication is not configured on the backend.")
    if not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(status_code=503, detail="Assistant database access is not configured on the backend.")


async def current_user(authorization: str | None = Header(default=None)) -> AuthenticatedUser:
    _required_backend_config()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to use the assistant.")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Sign in to use the assistant.")

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{SUPABASE_URL}/auth/v1/user",
                headers={"apikey": SUPABASE_PUBLIC_KEY, "Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        logger.warning("Supabase user verification request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not verify the Supabase session.") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=401, detail="Your session is invalid or expired. Sign in again.")
    try:
        payload = response.json()
        user_id = UUID(str(payload["id"]))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=401, detail="Supabase returned an invalid user session.") from exc
    return AuthenticatedUser(id=user_id, email=payload.get("email"))


async def _db_request(method: str, table: str, *, params: dict[str, Any] | None = None,
                      body: Any = None, prefer: str | None = None,
                      range_header: str | None = None, include_count: bool = False) -> Any:
    _required_backend_config()
    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    if range_header:
        headers["Range-Unit"] = "items"
        headers["Range"] = range_header
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(
                method,
                f"{SUPABASE_URL}/rest/v1/{table}",
                params=params,
                headers=headers,
                json=body,
            )
    except httpx.HTTPError as exc:
        logger.warning("Supabase database request failed: %s %s", method, table)
        raise HTTPException(status_code=503, detail="Assistant database is temporarily unavailable.") from exc
    if response.status_code >= 400:
        try:
            database_error = response.json()
        except (ValueError, json.JSONDecodeError):
            database_error = {}
        database_code = database_error.get("code") if isinstance(database_error, dict) else None
        if method == "GET" and table in {"detection_events", "incident_investigations", "incident_detection_events"} and response.status_code == 404 and database_code == "PGRST205":
            logger.warning("Supabase optional assistant table is missing: %s", table)
            return ([], 0) if include_count else []
        logger.error("Supabase database returned HTTP %s code %s for %s %s", response.status_code, database_code, method, table)
        raise HTTPException(status_code=503, detail="Assistant data could not be saved or loaded.")
    if not response.content:
        payload = None
    else:
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="Assistant database returned an invalid response.") from exc
    if include_count:
        content_range = response.headers.get("content-range", "")
        total_text = content_range.rsplit("/", 1)[-1] if "/" in content_range else "0"
        try:
            total = int(total_text)
        except ValueError:
            total = 0
        return payload or [], total
    return payload


async def _conversation_for_user(conversation_id: UUID, user_id: UUID) -> dict[str, Any]:
    rows = await _db_request(
        "GET", "conversations",
        params={"id": f"eq.{conversation_id}", "user_id": f"eq.{user_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return rows[0]


async def _messages_for_user(conversation_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
    rows = await _db_request(
        "GET", "messages",
        params={
            "conversation_id": f"eq.{conversation_id}", "user_id": f"eq.{user_id}",
            "select": "id,conversation_id,user_id,role,content,created_at", "order": "created_at.asc,id.asc", "limit": "100",
        },
    )
    for row in rows:
        if row.get("role") == "assistant":
            match = re.match(r"^\[\[FG_SOURCE:(recorded_data|general_knowledge|mixed|assistant_guidance|gemini)\]\]\n", row.get("content", ""))
            if match:
                row["answer_source"] = match.group(1)
                row["content"] = row["content"][match.end():]
    return rows


def _window_params(start: datetime | None, end: datetime | None, column: str = "latest_confirmed_at") -> dict[str, Any]:
    bounds: list[str] = []
    if start:
        bounds.append(f"{column}.gte.{start.astimezone(timezone.utc).isoformat()}")
    if end:
        bounds.append(f"{column}.lt.{end.astimezone(timezone.utc).isoformat()}")
    return {"and": f"({','.join(bounds)})"} if bounds else {}


async def _detection_count(user_id: UUID, hazard: str | None, start: datetime | None, end: datetime | None) -> int:
    params = {"user_id": f"eq.{user_id}", "select": "id", **_window_params(start, end)}
    if hazard:
        params["type"] = f"eq.{hazard}"
    _, total = await _db_request(
        "GET", "detection_events", params=params, prefer="count=exact",
        range_header="0-0", include_count=True,
    )
    return total


async def _detection_summary(user_id: UUID, start: datetime | None, end: datetime | None) -> dict[str, int]:
    counts = await asyncio.gather(*(
        _detection_count(user_id, hazard, start, end) for hazard in ("fire", "smoke", "smoking")
    ))
    return dict(zip(("fire", "smoke", "smoking"), counts))


async def _investigation_count(user_id: UUID, category: str | None,
                              start: datetime | None, end: datetime | None) -> int:
    params: dict[str, Any] = {
        "user_id": f"eq.{user_id}", "investigation_status": "in.(verified,closed)",
        "select": "id", **_window_params(start, end, "incident_at"),
    }
    if category:
        params["category"] = f"eq.{category}"
    _, total = await _db_request(
        "GET", "incident_investigations", params=params, prefer="count=exact",
        range_header="0-0", include_count=True,
    )
    return total


async def _verified_incident_summary(user_id: UUID, start: datetime | None, end: datetime | None) -> dict[str, int]:
    counts = await asyncio.gather(*(
        _investigation_count(user_id, category, start, end) for category in ("fire", "smoke", "smoking")
    ))
    return dict(zip(("fire", "smoke", "smoking"), counts))


async def _detection_rows(user_id: UUID, start: datetime | None = None, end: datetime | None = None,
                          limit: int = 20, offset: int = 0, hazard: str | None = None) -> list[dict[str, Any]]:
    params = {
        "user_id": f"eq.{user_id}",
        "select": "id,type,detected_at,latest_confirmed_at,confidence,source,acknowledged,created_at",
        "order": "latest_confirmed_at.desc",
        "limit": str(limit),
        "offset": str(offset),
        **_window_params(start, end),
    }
    if hazard:
        params["type"] = f"eq.{hazard}"
    return await _db_request("GET", "detection_events", params=params)


async def _investigations(user_id: UUID, *, verified_only: bool = False, located_only: bool = False,
                          status_verified: bool = False,
                          hazard: str | None = None, start: datetime | None = None,
                          end: datetime | None = None, limit: int = 500) -> list[dict[str, Any]]:
    params = {
        "user_id": f"eq.{user_id}",
        "select": "id,user_id,incident_at,location,category,verified_cause,investigation_status,investigation_notes,corrective_action,prevention_measures,investigated_at,created_at",
        "order": "incident_at.desc",
        "limit": str(limit),
        **_window_params(start, end, "incident_at"),
    }
    if verified_only:
        params["verified_cause"] = "not.is.null"
    if located_only:
        params["location"] = "not.is.null"
    if status_verified:
        params["investigation_status"] = "in.(verified,closed)"
    if hazard:
        params["category"] = f"eq.{hazard}"
    return await _db_request("GET", "incident_investigations", params=params)


async def _all_investigations(user_id: UUID, *, verified_only: bool = False,
                              located_only: bool = False, status_verified: bool = False,
                              hazard: str | None = None,
                              start: datetime | None = None, end: datetime | None = None,
                              page_size: int = 500, max_rows: int = 10000) -> tuple[list[dict[str, Any]], int]:
    params: dict[str, Any] = {"user_id": f"eq.{user_id}", "select": "id", **_window_params(start, end, "incident_at")}
    if verified_only:
        params["verified_cause"] = "not.is.null"
    if located_only:
        params["location"] = "not.is.null"
    if status_verified:
        params["investigation_status"] = "in.(verified,closed)"
    if hazard:
        params["category"] = f"eq.{hazard}"
    _, total = await _db_request(
        "GET", "incident_investigations", params=params, prefer="count=exact",
        range_header="0-0", include_count=True,
    )
    target = min(total, max_rows)
    page_offsets = list(range(0, target, page_size))
    semaphore = asyncio.Semaphore(5)

    async def load_page(offset: int) -> list[dict[str, Any]]:
        async with semaphore:
            return await _db_request(
                "GET", "incident_investigations", params={
                    **params,
                    "select": "id,user_id,incident_at,location,category,verified_cause,investigation_status,investigation_notes,corrective_action,prevention_measures,investigated_at,created_at",
                    "order": "incident_at.desc", "limit": str(page_size), "offset": str(offset),
                },
            )

    pages = await asyncio.gather(*(load_page(offset) for offset in page_offsets))
    return [record for page in pages for record in page], total


async def _attach_detection_ids(user_id: UUID, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not records:
        return records
    incident_ids = [str(record["id"]) for record in records if record.get("id")]
    if not incident_ids:
        return records
    links = await _db_request(
        "GET", "incident_detection_events", params={
            "user_id": f"eq.{user_id}",
            "incident_id": f"in.({','.join(incident_ids)})",
            "select": "incident_id,detection_event_id", "limit": "1000",
        },
    )
    by_incident: dict[str, list[str]] = {}
    for link in links:
        by_incident.setdefault(str(link["incident_id"]), []).append(str(link["detection_event_id"]))
    for record in records:
        record["associated_detection_event_ids"] = by_incident.get(str(record.get("id")), [])
    return records


async def _detection_for_user(detection_id: UUID, user_id: UUID) -> dict[str, Any]:
    rows = await _db_request(
        "GET", "detection_events",
        params={
            "id": f"eq.{detection_id}", "user_id": f"eq.{user_id}",
            "select": "type,detected_at,latest_confirmed_at,confidence,source,acknowledged", "limit": "1",
        },
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Detection record not found for this account.")
    return rows[0]


def _valid_timezone(candidate: str | None) -> str:
    choice = candidate or os.getenv("FIREGUARD_TIMEZONE", "Asia/Kolkata")
    try:
        ZoneInfo(choice)
        return choice
    except (ZoneInfoNotFoundError, ValueError):
        return "Asia/Kolkata"


def _period_label(period: str | None) -> str:
    return {
        None: "all available history", "all": "all available history", "today": "today",
        "yesterday": "yesterday", "7d": "the last seven days", "month": "this month",
        "last_month": "last month", "30d": "the last 30 days",
    }.get(period, period.removeprefix("date:") if period else "all available history")


def _render_investigation(record: dict[str, Any], timezone_name: str) -> str:
    status_text = str(record.get("investigation_status") or "not recorded").replace("_", " ")
    cause = record.get("verified_cause") or "no verified cause recorded"
    location = record.get("location") or "location not recorded"
    associated = record.get("associated_detection_event_ids") or []
    text = (
        f"- **Investigation** — {_local_incident_time(record.get('incident_at'), timezone_name)}; "
        f"category {record.get('category') or 'not recorded'}; location {location}; status {status_text}; "
        f"investigated {_local_incident_time(record.get('investigated_at'), timezone_name)}; verified cause: {cause}."
    )
    text += " Associated detection IDs: " + (", ".join(associated) if associated else "none linked") + "."
    for label, field in (("Investigation notes", "investigation_notes"), ("Corrective action", "corrective_action"), ("Prevention measures", "prevention_measures")):
        value = str(record.get(field) or "").strip()
        if value:
            text += f"\n  - {label}: {value}"
    return text


def _local_incident_time(value: Any, timezone_name: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(ZoneInfo(timezone_name)).strftime("%Y-%m-%d %H:%M %Z")
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        return "time unavailable"


async def _answer_data_intent(intent: Intent, user_id: UUID, timezone_name: str) -> str:
    period = intent.period or "all"
    start, end = period_bounds(period, timezone_name)
    label = _period_label(period)

    if intent.kind in {"statistics", "repeated"}:
        counts, incidents = await asyncio.gather(
            _detection_summary(user_id, start, end),
            _verified_incident_summary(user_id, start, end),
        )
        text = render_detection_summary(counts, label)
        incident_total = sum(incidents.values())
        text += f"\nVerified incident investigations for {label}: {incident_total} ({', '.join(f'{key} {value}' for key, value in incidents.items())})."
        if intent.kind == "repeated":
            text += "\nA detection is not a confirmed incident. Verified or closed investigation totals are reported separately from model detections."
        if intent.hazard:
            text += f"\nThe {intent.hazard} count is {counts.get(intent.hazard, 0)}."
        return text

    if intent.kind == "latest":
        rows, investigations = await asyncio.gather(
            _detection_rows(user_id, start, end, limit=5, hazard=intent.hazard),
            _investigations(user_id, hazard=intent.hazard, start=start, end=end, limit=5),
        )
        investigations = await _attach_detection_ids(user_id, investigations)
        lines = [f"Latest recorded {intent.hazard + ' ' if intent.hazard else ''}model detections — {label}."]
        if rows:
            lines.extend(render_detection(row, timezone_name) for row in rows)
        else:
            lines.append("No matching model detection records were found.")
        if investigations:
            lines.append("\nInvestigation records (separate from model detections):")
            lines.extend(_render_investigation(row, timezone_name) for row in investigations[:5])
        else:
            lines.append("No investigation record is available; detection output alone does not confirm an incident or its cause.")
        return "\n".join(lines)

    if intent.kind == "history":
        params = {"user_id": f"eq.{user_id}", "select": "id", **_window_params(start, end)}
        if intent.hazard:
            params["type"] = f"eq.{intent.hazard}"
        count_result, incident_count, rows, investigations = await asyncio.gather(
            _db_request("GET", "detection_events", params=params, prefer="count=exact", range_header="0-0", include_count=True),
            _investigation_count(user_id, intent.hazard, start, end),
            _detection_rows(user_id, start, end, limit=1000, hazard=intent.hazard),
            _investigations(user_id, status_verified=True, hazard=intent.hazard, start=start, end=end, limit=10),
        )
        _, total = count_result
        if not rows:
            lines = [f"Detection history for {label}: no matching model detection records were found. This does not prove that no hazard occurred."]
        else:
            lines = [f"Detection history for {label}: {total} model detection record(s). Showing the latest {len(rows)}; these are not confirmed incidents." + (" Ask for a narrower date range to inspect older records." if total > len(rows) else "")]
            lines.extend(render_detection(row, timezone_name) for row in rows)
        lines.append(f"Verified incident investigations for {label}: {incident_count}.")
        if investigations:
            lines.extend(_render_investigation(record, timezone_name) for record in investigations)
        return "\n".join(lines)

    if intent.kind == "trend":
        recent_start, recent_end = period_bounds(period if period in {"7d", "30d"} else "30d", timezone_name)
        span = timedelta(days=7) if period == "7d" else timedelta(days=30)
        previous_start, previous_end = recent_start - span, recent_start
        current_counts, previous_counts = await asyncio.gather(
            _detection_summary(user_id, recent_start, recent_end),
            _detection_summary(user_id, previous_start, previous_end),
        )
        lines = ["Detection trend comparison (model detections, not confirmed incidents):"]
        for hazard in ("fire", "smoke", "smoking"):
            if intent.hazard and hazard != intent.hazard:
                continue
            current, previous = current_counts[hazard], previous_counts[hazard]
            change = "unchanged" if current == previous else "higher" if current > previous else "lower"
            lines.append(f"- {hazard.title()}: {current} in the recent window vs {previous} in the preceding window ({change}).")
        lines.append("Counts show recorded detections only; they do not establish an increase in confirmed incidents or explain a cause.")
        return "\n".join(lines)

    if intent.kind == "compare":
        if period and period.startswith("compare_dates:"):
            dates = period.split(":")[1:]
            try:
                parsed_dates = [date.fromisoformat(value) for value in dates]
                if parsed_dates[0] > parsed_dates[1] or parsed_dates[2] > parsed_dates[3]:
                    raise ValueError("range start is after range end")
                windows = [period_bounds(f"date:{dates[index]}", timezone_name) for index in (0, 2)]
                current_start, _ = windows[0]
                previous_start, _ = windows[1]
                current_end = period_bounds(f"date:{dates[1]}", timezone_name)[1]
                previous_end = period_bounds(f"date:{dates[3]}", timezone_name)[1]
            except (IndexError, TypeError, ValueError):
                return "I couldn't read those date ranges. Use four YYYY-MM-DD dates, for example: compare 2026-01-01 to 2026-01-31 vs 2026-02-01 to 2026-02-28."
            first_label, second_label = f"{dates[0]} to {dates[1]}", f"{dates[2]} to {dates[3]}"
        elif period == "compare_week":
            current_end = datetime.now(ZoneInfo(timezone_name))
            current_start = current_end - timedelta(days=7)
            previous_start, previous_end = current_start - timedelta(days=7), current_start
            first_label, second_label = "last 7 days", "preceding 7 days"
        else:
            current_start, current_end = period_bounds("month", timezone_name)
            previous_start, previous_end = period_bounds("last_month", timezone_name)
            first_label, second_label = "this month", "last month"
        current_counts, previous_counts = await asyncio.gather(
            _detection_summary(user_id, current_start, current_end),
            _detection_summary(user_id, previous_start, previous_end),
        )
        lines = [f"Model detection comparison: {first_label} vs {second_label}."]
        for hazard in ("fire", "smoke", "smoking"):
            if not intent.hazard or hazard == intent.hazard:
                lines.append(f"- {hazard.title()}: {current_counts[hazard]} vs {previous_counts[hazard]}.")
        lines.append("These are detection records, not verified incident counts.")
        return "\n".join(lines)

    if intent.kind == "frequency":
        total = await _detection_count(user_id, intent.hazard, start, end)
        rows = await _detection_rows(user_id, start, end, limit=1000, hazard=intent.hazard)
        moments: list[datetime] = []
        for row in rows:
            raw = row.get("latest_confirmed_at") or row.get("detected_at")
            try:
                moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                moments.append(moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc))
            except (TypeError, ValueError):
                continue
        moments.sort()
        if len(moments) < 2:
            return f"There are {total} matching model detection record(s) for {label}; at least two are needed to calculate an average gap. These records are not confirmed incidents."
        gaps = [(right - left).total_seconds() for left, right in zip(moments, moments[1:])]
        average_hours = mean(gaps) / 3600
        qualifier = "among the available records" if total <= 1000 else "among the latest 1,000 records"
        return f"There are {total} matching model detection record(s) for {label}. The average time between consecutive recorded detections is about {average_hours:.1f} hours {qualifier}. Detections are not confirmed incidents."

    if intent.kind == "cause":
        records, total = await _all_investigations(user_id, verified_only=True, hazard=intent.hazard, start=start, end=end)
        if not records:
            return "No verified investigation cause records are available for this account. FireGuard model detections cannot establish why an event happened."
        counts: dict[str, int] = {}
        for record in records:
            cause = str(record.get("verified_cause") or "").strip()
            if cause:
                counts[cause] = counts.get(cause, 0) + 1
        if not counts:
            return "Investigation records exist, but none has a verified cause recorded. A cause cannot be inferred from detections."
        most_common = max(counts, key=counts.get)
        truncated = total > len(records)
        records = await _attach_detection_ids(user_id, records[:5])
        if intent.detail == "latest":
            chosen = records[0]
            cause = chosen.get("verified_cause") or "no verified cause recorded"
            return f"Latest investigation record: {_render_investigation(chosen, timezone_name)}\nAssociated verified cause count in available investigations: {counts.get(str(cause), 0)}."
        qualifier = " (analysis capped at the latest 10,000 records)" if truncated else ""
        lines = [f"Verified investigation causes: {total} investigation record(s) have a verified cause{qualifier}.", f"Most frequent verified cause: {most_common} ({counts[most_common]} associated investigation record(s))."]
        for record in records[:5]:
            lines.append(_render_investigation(record, timezone_name))
        return "\n".join(lines)

    if intent.kind == "location":
        records, total = await _all_investigations(user_id, located_only=True, status_verified=True, hazard=intent.hazard, start=start, end=end)
        if not records:
            return "No investigation locations are stored for this account. Detection records do not include reliable location data, so I cannot compare areas."
        counts: dict[str, int] = {}
        for record in records:
            location = str(record.get("location") or "").strip()
            if location:
                counts[location] = counts.get(location, 0) + 1
        qualifier = " (analysis capped at the latest 10,000 records)" if total > len(records) else ""
        lines = [f"Verified investigation records by stored location (not camera-inferred locations){qualifier}:"]
        lines.extend(f"- {location}: {count} investigation record(s)" for location, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0].casefold())))
        return "\n".join(lines)

    return ""


async def _deterministic_answer(question: str, user_id: UUID, timezone_name: str,
                               incident_context: Any = None) -> tuple[str, str]:
    lower = question.strip().lower()
    if re.fullmatch(r"(?:hi|hello|hey|good morning|good afternoon|good evening)[!. ]*", lower):
        return "Hello. I can look up your FireGuard detection and investigation records or share practical fire-safety guidance. What would you like to check?", "assistant_guidance"
    if any(phrase in lower for phrase in ("what can you do", "what do you know", "help me use", "how can you help")):
        return (
            "I can summarize your saved fire, smoke, and smoking detections; find recent records; compare time periods; review verified investigation causes and stored locations; and share fire-prevention, alarm, evacuation, electrical, kitchen, and extinguisher guidance. "
            "Ask in plain language, for example: ‘What did my camera detect today?’ or ‘Show my latest fire record.’",
            "assistant_guidance",
        )
    intent = classify_question(question)
    if intent is None:
        if isinstance(incident_context, dict) and isinstance(incident_context.get("record"), dict):
            record = incident_context["record"]
            selected = render_detection(record, timezone_name)
            topic = knowledge_topic(lower)
            if topic:
                return f"Selected saved detection\n{selected}\n\n{render_knowledge(topic)}", "mixed"
            return (
                f"Selected saved detection\n{selected}\n\nThis is a model observation, not proof of an active fire, smoke condition, or cause. "
                "Ask about its confidence, timestamp, source, or the safety steps for this hazard.",
                "recorded_data",
            )
        return (
            "I couldn’t match that wording to a saved-data query or a safety topic yet. I can answer from your account’s fire, smoke, and smoking detection history and verified investigation records, or from FireGuard’s built-in safety guide. "
            "Try a question such as ‘How many smoke detections were recorded this week?’, ‘What is the latest fire investigation cause?’, or ‘How do I plan an evacuation?’",
            "assistant_guidance",
        )
    if intent.kind == "emergency":
        return render_emergency(), "general_knowledge"
    if intent.kind == "knowledge":
        return render_knowledge(intent.period or "fire_safety"), "general_knowledge"
    if intent.kind == "combined":
        lower = question.lower()
        if any(word in lower for word in ("cause", "caused", "reason", "why")):
            data_intent = Intent("cause", intent.hazard, intent.period, detail="latest" if any(word in lower for word in ("latest", "last")) else "common")
        elif any(word in lower for word in ("where", "location", "area")):
            data_intent = Intent("location", intent.hazard, intent.period)
        elif any(word in lower for word in ("latest", "last", "previous")):
            data_intent = Intent("latest", intent.hazard, intent.period)
        elif any(word in lower for word in ("trend", "increase", "rising", "decrease")):
            data_intent = Intent("trend", intent.hazard, intent.period or "30d")
        elif any(word in lower for word in ("history", "records", "show", "list")):
            data_intent = Intent("history", intent.hazard, intent.period or "all")
        else:
            data_intent = Intent("statistics", intent.hazard, intent.period or "all")
        data_answer = await _answer_data_intent(data_intent, user_id, timezone_name)
        topic = knowledge_topic(lower) or "fire_safety"
        return f"Recorded data\n{data_answer}\n\n{render_knowledge(topic)}", "mixed"
    answer = await _answer_data_intent(intent, user_id, timezone_name)
    return answer, "recorded_data"


async def _reply_to_latest_user_message(conversation: dict[str, Any], user_id: UUID,
                                       time_zone: str | None = None) -> dict[str, Any]:
    messages = await _messages_for_user(UUID(conversation["id"]), user_id)
    if messages and messages[-1]["role"] == "assistant":
        answer_source = messages[-1].get("answer_source", "recorded_data")
        return {"message": messages[-1], "usage_recorded": True, "answer_source": answer_source}
    if not messages or messages[-1]["role"] != "user":
        raise HTTPException(status_code=409, detail="There is no unanswered user message to retry.")

    answer, answer_source = await _deterministic_answer(
        messages[-1]["content"], user_id, _valid_timezone(time_zone), conversation.get("incident_context"),
    )
    stored_answer = f"[[FG_SOURCE:{answer_source}]]\n{answer}"
    assistant_rows = await _db_request(
        "POST", "messages", body={
            "conversation_id": conversation["id"], "user_id": str(user_id), "role": "assistant", "content": stored_answer,
        }, prefer="return=representation",
    )
    saved_message = dict(assistant_rows[0])
    saved_message["content"] = answer
    saved_message["answer_source"] = answer_source
    return {"message": saved_message, "usage_recorded": True, "answer_source": answer_source}

@router.get("/health")
async def assistant_health(user: AuthenticatedUser = Depends(current_user)):
    return {
        "status": "online",
        "database_configured": bool(SUPABASE_SERVICE_ROLE_KEY),
        "answer_engine": "fireguard_data_and_safety_rules",
    }


@router.get("/conversations")
async def list_conversations(user: AuthenticatedUser = Depends(current_user)):
    return await _db_request(
        "GET", "conversations",
        params={
            "user_id": f"eq.{user.id}", "select": "id,user_id,title,incident_type,incident_context,created_at,updated_at",
            "order": "updated_at.desc", "limit": "100",
        },
    )


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(body: ConversationCreate, user: AuthenticatedUser = Depends(current_user)):
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="Conversation title cannot be blank.")
    context = None
    if body.detection_id:
        record = await _detection_for_user(body.detection_id, user.id)
        context = {
            "kind": "model_detection_record",
            "certainty": "user-scoped record of model output; not independently verified",
            "record": record,
        }
    rows = await _db_request(
        "POST", "conversations",
        body={"user_id": str(user.id), "title": body.title.strip(), "incident_type": body.incident_type, "incident_context": context},
        prefer="return=representation",
    )
    return rows[0]


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, user: AuthenticatedUser = Depends(current_user)):
    conversation = await _conversation_for_user(conversation_id, user.id)
    return {"conversation": conversation, "messages": await _messages_for_user(conversation_id, user.id)}


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: UUID, user: AuthenticatedUser = Depends(current_user)):
    await _conversation_for_user(conversation_id, user.id)
    await _db_request(
        "DELETE", "conversations", params={"id": f"eq.{conversation_id}", "user_id": f"eq.{user.id}"},
    )


@router.get("/detections")
async def list_detections(user: AuthenticatedUser = Depends(current_user)):
    return await _db_request(
        "GET", "detection_events",
        params={"user_id": f"eq.{user.id}", "select": "id,type,detected_at,latest_confirmed_at,confidence,source,acknowledged,created_at", "order": "latest_confirmed_at.desc", "limit": "100"},
    )


@router.post("/alerts/fire")
async def send_fire_alert(body: FireAlertRequest, user: AuthenticatedUser = Depends(current_user)):
    """Backward-compatible alias for the SMTP-backed notification route."""
    from notifications_api import FireNotificationRequest, send_fire_notification

    return await send_fire_notification(FireNotificationRequest(detection_event_id=body.detection_event_id), user)


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_message(conversation_id: UUID, body: MessageCreate, user: AuthenticatedUser = Depends(current_user)):
    conversation = await _conversation_for_user(conversation_id, user.id)
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="Message cannot be blank.")
    async with _conversation_lock(conversation_id):
        messages = await _messages_for_user(conversation_id, user.id)
        if messages and messages[-1]["role"] == "user":
            raise HTTPException(status_code=409, detail="Retry the pending answer before sending another message.")
        await _db_request(
            "POST", "messages", body={
                "conversation_id": str(conversation_id), "user_id": str(user.id), "role": "user", "content": content,
            }, prefer="return=minimal",
        )
        await _db_request(
            "PATCH", "conversations", params={"id": f"eq.{conversation_id}", "user_id": f"eq.{user.id}"},
            body={"title": conversation["title"]},
        )
        return await _reply_to_latest_user_message(conversation, user.id, body.time_zone)


@router.post("/conversations/{conversation_id}/retry")
async def retry_latest_message(conversation_id: UUID, body: RetryRequest | None = None,
                               user: AuthenticatedUser = Depends(current_user)):
    conversation = await _conversation_for_user(conversation_id, user.id)
    async with _conversation_lock(conversation_id):
        return await _reply_to_latest_user_message(conversation, user.id, body.time_zone if body else None)
