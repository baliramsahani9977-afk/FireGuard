"""Deterministic, account-data-aware answers for the FireGuard assistant.

Detection rows are model observations. They are never presented as confirmed
incidents or evidence of cause; only verified investigation rows can support
cause statements.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


HAZARD_TERMS = {
    "fire": ("fire", "flame"),
    "smoke": ("smoke",),
    "smoking": ("smoking", "cigarette", "smoker"),
}


@dataclass(frozen=True)
class Intent:
    kind: str
    hazard: str | None = None
    period: str | None = None
    combined: bool = False
    detail: str | None = None


def _has(text: str, *terms: str) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text) for term in terms)


def _hazard(text: str) -> str | None:
    for category, terms in HAZARD_TERMS.items():
        if _has(text, *terms):
            return category
    return None


def classify_question(question: str) -> Intent | None:
    text = re.sub(r"\s+", " ", question.strip().lower())
    if not text:
        return None
    hazard = _hazard(text)
    safety = any(word in text for word in (
        "prevent", "prevention", "safety", "evacu", "alarm", "extinguisher",
        "electrical", "kitchen", "flammable", "inspection", "maintenance",
        "emergency", "workplace", "building", "risk", "smoking materials",
    ))
    data_terms = any(word in text for word in (
        "detection", "detected", "incident", "history", "record", "occurred",
        "happened", "latest", "last", "previous", "recent", "today", "month", "week", "feed", "alert", "alerts",
        "cause", "location", "area", "how many", "count", "frequency", "trend",
    ))
    if any(word in text for word in (
        "right now", "currently burning", "active fire", "there is a fire", "smoke in the building",
        "what should i do if there is a fire", "what do i do if there is a fire", "what should i do if there is smoke",
    )):
        return Intent("emergency", hazard)

    if _has(text, "what did", "what has") and _has(text, "camera", "detector", "model", "feed"):
        return Intent("latest", hazard, _period_hint(text))

    if safety and data_terms:
        return Intent("combined", hazard, _period_hint(text), True)
    if _has(text, "where", "location", "area") and (data_terms or hazard):
        return Intent("location", hazard, _period_hint(text))
    asks_cause = _has(text, "cause", "caused", "reason") or bool(re.search(r"\bcauses\b", text)) or (_has(text, "why") and data_terms)
    general_cause_question = any(phrase in text for phrase in ("common causes of fire", "common causes of fires", "common fire causes", "what causes fires generally"))
    if asks_cause and not general_cause_question:
        detail = "latest" if _has(text, "latest", "last", "most recent") else "common" if _has(text, "most common", "most frequent", "repeated") else "all"
        return Intent("cause", hazard, _period_hint(text), detail=detail)
    if _has(text, "repeat", "repeated", "repeats", "recurring", "same incident", "same hazard"):
        return Intent("repeated", hazard, _period_hint(text) or "all")
    if _has(text, "trend", "increasing", "increase", "decreasing", "decrease", "rising", "falling"):
        return Intent("trend", hazard, _period_hint(text) or "30d")
    if _has(text, "average gap", "how often", "how frequently", "frequency"):
        return Intent("frequency", hazard, _period_hint(text) or "all")
    if _has(text, "latest", "last", "previous", "recent", "most recent") and (hazard or data_terms):
        return Intent("latest", hazard, _period_hint(text))
    if "compare" in text or " versus " in f" {text} " or re.search(r"\bvs\.?\b", text):
        dates = re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", text)
        if len(dates) >= 4:
            period = "compare_dates:" + ":".join(dates[:4])
        else:
            period = "compare_month" if "month" in text else "compare_week" if "week" in text else "compare_month"
        return Intent("compare", hazard, period)
    if _has(text, "my") and _has(text, "detection", "detections", "alert", "alerts", "feed"):
        return Intent("history", hazard, _period_hint(text) or "all")
    if _has(text, "history", "records", "show", "list", "from", "on ", "last seven days", "last 7 days", "my detections", "my alerts", "all detections", "feed"):
        return Intent("history", hazard, _period_hint(text) or "all")
    if _has(text, "today", "this month", "monthly", "how many", "count", "total", "most frequently", "occurred"):
        return Intent("statistics", hazard, _period_hint(text))

    topic = knowledge_topic(text)
    return Intent("knowledge", period=topic) if topic else None


def _period_hint(text: str) -> str | None:
    explicit_date = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if explicit_date:
        return f"date:{explicit_date.group(1)}"
    if _has(text, "today"):
        return "today"
    if _has(text, "yesterday"):
        return "yesterday"
    if _has(text, "last seven days", "last 7 days", "past week", "last week"):
        return "7d"
    if _has(text, "this month", "monthly", "this calendar month"):
        return "month"
    if _has(text, "last month", "previous month"):
        return "last_month"
    return "all"


def period_bounds(period: str | None, timezone_name: str, now: datetime | None = None) -> tuple[datetime | None, datetime | None]:
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("Asia/Kolkata")
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    if period in (None, "all"):
        return None, None
    if period == "today":
        start_date = current.date()
        return datetime.combine(start_date, time.min, zone), datetime.combine(start_date + timedelta(days=1), time.min, zone)
    if period == "yesterday":
        start_date = current.date() - timedelta(days=1)
        return datetime.combine(start_date, time.min, zone), datetime.combine(start_date + timedelta(days=1), time.min, zone)
    if period == "7d":
        return current - timedelta(days=7), current
    if period == "month":
        start_date = current.date().replace(day=1)
        next_date = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        return datetime.combine(start_date, time.min, zone), datetime.combine(next_date, time.min, zone)
    if period == "last_month":
        this_month = current.date().replace(day=1)
        last_day = this_month - timedelta(days=1)
        return datetime.combine(last_day.replace(day=1), time.min, zone), datetime.combine(this_month, time.min, zone)
    if period and period.startswith("date:"):
        try:
            start_date = date.fromisoformat(period[5:])
        except ValueError:
            return None, None
        return datetime.combine(start_date, time.min, zone), datetime.combine(start_date + timedelta(days=1), time.min, zone)
    if period == "30d":
        return current - timedelta(days=30), current
    if period == "compare_week":
        end = current
        start = end - timedelta(days=7)
        return start, end
    if period == "compare_month":
        start_date = current.date().replace(day=1)
        next_date = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        return datetime.combine(start_date, time.min, zone), datetime.combine(next_date, time.min, zone)
    return None, None


def _local_time(value: Any, timezone_name: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(ZoneInfo(timezone_name)).strftime("%Y-%m-%d %H:%M %Z")
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        return "time unavailable"


def render_detection(record: dict[str, Any], timezone_name: str) -> str:
    return (
        f"- **{str(record.get('type', 'unknown')).title()} model detection** — "
        f"{_local_time(record.get('latest_confirmed_at') or record.get('detected_at'), timezone_name)}; "
        f"confidence {round(float(record.get('confidence') or 0) * 100)}%; "
        f"source {record.get('source') or 'not recorded'}. This is a model signal, not a confirmed incident."
    )


KNOWLEDGE: dict[str, dict[str, Any]] = {
    "common_causes": {
        "title": "Common fire risk factors",
        "explanation": "Common preventable risk factors include unattended cooking, damaged or overloaded electrical equipment, unsafe heating, and improperly discarded smoking materials. These are general examples, not conclusions about any FireGuard detection.",
        "steps": ["Keep ignition sources away from combustible materials.", "Repair or remove damaged electrical equipment from service and use qualified professionals.", "Follow appliance instructions and local fire codes."],
        "source": "USFA home fire prevention guidance: https://www.usfa.fema.gov/prevention/home-fires/",
    },
    "fire_safety": {
        "title": "Fire safety basics",
        "explanation": "A layered plan combines prevention, maintained alarms, clear exits, practice, and a prompt emergency response.",
        "steps": ["Keep ignition sources and combustible materials separated.", "Maintain alarms and fire protection equipment according to their instructions and local requirements.", "Plan and practice safe exits; if there is immediate danger, leave and contact local emergency services from a safe place."],
        "source": "U.S. Fire Administration: https://www.usfa.fema.gov/prevention/home-fires/",
    },
    "electrical": {
        "title": "Electrical fire prevention",
        "explanation": "Damaged cords, overloaded outlets or power strips, and heat-producing equipment near combustibles can create fire risk.",
        "steps": ["Do not use frayed, cracked, hot, or loose electrical equipment; arrange qualified repair or replacement.", "Avoid overloading outlets and power strips; use appliances as their manufacturers direct.", "Keep cords clear of pinch points and combustible coverings."],
        "source": "U.S. Fire Administration: https://www.usfa.fema.gov/prevention/home-fires/prevent-fires/appliance-and-electrical/",
    },
    "kitchen": {
        "title": "Kitchen fire prevention",
        "explanation": "Cooking needs close attention, especially when frying, grilling, broiling, or boiling.",
        "steps": ["Stay in the cooking area while active cooking needs supervision; turn the heat off if you leave.", "Keep towels, packaging, and other combustibles away from heat.", "If a fire is growing or the room is smoky, leave and call emergency services from safety. Do not move a pan with burning contents."],
        "source": "U.S. Fire Administration home fire safety: https://www.usfa.fema.gov/prevention/home-fires/",
    },
    "storage": {
        "title": "Flammable material storage",
        "explanation": "Storage requirements depend on the material, quantity, building, and local regulations.",
        "steps": ["Keep materials in labeled, compatible containers and away from heat, sparks, and ignition sources.", "Use approved storage cabinets and ventilation where required by the product instructions and local code.", "Keep exit routes clear and have trained staff handle spills or damaged containers."],
        "source": "OSHA fire prevention plan guidance: https://www.osha.gov/etools/evacuation-plans-procedures/emergency-standards/fire-prevention",
    },
    "smoking": {
        "title": "Smoking-material fire prevention",
        "explanation": "A smoking-related model detection does not prove a lit cigarette or a fire. Smoking materials can become an ignition risk when they contact combustible materials or are discarded before fully extinguished.",
        "steps": ["Follow site rules and use only designated smoking areas away from combustible materials.", "Use stable, noncombustible disposal containers and make sure smoking materials are fully extinguished before disposal.", "Keep matches and lighters away from children and ignition-sensitive materials."],
        "source": "U.S. Fire Administration fire prevention resources: https://www.usfa.fema.gov/prevention/",
    },
    "alarms": {
        "title": "Smoke alarms and smoke precautions",
        "explanation": "A camera smoke detection is not a substitute for a listed smoke alarm. A visual model can miss smoke or confuse it with steam, dust, or other scenes.",
        "steps": ["Install and maintain alarms according to local requirements and the manufacturer’s instructions.", "Test alarms on the schedule required by the manufacturer or local authority; replace them at end of life.", "Never disable an alarm because of cooking or steam. Use the approved hush function if provided and investigate safely."],
        "source": "U.S. Fire Administration smoke alarm guidance: https://www.usfa.fema.gov/prevention/home-fires/prepare-for-fire/smoke-alarms/",
    },
    "evacuation": {
        "title": "Fire evacuation basics",
        "explanation": "If an alarm sounds or there is an active fire, people should prioritize getting to safety using a safe route.",
        "steps": ["Know at least two ways out where possible and agree on an outside meeting point.", "Leave promptly by a safe route, close doors behind you if safe, and do not re-enter.", "Call local emergency services from a safe location and follow responders’ instructions."],
        "source": "Ready.gov fire escape planning: https://www.ready.gov/plan-form",
    },
    "extinguisher": {
        "title": "Portable extinguisher awareness",
        "explanation": "An extinguisher is not a substitute for evacuation, an alarm, or emergency response. The correct extinguisher depends on the fire class and local guidance.",
        "steps": ["Only a trained adult should consider using one on a small, contained fire when everyone is evacuating, emergency services are called, and a clear escape route remains.", "If the fire grows, smoke fills the area, or the extinguisher does not work promptly, leave immediately.", "Use only an extinguisher rated for the specific fire type and follow its instructions."],
        "source": "NFPA home extinguisher safety: https://www.nfpa.org/education-and-research/home-fire-safety/home-fire-extinguishers",
    },
    "emergency": {
        "title": "Emergency response",
        "explanation": "If there is an active fire, heavy smoke, or immediate danger, leave first and get help from a safe place.",
        "steps": ["Warn others if it is safe to do so and use a safe exit route.", "Call the local emergency number from outside or another safe location.", "Do not approach the hazard or re-enter until authorities say it is safe."],
        "source": "NFPA fire response guidance: https://www.nfpa.org/education-and-research/home-fire-safety/home-fire-extinguishers",
    },
    "inspection": {
        "title": "Fire prevention inspections and maintenance",
        "explanation": "A prevention plan should identify ignition sources, combustible materials, safeguards, responsible owners, and maintenance needs.",
        "steps": ["Inspect hazards and egress routes on a documented schedule appropriate to the site.", "Track corrective work with an owner and completion date.", "Have alarms, electrical systems, and extinguishing equipment inspected by qualified people according to applicable rules."],
        "source": "OSHA fire prevention plan: https://www.osha.gov/etools/evacuation-plans-procedures/emergency-standards/fire-prevention",
    },
    "repeated": {
        "title": "Preventing repeated hazards",
        "explanation": "Repeated model detections can indicate a location or process worth reviewing, but detections alone do not establish repeated incidents or their cause.",
        "steps": ["Confirm each record and its timestamp and source.", "Review only verified investigation records for causes and corrective actions.", "Inspect relevant equipment or practices using qualified staff and document follow-up."],
        "source": "U.S. Fire Administration prevention resources: https://www.usfa.fema.gov/prevention/",
    },
}


def knowledge_topic(text: str) -> str | None:
    if "alarm" in text and any(term in text for term in ("respond", "sounds", "goes off", "hear")):
        return "evacuation"
    rules = (
        ("electrical", ("electrical", "outlet", "wiring", "cord", "power strip")),
        ("kitchen", ("kitchen", "cooking", "stove", "grease")),
        ("storage", ("flammable", "fuel storage", "chemical storage", "combustible storage")),
        ("smoking", ("smoking", "cigarette", "smoker", "smoking material")),
        ("alarms", ("smoke alarm", "smoke detector", "alarm", "smoke precaution")),
        ("evacuation", ("evacuat", "escape plan", "exit route", "fire drill")),
        ("extinguisher", ("extinguisher", "put out a fire", "fire equipment")),
        ("emergency", ("emergency", "respond to a fire", "active fire")),
        ("inspection", ("inspection", "maintenance", "workplace", "building safety", "fire prevention plan")),
        ("repeated", ("repeated hazard", "recurring hazard", "repeat prevention")),
        ("common_causes", ("common fire causes", "common causes of fire", "common causes of fires", "what causes fires generally", "why do fires start", "what starts fires")),
    )
    for topic, words in rules:
        if any(word in text for word in words):
            return topic
    if any(word in text for word in ("fire safety", "fire prevention", "prevent fire", "safety recommendation")):
        return "fire_safety"
    return None


def render_knowledge(topic: str) -> str:
    entry = KNOWLEDGE[topic]
    bullets = "\n".join(f"- {step}" for step in entry["steps"])
    return (
        f"General safety guidance — {entry['title']}\n\n{entry['explanation']}\n\n"
        f"Recommended precautions:\n{bullets}\n\n{entry['source']}\n"
        "This is general education, not a finding about a specific detection or incident."
    )


def render_emergency() -> str:
    return (
        "Immediate danger: leave by a safe route now, warn others only if safe, and call your local emergency services from a safe location. "
        "Do not approach the fire or smoke, try to investigate, or re-enter the building. Follow emergency responders’ instructions."
    )


def render_detection_summary(counts: dict[str, int], period_label: str) -> str:
    total = sum(counts.values())
    if not total:
        return f"Recorded detection summary for {period_label}: no matching detection records were found. This does not prove that no hazard occurred."
    most = max(counts, key=counts.get)
    lines = [
        f"Recorded detection summary for {period_label} — {total} model detection record(s). These are not confirmed incidents.",
        f"- Fire detections: {counts.get('fire', 0)}",
        f"- Smoke detections: {counts.get('smoke', 0)}",
        f"- Smoking detections: {counts.get('smoking', 0)}",
        f"- Most frequent type: {most.title()} ({counts.get(most, 0)})",
    ]
    return "\n".join(lines)

