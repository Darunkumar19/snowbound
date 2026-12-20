import math

import pytest

from graphs import build, crit_graph, edge, machine, node, pocket_graph, ring_graph
from snowbound_core.engines import ENGINES, assign, frontier_edges
from snowbound_core.graph import GraphError, load_default_graph
from snowbound_core.reach import cut_off_villages, hospital_connected, machine_reachable
from snowbound_core.simulator import Storm, generate_storm, simulate


def _clear(graph):
    return {e.id: e.clear_time_h for e in graph.edges.values()}


def _free(graph):
    return {m.id: m.start_node for m in graph.machines.values()}


# ------------------------------------------------------------------ graph


def test_default_graph_loads_and_validates():
    g = load_default_graph()
    assert g.village_ids
    assert all(not g.edges[e].is_spine for e in g.link_edge_ids)


def test_graph_rejects_hospital_free_spine():
    with pytest.raises(GraphError, match="hospital"):
        build([node("D", depot=True, spine=True), node("V", pop=1)], [edge("E", "D", "V")], [machine("M", "D")])


def test_graph_rejects_machine_off_spine():
    with pytest.raises(GraphError, match="spine"):
        build(
            [node("D", depot=True, hospital=True, spine=True), node("V", pop=1)],
            [edge("E", "D", "V")],
            [machine("M", "V")],
        )


def test_graph_rejects_disconnected():
    with pytest.raises(GraphError, match="connected"):
        build([node("D", depot=True, hospital=True, spine=True), node("V", pop=1)], [], [machine("M", "D")])


# ------------------------------------------------------------------ reachability


def test_pocket_hospital_keeps_its_village_connected():
    g, blocked = pocket_graph()
    assert "V2" in hospital_connected(g, blocked)
    assert cut_off_villages(g, blocked) == ["V3"]


def test_frontier_excludes_edges_beyond_the_pocket():
    g, blocked = pocket_graph()
    R = machine_reachable(g, blocked, ["D"])
    assert [f[0] for f in frontier_edges(g, blocked, R)] == ["E_D_H2"]


@pytest.mark.parametrize("engine", ENGINES)
def test_pocket_simulation_same_for_every_engine(engine):
    g, blocked = pocket_graph()
    r = simulate(g, Storm(0, frozenset(blocked), _clear(g)), engine)
    assert not r.stalled
    assert r.person_hours == pytest.approx(100.0)
    assert r.hours_to_restored == pytest.approx(2.0)


# ------------------------------------------------------------------ engines


@pytest.mark.parametrize("engine", ENGINES)
def test_coverage_rule_sends_second_machine_elsewhere(engine):
    g, blocked = ring_graph()
    got = assign(g, engine, blocked=blocked, clear_h=_clear(g), free_machines=_free(g))
    assert [(a.machine_id, a.edge_id) for a in got] == [("M1", "E1"), ("M2", "E5")]


@pytest.mark.parametrize("engine", ENGINES)
def test_coverage_rule_leaves_machine_idle_when_nothing_new(engine):
    g, blocked = ring_graph(with_w=False)
    got = assign(g, engine, blocked=blocked, clear_h=_clear(g), free_machines=_free(g))
    assert len(got) == 1


def test_in_progress_region_counts_as_covered():
    g, blocked = ring_graph()
    got = assign(g, "A", blocked=blocked, clear_h=_clear(g), free_machines={"M2": "D"},
                 active_positions=["D"], in_progress=["E1"])
    assert [a.edge_id for a in got] == ["E5"]


def test_criticality_changes_engine_a_only():
    g, blocked = crit_graph()
    pick = {e: assign(g, e, blocked=blocked, clear_h=_clear(g), free_machines=_free(g))[0].edge_id for e in ENGINES}
    assert pick == {"A": "E_B_V1", "B": "E_A_V2", "C": "E_A_V2"}


def test_contract_shape():
    g, blocked = crit_graph()
    a = assign(g, "A", blocked=blocked, clear_h=_clear(g), free_machines=_free(g))[0].to_contract()
    assert set(a) == {"machineId", "edgeId", "fromNode", "toNode", "etaStartMin", "etaClearedMin",
                      "reconnects", "marginalPopulation", "score", "why"}  # "why": extra, not in the contract file
    assert set(a["why"]) == {"critical", "downstreamBlockedHours", "runnerUpMachine", "runnerUpStartMin", "competingRoads"}
    assert a["reconnects"] == ["V1"]
    assert a["etaStartMin"] == 12 and a["etaClearedMin"] == 72


# ------------------------------------------------------------------ simulator


def test_storm_is_deterministic():
    g = load_default_graph()
    assert generate_storm(g, 42) == generate_storm(g, 42)


