"""Tiny hand-checked graphs for unit tests. Expected values are worked out in comments."""

from __future__ import annotations

from snowbound_core.graph import load_graph


def node(id, *, pop=0, hospital=False, critical=False, depot=False, spine=False):
    return {
        "id": id, "name": id, "lat": 0.0, "lon": 0.0, "population": pop,
        "isHospital": hospital, "isCritical": critical, "isDepot": depot, "isSpine": spine,
    }


def edge(id, u, v, *, length=1.0, clear=1.0, spine=False):
    return {"id": id, "u": u, "v": v, "name": id, "aliases": [], "lengthKm": length,
            "clearTimeHours": clear, "isSpine": spine}


def machine(id, start, speed=10.0):
    return {"id": id, "aliases": [], "type": "JCB", "startNode": start, "speedKmh": speed}


def build(nodes, edges, machines):
    return load_graph({"version": 2, "nodes": nodes, "edges": edges, "machines": machines})


def pocket_graph():
    """A closed pocket that still has its own hospital.

    D(depot) == H1(hospital)   spine
    D --E_D_H2(blocked)-- H2(hospital) --E_H2_V2(open)-- V2(100)
                                       --E_H2_V3(blocked)-- V3(50)

    V2 is NOT cut off (open path to H2). Only V3 (50 people) is cut off.
    E_H2_V3 is not a frontier edge at t=0 (neither end is machine-reachable).
    One machine at D: clear E_D_H2 (1 h), then E_H2_V3 (1 h) -> 50 * 2 = 100 person-hours.
    """
    g = build(
        [node("D", depot=True, spine=True), node("H1", hospital=True, spine=True),
         node("H2", hospital=True), node("V2", pop=100), node("V3", pop=50)],
        [edge("S_D_H1", "D", "H1", spine=True), edge("E_D_H2", "D", "H2"),
         edge("E_H2_V2", "H2", "V2"), edge("E_H2_V3", "H2", "V3")],
        [machine("M1", "D")],
    )
    return g, {"E_D_H2", "E_H2_V3"}


def ring_graph(with_w=True):
    """Two blocked routes into the same village V, plus an optional separate village W.

    D(depot, hospital) -E1(1 km)- J1 -E3- V(1000) -E4- J2 -E2(2 km)- D;  D -E5(5 km)- W(200)
    All link edges blocked. The two routes reach the same region, so the coverage rule
    must stop a second machine going to V and send it to W instead.
    """
    nodes = [node("D", depot=True, hospital=True, spine=True), node("H", hospital=True, spine=True),
             node("J1"), node("J2"), node("V", pop=1000)]
    edges = [edge("S_D_H", "D", "H", spine=True), edge("E1", "D", "J1", length=1),
             edge("E2", "D", "J2", length=2), edge("E3", "J1", "V"), edge("E4", "J2", "V")]
    blocked = {"E1", "E2", "E3", "E4"}
    if with_w:
        nodes.append(node("W", pop=200))
        edges.append(edge("E5", "D", "W", length=5))
        blocked.add("E5")
    return build(nodes, edges, [machine("M1", "D"), machine("M2", "D")]), blocked


def crit_graph():
    """Criticality changes Engine A's pick; nearest-first ignores it.

    D(depot, hospital) -spine 1 km- A ; D -spine 2 km- B ; one machine at D, 10 km/h.
    A -E_A_V2- V2 (1000, not critical) ; B -E_B_V1- V1 (800, critical); clear 1 h each.
    Engine A: V2 1000/(0.1+1) = 909 ; V1 800*1.5/(0.2+1) = 1000 -> E_B_V1.
    Engine B: nearest inside node is A -> E_A_V2. Engine C: larger village -> E_A_V2.
    """
    g = build(
        [node("D", depot=True, hospital=True, spine=True), node("A", spine=True), node("B", spine=True),
         node("V1", pop=800, critical=True), node("V2", pop=1000)],
        [edge("S_D_A", "D", "A", length=1, spine=True), edge("S_D_B", "D", "B", length=2, spine=True),
         edge("E_A_V2", "A", "V2"), edge("E_B_V1", "B", "V1")],
        [machine("M1", "D")],
    )
    return g, {"E_A_V2", "E_B_V1"}
