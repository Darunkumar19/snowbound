"""The synthetic scale test: deterministic generator, and the unchanged planner finishes on it."""

import importlib.util
import math
from pathlib import Path

from snowbound_core.graph import load_graph

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("scale_test", ROOT / "scripts" / "scale_test.py")
scale_test = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scale_test)


def test_generator_is_deterministic_and_seed_sensitive():
    assert scale_test.generate_graph(7) == scale_test.generate_graph(7)
    assert scale_test.generate_graph(7) != scale_test.generate_graph(8)


def test_generated_graph_is_valid_labelled_and_a_few_hundred_roads():
    raw = scale_test.generate_graph(7)
    graph = load_graph(raw)  # runs the normal contract validation
    assert raw["synthetic"] is True and raw["label"].startswith("SYNTHETIC")
    assert 250 <= len(graph.edges) <= 400
    assert sum(n.is_hospital for n in graph.nodes.values()) >= 3
    assert len(graph.machines) == 12


def test_planner_finishes_on_the_synthetic_graph():
    res = scale_test.run_scale_test(scale_test.generate_graph(7), storms=2)
    assert res["synthetic"] is True
    for engine in ("A", "B", "C"):
        row = res["engines"][engine]
        assert row["stalledStorms"] == 0
        assert row["meanPersonHoursCutOff"] is not None and math.isfinite(row["meanPersonHoursCutOff"])


def test_disturbed_sim_matches_plain_sim_without_events_and_is_deterministic():
    from snowbound_core.simulator import generate_storm, simulate

    graph = load_graph(scale_test.generate_graph(7))
    storm = generate_storm(graph, 5000)
    plain = simulate(graph, storm, "A", record_frames=False).person_hours
    assert scale_test.simulate_disturbed(graph, storm, "A", []) == plain
    events = scale_test.disturbances(graph, 5000)
    assert events == scale_test.disturbances(graph, 5000)
    assert scale_test.simulate_disturbed(graph, storm, "A", events) == scale_test.simulate_disturbed(graph, storm, "A", events)
