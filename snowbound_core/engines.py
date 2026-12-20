"""Dispatch engines: one shared assignment loop, three scoring rules (plan section 6).

All engines use the same frontier, travel model, no-double-booking rule and coverage
rule. They differ ONLY in how a (machine, frontier edge) pair is scored, so any
benchmark difference comes from the scoring.
"""

from __future__ import annotations

import hashlib
import heapq
import math
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Mapping

from .graph import Graph
from .reach import hospital_connected, is_open, machine_reachable, reachable, travel_hours

ENGINES = ("A", "B", "C")
# Benchmark-only reference: random choice among the same valid moves (same frontier and
# coverage rules). Not shown in the live demo or the replay.
RANDOM_ENGINE = "R"
ENGINE_NAMES = {
    "A": "Snowbound frontier heuristic",
    "B": "Nearest-first",
    "C": "Highest-population-first",
    "R": "Random valid choice",
}
# Tuned on seeds 0-49 with benchmark/run.py on the OSM graph (18 Dec 2026), then frozen.
# The live planner uses this value; re-tune only with a new full benchmark run.
DEFAULT_K = 0.2
CRIT_WEIGHT = 1.5
# The plan mentions a depth-5 bound on the downstream search. On a 25-30 node graph an
# unbounded search is cheap, and a bound can hide villages at the end of a long chain of
# junctions (population 0 everywhere within the bound), which would stall every engine.
# Set this to 5 to match the plan text exactly.
MAX_DEPTH = None


@dataclass(frozen=True)
class Region:
    nodes: frozenset
    population: int
    max_population: int
    critical: bool
    t_down: float


EMPTY_REGION = Region(frozenset(), 0, 0, False, 0.0)


@dataclass(frozen=True)
class Assignment:
    machine_id: str
    edge_id: str
    from_node: str
    to_node: str
    travel_h: float
    clear_h: float
    reconnects: tuple
    marginal_population: int
    score: float
    why: "dict | None" = None

    def to_contract(self) -> dict:
        out = {
            "machineId": self.machine_id,
            "edgeId": self.edge_id,
            "fromNode": self.from_node,
            "toNode": self.to_node,
            "etaStartMin": round(self.travel_h * 60),
            "etaClearedMin": round((self.travel_h + self.clear_h) * 60),
            "reconnects": list(self.reconnects),
            "marginalPopulation": self.marginal_population,
            "score": round(self.score, 3),
        }
        if self.why is not None:
            out["why"] = self.why  # extra field; contracts/plan.example.json is unchanged
        return out


def frontier_edges(graph: Graph, blocked: Iterable[str], R: set, exclude: Iterable[str] = ()) -> list:
    """Blocked edges with exactly one end in R, as (edge_id, inside_node, outside_node)."""
    excluded = set(exclude)
    out = []
    for eid in sorted(blocked):
        if eid in excluded:
            continue
        e = graph.edges.get(eid)
        if e is None or e.is_spine:
            continue
        u_in, v_in = e.u in R, e.v in R
        if u_in and not v_in:
            out.append((eid, e.u, e.v))
        elif v_in and not u_in:
            out.append((eid, e.v, e.u))
    return out


def downstream_region(
    graph: Graph,
    start: str,
    *,
    R: set,
    H: set,
    covered: set,
    blocked: "set | frozenset",
    clear_h: Mapping[str, float],
    max_depth=MAX_DEPTH,
) -> Region:
    """Everything beyond a frontier edge that is not in R and not already covered.

    The search crosses blocked and open edges alike: it measures what clearing this
    edge eventually unlocks. Villages already in H (for example next to a hospital in a
    closed pocket) count as population 0 because they are not cut off.
    """
    if start in R or start in covered:
        return EMPTY_REGION
    depth = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if max_depth is not None and depth[node] >= max_depth:
            continue
        for _eid, nb in graph.adj[node]:
            if nb in depth or nb in R or nb in covered:
                continue
            depth[nb] = depth[node] + 1
            queue.append(nb)
    nodes = frozenset(depth)
    cut = [graph.nodes[n] for n in nodes if graph.nodes[n].is_village and n not in H]
    t_down = _blocked_hours_inside(graph, nodes, blocked, clear_h)
    return Region(
        nodes=nodes,
        population=sum(n.population for n in cut),
        max_population=max((n.population for n in cut), default=0),
        critical=any(graph.nodes[n].is_critical and n not in H for n in nodes),
        t_down=t_down,
    )


