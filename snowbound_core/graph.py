"""Road graph model, loader and contract validation (plan section 5, contracts/graph.json)."""

from __future__ import annotations

import json
import os
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_GRAPH_PATH = DATA_DIR / "kullu_valley_graph.json"
SUPPORTED_VERSIONS = {2}


def long_path(path: "str | Path") -> str:
    """Windows only: allow paths past the 260-character limit (deep checkouts)."""
    full = str(Path(path).resolve())
    if os.name == "nt" and len(full) >= 240 and not full.startswith("\\\\?\\"):
        return "\\\\?\\" + full
    return full


class GraphError(ValueError):
    """The graph breaks the contract in contracts/graph.json."""


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    lat: float
    lon: float
    population: int = 0
    is_hospital: bool = False
    is_critical: bool = False
    is_depot: bool = False
    is_spine: bool = False

    @property
    def is_village(self) -> bool:
        return self.population > 0 and not self.is_hospital


@dataclass(frozen=True)
class Edge:
    id: str
    u: str
    v: str
    name: str
    aliases: tuple
    length_km: float
    clear_time_h: float
    is_spine: bool = False

    def other(self, node_id: str) -> str:
        return self.v if node_id == self.u else self.u


@dataclass(frozen=True)
class Machine:
    id: str
    aliases: tuple
    type: str
    start_node: str
    speed_kmh: float


@dataclass
class Graph:
    nodes: dict
    edges: dict
    machines: dict
    adj: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.adj = {nid: [] for nid in self.nodes}
        for e in self.edges.values():
            if e.u in self.adj and e.v in self.adj:
                self.adj[e.u].append((e.id, e.v))
                self.adj[e.v].append((e.id, e.u))

    @property
    def village_ids(self) -> list:
        return sorted(n.id for n in self.nodes.values() if n.is_village)

    @property
    def link_edge_ids(self) -> list:
        return sorted(e.id for e in self.edges.values() if not e.is_spine)


def _node(raw: Mapping[str, Any]) -> Node:
    return Node(
        id=str(raw["id"]),
        name=str(raw.get("name", raw["id"])),
        lat=float(raw["lat"]),
        lon=float(raw["lon"]),
        population=int(raw.get("population", 0)),
        is_hospital=bool(raw.get("isHospital", False)),
        is_critical=bool(raw.get("isCritical", False)),
        is_depot=bool(raw.get("isDepot", False)),
        is_spine=bool(raw.get("isSpine", False)),
    )


def _edge(raw: Mapping[str, Any]) -> Edge:
    return Edge(
        id=str(raw["id"]),
        u=str(raw["u"]),
        v=str(raw["v"]),
        name=str(raw.get("name", raw["id"])),
        aliases=tuple(str(a) for a in raw.get("aliases", [])),
        length_km=float(raw["lengthKm"]),
        clear_time_h=float(raw["clearTimeHours"]),
        is_spine=bool(raw.get("isSpine", False)),
    )


def _machine(raw: Mapping[str, Any]) -> Machine:
    return Machine(
        id=str(raw["id"]),
        aliases=tuple(str(a) for a in raw.get("aliases", [])),
        type=str(raw.get("type", "")),
        start_node=str(raw["startNode"]),
        speed_kmh=float(raw["speedKmh"]),
    )


def _index(items: Iterable[Any], kind: str) -> dict:
    out: dict = {}
    for item in items:
        if item.id in out:
            raise GraphError(f"duplicate {kind} id {item.id!r}")
        out[item.id] = item
    return out


def _bfs(graph: Graph, sources: Iterable[str], passable: Callable[[Edge], bool]) -> set:
    start = list(sources)
    seen = set(start)
    queue = deque(start)
    while queue:
        node = queue.popleft()
        for eid, nb in graph.adj[node]:
            if nb not in seen and passable(graph.edges[eid]):
                seen.add(nb)
                queue.append(nb)
    return seen


def _validate(graph: Graph) -> None:
    if not graph.nodes:
        raise GraphError("graph has no nodes")
    for e in graph.edges.values():
        if e.u not in graph.nodes or e.v not in graph.nodes:
            raise GraphError(f"edge {e.id} references an unknown node")
        if e.u == e.v:
            raise GraphError(f"edge {e.id} is a self-loop")
        if e.length_km <= 0 or e.clear_time_h <= 0:
            raise GraphError(f"edge {e.id} needs lengthKm > 0 and clearTimeHours > 0")
    for m in graph.machines.values():
        if m.start_node not in graph.nodes:
            raise GraphError(f"machine {m.id} starts at unknown node {m.start_node}")
        if m.speed_kmh <= 0:
            raise GraphError(f"machine {m.id} needs speedKmh > 0")

    first = next(iter(graph.nodes))
    connected = _bfs(graph, [first], lambda _e: True)
    if len(connected) != len(graph.nodes):
        missing = sorted(set(graph.nodes) - connected)[:5]
        raise GraphError(f"graph is not connected; for example {missing}")

    # The always-open spine must hold the depots, the machines' start nodes and at least
    # one hospital. That guarantees R (machine-reachable) is a subset of H
    # (hospital-connected), which the engines rely on.
    spine_nodes = [n.id for n in graph.nodes.values() if n.is_spine]
    if not spine_nodes:
        raise GraphError("graph needs at least one spine node (isSpine)")
    spine = _bfs(graph, spine_nodes, lambda e: e.is_spine)
    for n in graph.nodes.values():
        if n.is_depot and n.id not in spine:
            raise GraphError(f"depot {n.id} must be on the spine")
    for m in graph.machines.values():
        if m.start_node not in spine:
            raise GraphError(f"machine {m.id} must start on the spine")
    if not any(n.is_hospital and n.id in spine for n in graph.nodes.values()):
        raise GraphError("at least one hospital must be on the always-open spine")


def load_graph(source: "str | Path | Mapping[str, Any]") -> Graph:
    if isinstance(source, Mapping):
        raw = source
    else:
        with open(long_path(source), encoding="utf-8") as fh:
            raw = json.load(fh)
    if raw.get("version") not in SUPPORTED_VERSIONS:
        raise GraphError(f"unsupported graph version {raw.get('version')!r}")
    try:
        nodes = _index((_node(n) for n in raw["nodes"]), "node")
        edges = _index((_edge(e) for e in raw["edges"]), "edge")
        machines = _index((_machine(m) for m in raw.get("machines", [])), "machine")
    except GraphError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise GraphError(f"malformed graph: {exc!r}") from exc
    graph = Graph(nodes, edges, machines)
    _validate(graph)
    return graph


@lru_cache(maxsize=None)
def load_default_graph() -> Graph:
    """The Kullu graph, or another valley's version-2 graph file named by SNOWBOUND_GRAPH."""
    return load_graph(os.environ.get("SNOWBOUND_GRAPH") or DEFAULT_GRAPH_PATH)