@pytest.mark.parametrize("seed", [1, 2, 7])
def test_default_graph_storms_finish(seed):
    g = load_default_graph()
    storm = generate_storm(g, seed)
    for engine in ENGINES:
        r = simulate(g, storm, engine, record_frames=False)
        assert not r.stalled
        assert math.isfinite(r.hours_to_restored)


def test_frames_start_at_zero_and_end_restored():
    g, blocked = pocket_graph()
    r = simulate(g, Storm(0, frozenset(blocked), _clear(g)), "A")
    assert r.frames[0].t_h == 0 and r.frames[0].cut_off == ["V3"]
    assert r.frames[-1].cut_off == []


def _trapped_machine_graph():
    return build(
        [node("D", depot=True, spine=True), node("H1", hospital=True, spine=True), node("A"), node("V", pop=100)],
        [edge("E_DH", "D", "H1", spine=True), edge("E_A", "D", "A"), edge("X", "A", "V", clear=2.0)],
        [machine("M1", "D"), machine("M2", "D")],
    )


def test_machine_trapped_behind_a_reblocked_road_does_not_hide_that_road():
    # M2 sits in village V, which a re-blocked road X cuts off from every hospital. M1 is free on the spine.
    # Before the fix V counted as machine-reachable, so X was not a candidate and nobody was sent to clear it.
    # M2 already stands at X, so it clears its own way out (no travel); M1 is not sent to the same road.
    g = _trapped_machine_graph()
    storm = Storm(seed=0, blocked=frozenset({"X"}), clear_h={"X": 2.0})
    for engine in ENGINES:
        plan = assign(g, engine, blocked={"X"}, clear_h=storm.clear_h, free_machines={"M1": "D", "M2": "V"},
                      active_positions=["D", "V"])
        assert [(a.machine_id, a.edge_id) for a in plan] == [("M2", "X")], engine
        assert plan[0].why["trappedWayOut"] is True and plan[0].reconnects == ("V",)
        res = simulate(g, storm, engine, start_positions={"M1": "D", "M2": "V"}, record_frames=False)
        assert not res.stalled and res.person_hours > 0, engine


# ---------------------------------------------------------------- speech-to-text slips
# What the in-browser Hindi Whisper model (and browsers) actually wrote for the sample clips,
# plus near-miss place names. Each must still give the right update.
@pytest.mark.parametrize("heard,status,road,machine", [
    ("नदर लिंक रोड खुल गई है गाड़ियाँ जा सकती है", "CLEARED", "E_BRIDGE_NAGGAR", None),   # Whisper, real Chrome
    ("नगर लिंक रोड फुल गई है गाड़ियाँ जा सकती है", "CLEARED", "E_BRIDGE_NAGGAR", None),    # फुल for खुल
    ("जैसे भी तीन खराब हो गई है हाइड्रोलिक्ट निकली है", "MACHINE_BROKEN", None, "JCB-03"),  # जैसे भी for जेसीबी
    ("जेसीबी थ्री खराब हो गई", "MACHINE_BROKEN", None, "JCB-03"),
    ("जेसीबी नंबर 3 खराब हो गया", "MACHINE_BROKEN", None, "JCB-03"),
    ("जे सी बी 5 खराब हो गया", "MACHINE_BROKEN", None, "JCB-05"),
    ("मलाना रोड खुल गई", "CLEARED", "E_JMALANA_MALANA", None),
    ("हम्टा रोड खुल गई", "CLEARED", "E_PRINI_HAMTA", None),
    ("कोटी रोड खुल गया", "CLEARED", "E_PALCHAN_KOTHI", None),
    ("रुमसु रोड बंद है", "BLOCKED", "E_NAGGAR_RUMSU", None),
])
def test_speech_to_text_slips_still_match(heard, status, road, machine):
    from snowbound_core.extraction import match_update
    assert match_update(load_default_graph(), heard) == {"status": status, "road_id": road, "machine_id": machine}


@pytest.mark.parametrize("heard", [
    "हाँ भाई ऊपर वाली रोड पे काम चल रहा है",   # the unclear sample, as Whisper wrote it
    "जैसे भी हो सब ठीक है",                    # "however": not JCB without a number
    "नग्गर रोड पर ट्रैफिक फुल है",              # फुल as "full", not "open"
    "मनाली रोड खुल गई",                         # a main road, not a link road
    "नदी रोड खुल गई", "शहर रोड खुल गई", "रोड खुल गई", "लिंक रोड खुल गई",
])
def test_speech_to_text_does_not_guess(heard):
    from snowbound_core.extraction import match_update
    g = load_default_graph()
    result = match_update(g, heard)
    if heard.startswith("जैसे भी हो"):
        assert result is None or result.get("machine_id") is None
    else:
        assert result is None
