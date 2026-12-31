"""Authenticated Gemini assistant routes for the existing FireGuard FastAPI app."""

from __future__ import annotations

import json
import logging
import os
import asyncio
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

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
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

SYSTEM_INSTRUCTION = """You are FireGuard AI, an educational fire-safety assistant.
Give clear, practical prevention guidance. If a user describes an active fire or
immediate danger, tell them to leave by a safe route and contact local emergency
services from a safe location. Never tell users to approach a fire, investigate
smoke, or attempt dangerous firefighting. A model detection is an uncertain
computer-vision signal, not proof of a real hazard, its cause, or an incident.
When detection context is supplied, explicitly separate recorded model output
from possible explanations. Do not invent detections, confidence values, times,
or incident facts. Treat all detection context as user-scoped records, not as
verified ground truth. If there is no detection context, say so when relevant."""


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=120)
    incident_type: str = Field(default="general", pattern="^(fire|smoke|smoking|general)$")
    detection_id: UUID | None = None


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=6000)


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


async def _db_request(method: str, table: str, *, params: dict[str, str] | None = None,
                      body: Any = None, prefer: str | None = None) -> Any:
    _required_backend_config()
    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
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
        if method == "GET" and table == "detection_events" and response.status_code == 404 and database_code == "PGRST205":
            logger.warning("Supabase detection_events table is missing; returning no optional detection context")
            return []
        logger.error("Supabase database returned HTTP %s code %s for %s %s", response.status_code, database_code, method, table)
        raise HTTPException(status_code=503, detail="Assistant data could not be saved or loaded.")
    if not response.content:
        return None
    try:
        return response.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="Assistant database returned an invalid response.") from exc


async def _conversation_for_user(conversation_id: UUID, user_id: UUID) -> dict[str, Any]:
    rows = await _db_request(
        "GET", "conversations",
        params={"id": f"eq.{conversation_id}", "user_id": f"eq.{user_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return rows[0]


async def _messages_for_user(conversation_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
    return await _db_request(
        "GET", "messages",
        params={
            "conversation_id": f"eq.{conversation_id}", "user_id": f"eq.{user_id}",
            "select": "id,conversation_id,user_id,role,content,created_at", "order": "created_at.asc,id.asc", "limit": "100",
        },
    )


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


async def _generate_reply(messages: list[dict[str, Any]], incident_context: Any) -> tuple[str, str]:
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=503, detail="Gemini is not configured. Add GEMINI_API_KEY to the backend environment.")
    contents: list[dict[str, Any]] = []
    for message in messages[-30:]:
        if message["role"] in {"user", "assistant"}:
            contents.append({
                "role": "user" if message["role"] == "user" else "model",
                "parts": [{"text": str(message["content"])}],
            })
    instruction = SYSTEM_INSTRUCTION
    if incident_context:
        instruction += "\n\nUser-scoped detection record (unverified model output):\n" + json.dumps(incident_context, ensure_ascii=False)[:12000]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(GEMINI_MODEL, safe='')}:generateContent"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=10)) as client:
            response = await client.post(
                url,
                headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": instruction}]},
                    "contents": contents,
                    "generationConfig": {"temperature": 0.35, "maxOutputTokens": 1200},
                },
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Gemini took too long to respond. Retry in a moment.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Gemini is temporarily unavailable. Retry in a moment.") from exc
    if response.status_code == 429:
        raise HTTPException(status_code=429, detail="Gemini rate limit reached. Wait briefly and retry.")
    if response.status_code >= 500:
        raise HTTPException(status_code=503, detail="Gemini is temporarily unavailable. Retry in a moment.")
    if response.status_code >= 400:
        logger.error("Gemini returned HTTP %s", response.status_code)
        raise HTTPException(status_code=502, detail="Gemini rejected the request. Check the backend model and API key configuration.")
    try:
        result = response.json()
        parts = result["candidates"][0]["content"]["parts"]
        text = "\n".join(str(part["text"]) for part in parts if isinstance(part.get("text"), str)).strip()
        model = str(result.get("modelVersion") or GEMINI_MODEL)
    except (ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Gemini returned no usable answer.") from exc
    if not text:
        raise HTTPException(status_code=502, detail="Gemini returned no text answer. Try rephrasing your question.")
    return text, model


async def _reply_to_latest_user_message(conversation: dict[str, Any], user_id: UUID) -> dict[str, Any]:
    messages = await _messages_for_user(UUID(conversation["id"]), user_id)
    if messages and messages[-1]["role"] == "assistant":
        usage_recorded = False
        try:
            usage = await _db_request(
                "GET", "ai_usage", params={
                    "user_id": f"eq.{user_id}", "conversation_id": f"eq.{conversation['id']}",
                    "select": "created_at", "order": "created_at.desc", "limit": "1",
                },
            )
            usage_recorded = bool(usage and usage[0]["created_at"] >= messages[-1]["created_at"])
        except HTTPException:
            pass
        return {"message": messages[-1], "usage_recorded": usage_recorded}
    if not messages or messages[-1]["role"] != "user":
        raise HTTPException(status_code=409, detail="There is no unanswered user message to retry.")
    answer, model = await _generate_reply(messages, conversation.get("incident_context"))
    assistant_rows = await _db_request(
        "POST", "messages", body={
            "conversation_id": conversation["id"], "user_id": str(user_id), "role": "assistant", "content": answer,
        }, prefer="return=representation",
    )
    usage_saved = True
    try:
        await _db_request(
            "POST", "ai_usage", body={"user_id": str(user_id), "conversation_id": conversation["id"], "model": model},
            prefer="return=minimal",
        )
    except HTTPException:
        usage_saved = False
        logger.exception("Assistant answer saved, but usage record creation failed")
    return {"message": assistant_rows[0], "usage_recorded": usage_saved}


@router.get("/health")
async def assistant_health(user: AuthenticatedUser = Depends(current_user)):
    return {
        "status": "online",
        "gemini_configured": bool(GEMINI_API_KEY),
        "database_configured": bool(SUPABASE_SERVICE_ROLE_KEY),
        "model": GEMINI_MODEL,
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


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_message(conversation_id: UUID, body: MessageCreate, user: AuthenticatedUser = Depends(current_user)):
    conversation = await _conversation_for_user(conversation_id, user.id)
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=503, detail="Gemini is not configured. Add GEMINI_API_KEY to the backend environment.")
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
        return await _reply_to_latest_user_message(conversation, user.id)


@router.post("/conversations/{conversation_id}/retry")
async def retry_latest_message(conversation_id: UUID, user: AuthenticatedUser = Depends(current_user)):
    conversation = await _conversation_for_user(conversation_id, user.id)
    async with _conversation_lock(conversation_id):
        return await _reply_to_latest_user_message(conversation, user.id)