def _blocked_hours_inside(graph: Graph, nodes, blocked, clear_h: Mapping[str, float]) -> float:
    """Clearing hours of the blocked roads with both ends in ``nodes``.

    Walks the region's own roads, not every blocked road, so it stays cheap on big graphs.
    Summed in road-id order so the result never depends on set iteration order.
    """
    inside = {
        eid
        for n in nodes
        for eid, nb in graph.adj[n]
        if nb in nodes and eid in blocked and not graph.edges[eid].is_spine
    }
    return sum(clear_h.get(eid, graph.edges[eid].clear_time_h) for eid in sorted(inside))


def reconnected_villages(graph: Graph, start: str, *, R: set, H: set, blocked: "set | frozenset") -> tuple:
    """Cut-off villages that join R as soon as the frontier edge into ``start`` opens."""
    seen = {start}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for eid, nb in graph.adj[node]:
            if nb in seen or nb in R or not is_open(graph.edges[eid], blocked):
                continue
            seen.add(nb)
            queue.append(nb)
    return tuple(sorted(n for n in seen if graph.nodes[n].is_village and n not in H))


def _random_score(key: str) -> float:
    """Repeatable pseudo-random score, so a seed always gives the same random run."""
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") / 2**64


def score(engine: str, k: float, region: Region, travel_h: float, clear_h: float, key: str = "") -> float:
    if engine == "A":
        weight = CRIT_WEIGHT if region.critical else 1.0
        return region.population * weight / (travel_h + clear_h + k * region.t_down)
    if engine == "B":
        return -travel_h
    if engine == "C":
        # Highest-population-first: the frontier edge leading to the largest cut-off
        # village; ties (several edges into the same region) go to the nearest machine.
        return float(region.max_population)
    if engine == RANDOM_ENGINE:
        return _random_score(key)
    raise ValueError(f"unknown engine {engine!r}")


def _clear_dist(graph: Graph, sources: Mapping[str, float], nodes: set, blocked, clear_h) -> dict:
    """Hours of clearing from the nearest source to each node, moving only inside ``nodes``."""
    dist = dict(sources)
    heap = [(d, n) for n, d in sources.items()]
    heapq.heapify(heap)
    while heap:
        d, n = heapq.heappop(heap)
        if d > dist.get(n, math.inf):
            continue
        for eid, nb in graph.adj[n]:
            if nb not in nodes:
                continue
            e = graph.edges[eid]
            nd = d + (clear_h.get(eid, e.clear_time_h) if not is_open(e, blocked) else 0.0)
            if nd < dist.get(nb, math.inf):
                dist[nb] = nd
                heapq.heappush(heap, (nd, nb))
    return dist


def second_front_region(
    graph: Graph,
    entry: str,
    entry_clear: float,
    *,
    R: set,
    H: set,
    fronts: Mapping[str, float],
    blocked,
    clear_h: Mapping[str, float],
    max_depth=MAX_DEPTH,
) -> Region:
    """The part of an already-covered pocket that this entry reaches before the existing fronts.

    A pocket (say a chain of villages with several blocked roads inside) is covered once
    one machine works on one way in. Without this, a free machine at another way in sits
    idle. Here each node of the pocket goes to whichever way in reaches it with fewer
    hours of clearing; only the nodes this entry wins count, so the two machines never
    claim the same villages.
    """
    full = downstream_region(graph, entry, R=R, H=H, covered=set(), blocked=blocked, clear_h=clear_h,
                             max_depth=max_depth)
    nodes = set(full.nodes)
    if not nodes:
        return EMPTY_REGION
    old_sources = {n: c for n, c in fronts.items() if n in nodes}
    if not old_sources:
        return EMPTY_REGION
    d_new = _clear_dist(graph, {entry: entry_clear}, nodes, blocked, clear_h)
    d_old = _clear_dist(graph, old_sources, nodes, blocked, clear_h)
    mine = frozenset(n for n in nodes if d_new.get(n, math.inf) < d_old.get(n, math.inf))
    cut = [graph.nodes[n] for n in mine if graph.nodes[n].is_village and n not in H]
    t_down = _blocked_hours_inside(graph, mine, blocked, clear_h)
    return Region(
        nodes=mine,
        population=sum(n.population for n in cut),
        max_population=max((n.population for n in cut), default=0),
        critical=any(graph.nodes[n].is_critical and n not in H for n in mine),
        t_down=t_down,
    )


