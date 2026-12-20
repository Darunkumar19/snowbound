"""Storm generator and the shared event-driven simulator (plan sections 4, 6, 7).

Every engine runs through the same simulate() call, so all three see the same storm,
the same travel model and the same re-planning points (t = 0 and each job finish).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from .engines import DEFAULT_K, MAX_DEPTH, assign
from .graph import Graph
from .reach import cut_off_villages

# Closure rules. Mirror any change in benchmark/closure_rules.md and commit it BEFORE
# looking at benchmark results (plan section 7, step 1).
DEFAULT_RULES = {
    "blockProbability": 0.45,
    "clearMultiplierMin": 0.7,
    "clearMultiplierMax": 1.6,
}


@dataclass(frozen=True)
class Storm:
    seed: int
    blocked: frozenset
    clear_h: Mapping[str, float]


def generate_storm(graph: Graph, seed: int, rules: Optional[Mapping[str, float]] = None) -> Storm:
    r = {**DEFAULT_RULES, **(rules or {})}
    rng = random.Random(seed)
    blocked = set()
    clear: dict = {}
    for eid in graph.link_edge_ids:  # sorted, so a seed always gives the same storm
        roll = rng.random()
        mult = rng.uniform(r["clearMultiplierMin"], r["clearMultiplierMax"])
        clear[eid] = round(graph.edges[eid].clear_time_h * mult, 3)
        if roll < r["blockProbability"]:
            blocked.add(eid)
    return Storm(seed=seed, blocked=frozenset(blocked), clear_h=clear)


@dataclass
class Frame:
    t_h: float
    blocked: list
    cut_off: list
    assigned_edges: list
    machines: dict

    def to_dict(self) -> dict:
        return {
            "tH": round(self.t_h, 3),
            "blocked": self.blocked,
            "cutOff": self.cut_off,
            "assignedEdges": self.assigned_edges,
            "machines": self.machines,
        }


@dataclass
class SimResult:
    engine: str
    person_hours: float
    hours_to_restored: float
    stalled: bool
    frames: list = field(default_factory=list)


def simulate(
    graph: Graph,
    storm: Storm,
    engine: str,
    *,
    k: float = DEFAULT_K,
    max_depth=MAX_DEPTH,
    start_positions: Optional[Mapping[str, str]] = None,
    record_frames: bool = True,
    max_steps: int = 10_000,
    closed_hospitals: Iterable[str] = (),
) -> SimResult:
    """Run one engine on one storm until no village is cut off.

    person_hours = integral over time of cut-off population.
    hours_to_restored = time when no village is cut off (inf if the run stalls).
    """
    if start_positions is None:
        pos = {m.id: m.start_node for m in graph.machines.values()}
    else:
        pos = dict(start_positions)
    blocked = set(storm.blocked)
    jobs: dict = {}  # machine id -> (edge id, finish time, node the machine ends at)
    t = 0.0
    person_hours = 0.0
    frames = []

    for _ in range(max_steps):
        cut = cut_off_villages(graph, blocked, closed_hospitals)
        free = {mid: node for mid, node in pos.items() if mid not in jobs}
        if cut and free:
            new = assign(
                graph,
                engine,
                blocked=blocked,
                clear_h=storm.clear_h,
                free_machines=free,
                active_positions=pos.values(),
                in_progress=[job[0] for job in jobs.values()],
                closed_hospitals=closed_hospitals,
                k=k,
                max_depth=max_depth,
            )
            for a in new:
                jobs[a.machine_id] = (a.edge_id, t + a.travel_h + a.clear_h, a.to_node)
        if record_frames:
            frames.append(
                Frame(
                    t_h=t,
                    blocked=sorted(blocked),
                    cut_off=list(cut),
                    assigned_edges=sorted(job[0] for job in jobs.values()),
                    machines={
                        mid: {"atNode": node, "edgeId": jobs[mid][0] if mid in jobs else None}
                        for mid, node in sorted(pos.items())
                    },
                )
            )
        if not cut:
            return SimResult(engine, person_hours, t, False, frames)
        if not jobs:
            return SimResult(engine, person_hours, math.inf, True, frames)
        mid, (eid, finish, dest) = min(jobs.items(), key=lambda kv: (kv[1][1], kv[0]))
        population = sum(graph.nodes[v].population for v in cut)
        person_hours += population * (finish - t)
        t = finish
        blocked.discard(eid)
        pos[mid] = dest
        del jobs[mid]
    return SimResult(engine, person_hours, math.inf, True, frames)
