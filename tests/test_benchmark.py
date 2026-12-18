import math

import pytest

from snowbound_core.benchmark import K_GRID, compare, run_benchmark, tune_k
from snowbound_core.graph import load_default_graph


def test_tune_k_returns_grid_value():
    k, table = tune_k(load_default_graph(), seeds=[0, 1])
    assert k in K_GRID
    assert len(table) == len(K_GRID)


def test_benchmark_structure_per_metric_and_baseline():
    res = run_benchmark(load_default_graph(), k=0.4, tune_seeds=[0], test_seeds=[1000, 1001])
    for metric in ("personHoursCutOff", "hoursToAccessRestored"):
        for base in ("vsB", "vsC"):
            block = res[metric][base]
            assert block["winRate"] + block["tieRate"] + block["lossRate"] == pytest.approx(1.0)
            assert set(block) >= {"meanA", "meanBaseline", "worstA", "largestLoss", "losingSeeds"}
    assert res["kTuned"] is False and res["testSeeds"] == 2


def test_overlapping_seeds_rejected():
    with pytest.raises(ValueError):
        run_benchmark(load_default_graph(), tune_seeds=[1, 2], test_seeds=[2, 3])


def test_compare_counts_ties_losses_and_infinity():
    out = compare([1, 2, 3, 4], [10, 10, 12, math.inf], [11, 10.005, 10, 5])
    assert (out["winRate"], out["tieRate"], out["lossRate"]) == (0.25, 0.25, 0.5)
    assert out["losingSeeds"] == [3, 4]
    assert out["largestLoss"] == 2
    assert out["meanA"] is None  # a stalled storm makes the mean undefined, never silently dropped
