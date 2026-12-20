"""Live-session state rules (plan sections 4 and 10). Pure functions over plain dicts.

Time model: the live session is driven by crew reports, not a clock. Approving a plan
marks machines ASSIGNED; an edge opens only when a crew note says it is cleared. Plan
ETAs are estimates computed when the plan was made.
"""

from __future__ import annotations

import math
from typing import Optional

from . import ids
from .engines import DEFAULT_K, assign
from .graph import Graph
from .reach import cut_off_villages
from .simulator import Storm, generate_storm, simulate

# Demo storm: chosen from the tuning seeds (0-49) with benchmark/run.py --find-demo, where
# Engine A beats both baselines on person-hours, and where E_BRIDGE_NAGGAR is blocked so the
# sample clips change the state. One favourable storm is a demo, not evidence; the benchmark
# on seeds 1000-1099 is the result, including the storms Engine A loses.
DEMO_STORM_SEED = 18
DEFAULT_APPROVAL_TIMEOUT_S = 900
MIN_APPROVAL_TIMEOUT_S = 15
MAX_APPROVAL_TIMEOUT_S = 900
VOICE_JOB_MAX_AGE_MS = 3 * 60 * 1000
REPLAN_MAX_AGE_MS = 2 * 60 * 1000


def demo_storm(graph: Graph, seed: int = DEMO_STORM_SEED) -> Storm:
    """The first storm from ``seed`` onward that cuts off at least one village."""
    for s in range(seed, seed + 500):
        storm = generate_storm(graph, s)
        if cut_off_villages(graph, storm.blocked):
            return storm
    raise RuntimeError("no storm cuts off a village; check the graph and closure rules")


def initial_state(graph: Graph, now_ms: int, seed: int = DEMO_STORM_SEED) -> dict:
    storm = demo_storm(graph, seed)
    return {
        "stormSeed": storm.seed,
        "blockedEdges": sorted(storm.blocked),
        "machines": [
            {"id": m.id, "status": "FREE", "atNode": m.start_node, "edgeId": None}
            for m in sorted(graph.machines.values(), key=lambda m: m.id)
        ],
        "pendingVoiceJobs": {},
        "approvalTimeoutSeconds": DEFAULT_APPROVAL_TIMEOUT_S,
        "lastResetAt": now_ms,
        "updatedAt": now_ms,
    }


def clamp_timeout(value: object) -> int:
    try:
        number = float(value)  # type: ignore[arg-type]
        n = int(number)  # "30.5" -> 30; nan and inf fall to the default
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_APPROVAL_TIMEOUT_S
    return max(MIN_APPROVAL_TIMEOUT_S, min(MAX_APPROVAL_TIMEOUT_S, n))


def engine_inputs(graph: Graph, state: dict) -> dict:
    machines = state.get("machines", [])
    return {
        "blocked": set(state.get("blockedEdges", [])),
        "clear_h": generate_storm(graph, int(state["stormSeed"])).clear_h,
        "free_machines": {m["id"]: m["atNode"] for m in machines if m["status"] == "FREE"},
        "active_positions": [m["atNode"] for m in machines if m["status"] != "BROKEN"],
        "in_progress": [m["edgeId"] for m in machines if m["status"] == "ASSIGNED" and m.get("edgeId")],
        "closed_hospitals": list(state.get("closedHospitals", [])),
    }


def estimate_metrics(graph: Graph, state: dict, k: float = DEFAULT_K) -> dict:
    """Simulated estimate from the current state (assigned machines treated as free)."""
    inputs = engine_inputs(graph, state)
    positions = {m["id"]: m["atNode"] for m in state.get("machines", []) if m["status"] != "BROKEN"}
    if not positions:
        return {"personHoursCutOff": None, "hoursToAccessRestored": None, "estimated": True}
    storm = Storm(int(state["stormSeed"]), frozenset(inputs["blocked"]), inputs["clear_h"])
    r = simulate(graph, storm, "A", k=k, start_positions=positions, record_frames=False,
                 closed_hospitals=inputs["closed_hospitals"])
    return {
        "personHoursCutOff": None if r.stalled else round(r.person_hours, 1),
        "hoursToAccessRestored": None if math.isinf(r.hours_to_restored) else round(r.hours_to_restored, 2),
        "estimated": True,
    }


