"""The planner on bigger graphs: many hospitals, closed hospitals, trapped machines, speed.

The small graphs are hand-checked (expected values in comments). The big ones are the
SYNTHETIC generator from scripts/scale_test.py, not real roads.
"""

import importlib.util
import time
from pathlib import Path

from graphs import build, edge, machine, node

from snowbound_core.engines import ENGINES, assign
from snowbound_core.graph import load_graph
from snowbound_core.reach import cut_off_villages
from snowbound_core.simulator import Storm, generate_storm, simulate

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("scale_test", ROOT / "scripts" / "scale_test.py")
scale_test = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scale_test)


def _nested_pockets():
    # D (depot, spine) - H1 (hospital, spine). D -Y- P1 -X- P2. Both machines sit in P2,
    # behind two blocked roads. Nobody can reach the frontier road Y from the spine.
    return build(
        [node("D", depot=True, spine=True), node("H1", hospital=True, spine=True),
         node("P1", pop=200), node("P2", pop=300)],
        [edge("E_DH", "D", "H1", spine=True), edge("Y", "D", "P1", clear=1.0), edge("X", "P1", "P2", clear=2.0)],
        [machine("M1", "D"), machine("M2", "D")],
    )


def test_every_machine_trapped_digs_its_way_out_instead_of_stalling():
    g = _nested_pockets()
    blocked = {"X", "Y"}
    clear = {"X": 2.0, "Y": 1.0}
    for engine in ENGINES:
        plan = assign(g, engine, blocked=blocked, clear_h=clear, free_machines={"M1": "P2", "M2": "P2"},
                      active_positions=["P2", "P2"])
        # One machine takes the only way out of the pocket (X); the other has nothing to add.
        assert [a.edge_id for a in plan] == ["X"], engine
        assert plan[0].reconnects == ()  # X leads to P1, which is still cut off
        res = simulate(g, Storm(0, frozenset(blocked), clear), engine,
                       start_positions={"M1": "P2", "M2": "P2"}, record_frames=False)
        assert not res.stalled, engine
        # P1 and P2 cut off until X (2 h) and then Y (1 h) are cleared: 500 * 3 = 1500.
        assert res.person_hours == 1500 and res.hours_to_restored == 3.0, engine


def _two_hospitals():
    # Spine: D - H1. Off the spine: V (village) - H2 (hospital) by an open road, and H2 - D
    # by road B, blocked. With H2 open, V reaches a hospital; close H2 and V is cut off.
    return build(
        [node("D", depot=True, spine=True), node("H1", hospital=True, spine=True),
         node("H2", hospital=True), node("V", pop=500)],
        [edge("E_DH", "D", "H1", spine=True), edge("B", "D", "H2", clear=2.0), edge("E_V", "V", "H2")],
        [machine("M1", "D")],
    )


def test_closing_a_hospital_cuts_off_the_villages_that_relied_on_it_and_the_plan_reacts():
    g = _two_hospitals()
    assert cut_off_villages(g, {"B"}) == []
    assert cut_off_villages(g, {"B"}, closed_hospitals=["H2"]) == ["V"]
    for engine in ENGINES:
        assert assign(g, engine, blocked={"B"}, clear_h={"B": 2.0}, free_machines={"M1": "D"},
                      active_positions=["D"]) == []
        plan = assign(g, engine, blocked={"B"}, clear_h={"B": 2.0}, free_machines={"M1": "D"},
                      active_positions=["D"], closed_hospitals=["H2"])
        assert [(a.machine_id, a.edge_id, a.reconnects) for a in plan] == [("M1", "B", ("V",))], engine
        res = simulate(g, Storm(0, frozenset({"B"}), {"B": 2.0}), engine, record_frames=False,
                       closed_hospitals=["H2"])
        assert not res.stalled and res.person_hours == 1000, engine  # 500 people for 2 h


def test_closing_the_spine_hospital_sends_machines_toward_the_one_still_open():
    # H1 (the spine hospital) closes. Village S on the spine now reaches no open hospital; the
    # only one left, H2, is behind blocked road B. The machine on the spine is "trapped" in
    # the spine pocket and clears B, its way out to H2.
    g = build(
        [node("D", depot=True, spine=True), node("H1", hospital=True, spine=True),
         node("S", pop=400, spine=True), node("H2", hospital=True)],
        [edge("E_DH", "D", "H1", spine=True), edge("E_DS", "D", "S", spine=True), edge("B", "D", "H2", clear=3.0)],
        [machine("M1", "D")],
    )
    assert cut_off_villages(g, {"B"}, closed_hospitals=["H1"]) == ["S"]
    for engine in ENGINES:
        plan = assign(g, engine, blocked={"B"}, clear_h={"B": 3.0}, free_machines={"M1": "D"},
                      active_positions=["D"], closed_hospitals=["H1"])
        assert [(a.edge_id, a.reconnects) for a in plan] == [("B", ("S",))], engine
        res = simulate(g, Storm(0, frozenset({"B"}), {"B": 3.0}), engine, record_frames=False,
                       closed_hospitals=["H1"])
        assert not res.stalled and res.person_hours == 1200, engine


def _big_graph():
    # SYNTHETIC: about 1,100 roads, 600 villages, 26 hospitals, 20 machines.
    return load_graph(scale_test.generate_graph(11, villages=600, junctions=200, extra_hospitals=25, machines=20))


def test_big_graph_with_many_hospitals_plans_fast_and_finishes_every_storm():
    g = _big_graph()
    assert len(g.edges) > 1000 and sum(n.is_hospital for n in g.nodes.values()) == 26
    free = {m.id: m.start_node for m in g.machines.values()}
    for seed in (5000, 5001, 5002):
        storm = generate_storm(g, seed)
        t0 = time.perf_counter()
        plan = assign(g, "A", blocked=storm.blocked, clear_h=storm.clear_h, free_machines=free,
                      active_positions=free.values())
        took = time.perf_counter() - t0
        assert took < 2.0, f"first plan took {took:.2f} s"  # about 0.1 s on a laptop; CI runners are slower
        assert len(plan) == len(free)
        assert len({a.edge_id for a in plan}) == len(plan)  # never two machines on one road
        res = simulate(g, storm, "A", record_frames=False)
        assert not res.stalled and res.hours_to_restored > 0


def test_big_graph_with_half_the_hospitals_closed_still_finishes():
    g = _big_graph()
    hospitals = sorted(n.id for n in g.nodes.values() if n.is_hospital and not n.is_spine)
    closed = hospitals[::2]
    storm = generate_storm(g, 5003)
    assert len(cut_off_villages(g, storm.blocked, closed)) >= len(cut_off_villages(g, storm.blocked))
    for engine in ENGINES:
        res = simulate(g, storm, engine, record_frames=False, closed_hospitals=closed)
        assert not res.stalled, engine


def test_breakdowns_and_reblocks_no_longer_stall_on_the_synthetic_graph():
    raw = scale_test.generate_graph(7)
    g = load_graph(raw)
    for seed in range(5000, 5006):
        storm = generate_storm(g, seed)
        events = scale_test.disturbances(g, seed)
        for engine in ENGINES:
            ph = scale_test.simulate_disturbed(g, storm, engine, events)
            assert ph != float("inf"), (seed, engine)