def _way_out_hours(graph: Graph, H: set, blocked, clear_h: Mapping[str, float]) -> dict:
    """Fewest clearing hours from each node to a hospital-connected node (open roads cost 0)."""
    return _clear_dist(graph, {n: 0.0 for n in H}, set(graph.nodes), blocked, clear_h)


def assign(
    graph: Graph,
    engine: str,
    *,
    blocked: Iterable[str],
    clear_h: Mapping[str, float],
    free_machines: Mapping[str, str],
    active_positions: Iterable[str] = (),
    in_progress: Iterable[str] = (),
    closed_hospitals: Iterable[str] = (),
    k: float = DEFAULT_K,
    max_depth=MAX_DEPTH,
) -> list:
    """Greedy assignment shared by every engine.

    free_machines: machine id -> current node, for machines that can take a job now.
    active_positions: nodes of every working (not broken) machine, busy ones included.
    in_progress: edges already being cleared; never re-assigned, and their regions
    count as covered so no second machine is sent to the same villages.
    closed_hospitals: hospital nodes the dispatcher marked closed; villages that reach only
    those count as cut off.
    """
    if engine not in ENGINES and engine != RANDOM_ENGINE:
        raise ValueError(f"unknown engine {engine!r}")
    blocked = set(blocked)
    salt = ",".join(sorted(blocked))  # makes the random engine's picks depend on the situation
    in_progress = set(in_progress)
    H = hospital_connected(graph, blocked, closed_hospitals)
    # R is "places a machine can drive to from the always-open spine". A machine trapped behind
    # a road that blocked again sits in a pocket with no hospital link; counting that pocket as
    # reachable would hide the road out of it (both ends "reachable") and the pocket's villages.
    # Keeping R inside H restores the frontier. When R is already inside H, which holds whenever
    # no road re-blocks and no hospital closes (every Kullu benchmark storm), this changes nothing.
    R = machine_reachable(graph, blocked, list(active_positions) + list(free_machines.values())) & H

    # Regions are cached per plan: covering new nodes only changes the regions that contain
    # them, so the rest are reused. This keeps a plan fast on graphs with thousands of roads.
    regions: dict = {}

    def region_of(outside: str, covered: set) -> Region:
        r = regions.get(outside)
        if r is None:
            r = regions[outside] = downstream_region(
                graph, outside, R=R, H=H, covered=covered, blocked=blocked, clear_h=clear_h, max_depth=max_depth
            )
        return r

    covered: set = set()

    def cover(nodes) -> None:
        new = set(nodes) - covered
        if not new:
            return
        covered.update(new)
        for o in [o for o, r in regions.items() if o in new or not new.isdisjoint(r.nodes)]:
            del regions[o]

    fronts: dict = {}  # node just beyond a road being cleared -> clearing hours of that road
    for eid in sorted(in_progress):
        e = graph.edges.get(eid)
        if e is None:
            continue
        if (e.u in R) == (e.v in R):
            if e.u not in R:  # a trapped machine works its way out: its pocket is taken
                cover(reachable(graph, [e.u, e.v], blocked))
            continue
        outside = e.v if e.u in R else e.u
        cover(region_of(outside, covered).nodes)
        fronts[outside] = min(fronts.get(outside, math.inf), clear_h.get(eid, e.clear_time_h))

    travel = {
        mid: travel_hours(graph, blocked, node, graph.machines[mid].speed_kmh)
        for mid, node in free_machines.items()
    }
    # A free machine outside H (behind a road that blocked again, or cut off from every open
    # hospital) cannot reach the frontier. Its job is the first road on the cheapest way out
    # of its pocket, which reconnects the pocket's villages once the way out is clear.
    pockets = {mid: frozenset(reachable(graph, [node], blocked)) for mid, node in free_machines.items() if node not in H}
    way_out = _way_out_hours(graph, H, blocked, clear_h) if pockets else {}

    def trapped_candidates(free: Mapping[str, str], used: set) -> list:
        out = []
        for mid in sorted(m for m in free if m in pockets):
            pocket = pockets[mid]
            if not pocket.isdisjoint(covered):
                continue  # another machine already works on this pocket
            best = None
            for n in sorted(pocket):
                for eid, nb in graph.adj[n]:
                    if nb in pocket or eid not in blocked or eid in used or graph.edges[eid].is_spine:
                        continue
                    clear = clear_h.get(eid, graph.edges[eid].clear_time_h)
                    rest = way_out.get(nb, math.inf)
                    if best is None or (clear + rest, eid) < (best[0] + best[1], best[2]):
                        best = (clear, rest, eid, n, nb)
            if best is None or math.isinf(best[1]):
                continue
            clear, rest, eid, inside, outside = best
            cut = [graph.nodes[n] for n in pocket if graph.nodes[n].is_village and n not in H]
            region = Region(
                nodes=pocket,
                population=sum(v.population for v in cut),
                max_population=max((v.population for v in cut), default=0),
                critical=any(graph.nodes[n].is_critical for n in pocket),
                t_down=rest,
            )
            if region.population <= 0:
                continue
            t = travel[mid][inside]  # inside is in the machine's own pocket
            s = score(engine, k, region, t, clear, key=f"{salt}|{eid}|{mid}")
            out.append((-s, t, mid, eid, inside, outside, region, clear))
        return out

    free = dict(free_machines)
    used_edges = set(in_progress)
    out = []
    while free:
        candidates = []
        for eid, inside, outside in frontier_edges(graph, blocked, R, exclude=used_edges):
            region = region_of(outside, covered)
            if region.population <= 0:
                continue  # coverage rule: nothing new to reconnect through this edge
            clear = clear_h.get(eid, graph.edges[eid].clear_time_h)
            for mid in free:
                t = travel[mid].get(inside)
                if t is None:
                    continue
                s = score(engine, k, region, t, clear, key=f"{salt}|{eid}|{mid}")
                candidates.append((-s, t, mid, eid, inside, outside, region, clear))
        if pockets:
            candidates.extend(trapped_candidates(free, used_edges))
        if not candidates:
            # Second front: every way in leads to a pocket another machine already works
            # on. Open another way in where it reaches part of the pocket sooner, rather
            # than leave the machine idle while villages are cut off.
            for eid, inside, outside in frontier_edges(graph, blocked, R, exclude=used_edges):
                clear = clear_h.get(eid, graph.edges[eid].clear_time_h)
                region = second_front_region(graph, outside, clear, R=R, H=H, fronts=fronts, blocked=blocked,
                                             clear_h=clear_h, max_depth=max_depth)
                if region.population <= 0:
                    continue
                for mid in free:
                    t = travel[mid].get(inside)
                    if t is None:
                        continue
                    s = score(engine, k, region, t, clear, key=f"{salt}|{eid}|{mid}")
                    candidates.append((-s, t, mid, eid, inside, outside, region, clear))
        if not candidates:
            break
        # Highest score; ties go to the shorter trip, then machine id, then road id.
        neg_s, t, mid, eid, inside, outside, region, clear = min(candidates, key=lambda c: c[:4])
        trapped = mid in pockets and inside in pockets[mid]
        # The facts behind the choice, for the dashboard's "why" text. All come from the
        # numbers the score already used; nothing here changes the choice.
        others = sorted((c[1], c[2]) for c in candidates if c[3] == eid and c[2] != mid)
        why = {
            "critical": region.critical,
            "downstreamBlockedHours": round(region.t_down, 2),
            "runnerUpMachine": others[0][1] if others else None,
            "runnerUpStartMin": round(others[0][0] * 60) if others else None,
            "competingRoads": len({c[3] for c in candidates}) - 1,
        }
        if trapped:
            why["trappedWayOut"] = True  # the machine is cut off too; this road is its way out
            # The pocket reconnects when this road opens only if it leads straight to H.
            reconnects = tuple(sorted(n for n in region.nodes if graph.nodes[n].is_village)) if outside in H else ()
        else:
            reconnects = reconnected_villages(graph, outside, R=R, H=H, blocked=blocked)
        out.append(
            Assignment(
                machine_id=mid,
                edge_id=eid,
                from_node=inside,
                to_node=outside,
                travel_h=t,
                clear_h=clear,
                reconnects=reconnects,
                marginal_population=region.population,
                score=-neg_s,
                why=why,
            )
        )
        del free[mid]
        used_edges.add(eid)
        cover(region.nodes)
        if not trapped:
            fronts[outside] = min(fronts.get(outside, math.inf), clear)
    return out