def plan_for_state(graph: Graph, state: dict, k: float = DEFAULT_K) -> tuple:
    """(assignments as contract dicts, idle machine ids, estimated metrics) from Engine A."""
    inputs = engine_inputs(graph, state)
    assignments = assign(graph, "A", k=k, **inputs)
    idle = sorted(set(inputs["free_machines"]) - {a.machine_id for a in assignments})
    return [a.to_contract() for a in assignments], idle, estimate_metrics(graph, state, k)


def apply_crew_update(graph: Graph, state: dict, update: dict) -> tuple:
    """(new_state, None) if the update changes something, else (None, note_kind)."""
    status = update.get("status")
    road = update.get("road_id")
    machine_id = update.get("machine_id")
    blocked = set(state.get("blockedEdges", []))
    machines = [dict(m) for m in state.get("machines", [])]
    closed = set(state.get("closedHospitals", []))

    if status in ("HOSPITAL_CLOSED", "HOSPITAL_OPEN"):
        # Set by the dispatcher on the map, never by a voice note.
        node = graph.nodes.get(update.get("node_id") or "")
        if node is None or not node.is_hospital:
            return None, "UNCLEAR"
        if status == "HOSPITAL_CLOSED":
            open_left = [n for n in graph.nodes.values() if n.is_hospital and n.id not in closed | {node.id}]
            if node.id in closed or not open_left:
                return None, "NO_CHANGE"  # already closed, or it is the last open hospital
            closed.add(node.id)
        else:
            if node.id not in closed:
                return None, "NO_CHANGE"
            closed.discard(node.id)
        new_state = dict(state)
        new_state["closedHospitals"] = sorted(closed)
        return new_state, None

    if status == "CLEARED":
        if road not in blocked:
            return None, "NO_CHANGE"
        blocked.discard(road)
        edge = graph.edges[road]
        for m in machines:
            if m["status"] == "ASSIGNED" and m.get("edgeId") == road:
                m["status"] = "FREE"
                if m["atNode"] in (edge.u, edge.v):
                    m["atNode"] = edge.other(m["atNode"])
                m["edgeId"] = None
    elif status == "BLOCKED":
        if road in blocked or road not in graph.edges or graph.edges[road].is_spine:
            return None, "NO_CHANGE"
        blocked.add(road)
    elif status == "MACHINE_BROKEN":
        target = next((m for m in machines if m["id"] == machine_id), None)
        if target is None or target["status"] == "BROKEN":
            return None, "NO_CHANGE"
        target["status"] = "BROKEN"
        target["edgeId"] = None  # its road stays blocked; the re-plan may send another machine
    else:
        return None, "UNCLEAR"

    new_state = dict(state)
    new_state["blockedEdges"] = sorted(blocked)
    new_state["machines"] = machines
    return new_state, None


def apply_plan(state: dict, assignments: list) -> dict:
    """Mark the plan's machines ASSIGNED. Skips machines no longer FREE or roads already open."""
    machines = [dict(m) for m in state.get("machines", [])]
    by_id = {m["id"]: m for m in machines}
    blocked = set(state.get("blockedEdges", []))
    for a in assignments:
        m = by_id.get(a.get("machineId"))
        if m is None or m["status"] != "FREE" or a.get("edgeId") not in blocked:
            continue
        m.update(status="ASSIGNED", atNode=a["fromNode"], edgeId=a["edgeId"])
    new_state = dict(state)
    new_state["machines"] = machines
    return new_state


def pending_voice_jobs(state: dict, now_ms: int) -> list:
    jobs = state.get("pendingVoiceJobs") or {}
    return [
        eid
        for eid in sorted(jobs)
        if ids.valid_event_id(eid) and now_ms - ids.event_epoch_ms(eid) < VOICE_JOB_MAX_AGE_MS
    ]


def _replan_age(state: dict, now_ms: int) -> Optional[int]:
    since = state.get("replanPendingSince")
    return None if not since else now_ms - int(since)


def replan_pending(state: dict, now_ms: int) -> bool:
    age = _replan_age(state, now_ms)
    return age is not None and age < REPLAN_MAX_AGE_MS


def replan_stale(state: dict, now_ms: int) -> bool:
    age = _replan_age(state, now_ms)
    return age is not None and age >= REPLAN_MAX_AGE_MS
