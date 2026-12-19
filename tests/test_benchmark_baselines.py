"""Random baseline and the exhaustive optimum used for the optimality gap."""

from snowbound_core.benchmark import optimality_gap
from snowbound_core.engines import RANDOM_ENGINE
from snowbound_core.graph import load_default_graph
from snowbound_core.optimal import best_person_hours
from snowbound_core.simulator import generate_storm, simulate


def test_random_engine_is_deterministic_and_finishes():
    g = load_default_graph()
    storm = generate_storm(g, 1000)
    a = simulate(g, storm, RANDOM_ENGINE, record_frames=False)
    b = simulate(g, storm, RANDOM_ENGINE, record_frames=False)
    assert not a.stalled
    assert a.person_hours == b.person_hours


def test_optimum_is_never_worse_than_any_engine_on_small_storms():
    g = load_default_graph()
    gap = optimality_gap(g, count=5)
    assert gap["storms"] == 5
    for e in ("A", "B", "C", RANDOM_ENGINE):
        assert gap[e]["meanGapPct"] >= 0
        assert gap[e]["matchesBest"] <= 5


def test_optimum_reports_too_big():
    g = load_default_graph()
    storm = generate_storm(g, 1000)
    assert best_person_hours(g, storm, node_limit=10) is None
