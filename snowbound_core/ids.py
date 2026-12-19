"""Identifier formats shared by the API, the async functions and the dashboard (plan section 9)."""

from __future__ import annotations

import re
import secrets
import string
import time
from typing import Optional

SESSION_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
EVENT_RE = re.compile(r"^(\d{13})-([0-9a-z]{6})$")
PLAN_RE = re.compile(r"^p-(?:m-)?\d{13}-[0-9a-z]{6}$")
JOB_PREFIX = "snowbound_"
_ALPHABET = string.ascii_lowercase + string.digits


def valid_session(value: object) -> bool:
    return isinstance(value, str) and bool(SESSION_RE.match(value))


def valid_event_id(value: object) -> bool:
    return isinstance(value, str) and bool(EVENT_RE.match(value))


def valid_plan_id(value: object) -> bool:
    return isinstance(value, str) and bool(PLAN_RE.match(value))


def new_event_id(now_ms: Optional[int] = None) -> str:
    """<13-digit epoch ms>-<6 random lowercase alphanumerics>; sorts by time, no underscore."""
    ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    return f"{ms:013d}-" + "".join(secrets.choice(_ALPHABET) for _ in range(6))


def event_epoch_ms(event_id: str) -> int:
    match = EVENT_RE.match(event_id or "")
    if not match:
        raise ValueError(f"bad event id {event_id!r}")
    return int(match.group(1))


def job_name(session_id: str, event_id: str) -> str:
    if not valid_session(session_id) or not valid_event_id(event_id):
        raise ValueError("bad session or event id")
    return f"{JOB_PREFIX}{session_id}_{event_id}"


def parse_job_name(name: str) -> tuple:
    if not isinstance(name, str) or not name.startswith(JOB_PREFIX):
        raise ValueError(f"not a Snowbound job: {name!r}")
    session_id, sep, event_id = name[len(JOB_PREFIX):].partition("_")
    if not sep or not valid_session(session_id) or not valid_event_id(event_id):
        raise ValueError(f"bad Snowbound job name: {name!r}")
    return session_id, event_id


def plan_id_for_event(event_id: str) -> str:
    if not valid_event_id(event_id):
        raise ValueError(f"bad event id {event_id!r}")
    return f"p-{event_id}"


def manual_plan_id(now_ms: Optional[int] = None) -> str:
    """Same shape as an event plan id, so PLAN# keys sort by time whatever the trigger.

    The last character is "m" (manual). Older "p-m-..." ids still validate.
    """
    return f"p-{new_event_id(now_ms)[:-1]}m"
