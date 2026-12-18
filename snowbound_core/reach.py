"""Reachability (plan section 4).

H = hospital-connected set: nodes with an open path to any hospital. Used ONLY for
    "cut off" and the metrics.
R = machine-reachable set: spine, depots, machine positions and everything reachable
    from them over open edges. Used ONLY for frontier edges and travel times.
"""

from __future__ import annotations

import heapq
import math
from collections import deque
from typing import Iterable

from .graph import Edge, Graph


def is_open(edge: Edge, blocked: "set | frozenset") -> bool:
    return edge.is_spine or edge.id not in blocked


def reachable(graph: Graph, sources: Iterable[str], blocked: "set | frozenset") -> set:
    start = [s for s in sources if s in graph.nodes]
    seen = set(start)
    queue = deque(start)
    while queue:
        node = queue.popleft()
        for eid, nb in graph.adj[node]:
            if nb not in seen and is_open(graph.edges[eid], blocked):
                seen.add(nb)
                queue.append(nb)
    return seen


def hospital_connected(graph: Graph, blocked: "set | frozenset") -> set:
    return reachable(graph, (n.id for n in graph.nodes.values() if n.is_hospital), blocked)


def machine_reachable(graph: Graph, blocked: "set | frozenset", machine_nodes: Iterable[str] = ()) -> set:
    sources = [n.id for n in graph.nodes.values() if n.is_spine or n.is_depot]
    sources.extend(machine_nodes)
    return reachable(graph, sources, blocked)


def cut_off_villages(graph: Graph, blocked: "set | frozenset") -> list:
    h = hospital_connected(graph, blocked)
    return [v for v in graph.village_ids if v not in h]


def cut_off_population(graph: Graph, blocked: "set | frozenset") -> int:
    return sum(graph.nodes[v].population for v in cut_off_villages(graph, blocked))


def travel_hours(graph: Graph, blocked: "set | frozenset", start: str, speed_kmh: float) -> dict:
    """Shortest travel time (hours) from start to every node over open edges."""
    dist = {start: 0.0}
    heap = [(0.0, start)]
    while heap:
        d, node = heapq.heappop(heap)
        if d > dist.get(node, math.inf):
            continue
        for eid, nb in graph.adj[node]:
            edge = graph.edges[eid]
            if not is_open(edge, blocked):
                continue
            nd = d + edge.length_km / speed_kmh
            if nd < dist.get(nb, math.inf):
                dist[nb] = nd
                heapq.heappush(heap, (nd, nb))
    return dist
