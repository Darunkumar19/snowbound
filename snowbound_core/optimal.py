"""Best possible dispatch on small storms, by exhaustive search (benchmark only).

Same model as simulator.simulate: machines travel over open roads at their speed, clear
one blocked road at a time (clearing hours from the storm), and end at the far side.
Person-hours = integral of cut-off population over time. At each moment when machines
are free, the search tries every way to give each free machine a blocked road that has
one end reachable (the frontier), one machine per road, and also lets a machine wait for
the next event. It keeps the lowest person-hours found, with branch-and-bound pruning.

This is exact only inside those move rules, and only feasible for a few blocked roads,
so it is used for the "optimality gap" on small storms, never for the live plan.
"""

from __future__ import annotations

import math
from typing import Mapping, Optional

from .engines import frontier_edges
from .graph import Graph
from .reach import cut_off_villages, machine_reachable, travel_hours
from .simulator import Storm


def best_person_hours(graph: Graph, storm: Storm, *, node_limit: int = 2_000_000) -> Optional[float]:
    """Lowest person-hours over all dispatch orders, or None if the search is too big."""
    machines = sorted(graph.machines)
    speed = {m: graph.machines[m].speed_kmh for m in machines}
    pop = {v: graph.nodes[v].population for v in graph.village_ids}
    best = [math.inf]
    nodes = [0]

    def cut_pop(blocked) -> int:
        return sum(pop[v] for v in cut_off_villages(graph, blocked))

    def run(t: float, ph: float, blocked: frozenset, pos: Mapping[str, str], jobs: Mapping[str, tuple]) -> None:
        nodes[0] += 1
        if nodes[0] > node_limit:
            raise _TooBig
        if ph >= best[0]:
            return
        cp = cut_pop(blocked)
        if cp == 0:
            best[0] = ph
            return
        free = [m for m in machines if m not in jobs]
        if free:
            R = machine_reachable(graph, blocked, pos.values())
            taken = {j[0] for j in jobs.values()}
            options = [(eid, inside, outside) for eid, inside, outside in frontier_edges(graph, blocked, R)
                       if eid not in taken]
            if options:
                decide(t, ph, blocked, pos, dict(jobs), free, options, cp)
                return
        advance(t, ph, blocked, pos, jobs, cp)

    def decide(t, ph, blocked, pos, jobs, free, options, cp) -> None:
        """Give each free machine, in turn, one of the open options or let it wait."""
        if not free:
            if jobs:
                advance(t, ph, blocked, pos, jobs, cp)
            return
        m, rest = free[0], free[1:]
        reach = travel_hours(graph, blocked, pos[m], speed[m])
        taken = {j[0] for j in jobs.values()}
        for eid, inside, outside in options:
            if eid in taken or inside not in reach:
                continue
            finish = t + reach[inside] + storm.clear_h.get(eid, graph.edges[eid].clear_time_h)
            jobs[m] = (eid, finish, outside)
            decide(t, ph, blocked, pos, jobs, rest, options, cp)
            del jobs[m]
        decide(t, ph, blocked, pos, jobs, rest, options, cp)  # m waits

    def advance(t, ph, blocked, pos, jobs, cp) -> None:
        if not jobs:
            return  # stalled: nobody can move and villages are cut off
        m, (eid, finish, dest) = min(jobs.items(), key=lambda kv: (kv[1][1], kv[0]))
        new_jobs = {k: v for k, v in jobs.items() if k != m}
        new_pos = dict(pos)
        new_pos[m] = dest
        run(finish, ph + cp * (finish - t), blocked - {eid}, new_pos, new_jobs)

    start = {m: graph.machines[m].start_node for m in machines}
    try:
        run(0.0, 0.0, frozenset(storm.blocked), start, {})
    except _TooBig:
        return None
    return None if math.isinf(best[0]) else best[0]


class _TooBig(Exception):
    pass
