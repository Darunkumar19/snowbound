"""Public JSON shapes for the dashboard. Must match contracts/*.example.json.

Pure functions (no AWS), so tests/test_contracts.py can check them against the
contract files. Internally times are epoch milliseconds; the API returns ISO 8601 in
India time (+05:30), as the contracts show.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from .graph import Graph
from .reach import cut_off_villages
from .state import pending_voice_jobs, replan_pending, replan_stale

IST = timezone(timedelta(hours=5, minutes=30), "IST")
INTERNAL_PLAN_FIELDS = ("PK", "SK", "taskToken", "executionArn", "expiresAt", "plannedAtMs")


def iso(ms: Optional[int]) -> Optional[str]:
    if ms is None:
        return None
    return datetime.fromtimestamp(int(ms) / 1000, IST).isoformat(timespec="seconds")


def public_plan(plan: Optional[dict]) -> Optional[dict]:
    if not plan:
        return None
    out = {k: v for k, v in plan.items() if k not in INTERNAL_PLAN_FIELDS}
    planned = plan.get("plannedAtMs")
    out["plannedAt"] = iso(planned)
    if plan.get("status") == "PENDING" and planned is not None:
        out["approvalDeadline"] = iso(int(planned) + 1000 * int(plan.get("approvalTimeoutSeconds", 900)))
    return out


def public_note(note: dict) -> dict:
    out = {"ts": iso(note.get("createdAt")), "kind": note.get("kind"), "message": note.get("message")}
    for key in ("transcriptHi", "planId"):
        if note.get(key):
            out[key] = note[key]
    return out


def public_event(event: dict) -> dict:
    update = event.get("update") or {}
    return {
        "eventId": event["SK"].split("#", 1)[1],
        "roadId": update.get("road_id"),
        "machineId": update.get("machine_id"),
        "nodeId": update.get("node_id"),
        "status": update.get("status"),
        "transcriptHi": update.get("transcript"),
        "ts": iso(event.get("createdAt")),
        # Extra field (contracts/state.example.json is unchanged): "dashboard" when the
        # dispatcher pressed "Crew reports cleared" or closed a hospital, "voice" for a note
        # Transcribe read, "browser" for one the browser's speech recognition read, "typed"
        # for a note typed in, "sample" for a sample transcript.
        "source": update.get("source", "voice"),
    }


def state_view(
    graph: Graph,
    session_id: str,
    state: dict,
    now_ms: int,
    plan: Optional[dict],
    notes: list,
    events: list,
    benchmark: Optional[dict],
) -> dict:
    """GET /state body (contracts/state.example.json, plus a few extra fields)."""
    blocked = state.get("blockedEdges", [])
    return {
        "sessionId": session_id,
        "stormSeed": state.get("stormSeed"),
        "blockedEdges": blocked,
        "machines": state.get("machines", []),
        "cutOffVillages": cut_off_villages(graph, set(blocked), state.get("closedHospitals", [])),
        # Extra field (contracts/state.example.json is unchanged): hospitals the dispatcher closed.
        "closedHospitals": state.get("closedHospitals", []),
        "pendingVoiceJobs": pending_voice_jobs(state, now_ms),
        "replanPending": replan_pending(state, now_ms),
        "replanStale": replan_stale(state, now_ms),
        "approvalTimeoutSeconds": state.get("approvalTimeoutSeconds"),
        "currentPlan": public_plan(plan),
        "notes": [public_note(n) for n in notes],
        "events": [public_event(e) for e in events],
        "benchmark": benchmark,
        "lastResetAt": iso(state.get("lastResetAt")),
    }
