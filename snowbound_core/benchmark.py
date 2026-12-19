"""Tune/test benchmark (plan section 7).

1. Closure rules live in simulator.DEFAULT_RULES and benchmark/closure_rules.md.
2. k is tuned on TUNE_SEEDS only, then frozen.
3. Results are reported on TEST_SEEDS, which never overlap the tuning seeds.
4. Per metric and per baseline: means, A's worst storm, largest single loss, strict
   win / tie / loss rates, and the seeds where the baseline wins.
"""

from __future__ import annotations

import json
import math
from statistics import fmean
from typing import Iterable, Mapping, Optional, Sequence

from .engines import ENGINES, RANDOM_ENGINE
from .graph import DATA_DIR, Graph, long_path
from .simulator import DEFAULT_RULES, generate_storm, simulate

TUNE_SEEDS = tuple(range(0, 50))
TEST_SEEDS = tuple(range(1000, 1100))
K_GRID = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.5)
TIE_TOLERANCE = 0.01
METRICS = ("personHoursCutOff", "hoursToAccessRestored")
BASELINES = ("B", "C", RANDOM_ENGINE)
# Optimality gap: storms small enough for exhaustive search (snowbound_core/optimal.py).
SMALL_STORM_RULES = {"blockProbability": 0.15}
SMALL_STORM_SEEDS = tuple(range(2000, 2400))
SMALL_STORM_COUNT = 40
SMALL_STORM_MAX_BLOCKED = 6
PUBLISHED_PATH = DATA_DIR / "benchmark_results.json"
CAVEAT = (
    "Simulated storms on this graph with these closure rules only. Closures are simulated, "
    "roads are OpenStreetMap segments (maintaining agency not verified) and populations are approximate."
)


def _finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(v) for v in values)


def _mean(values: Sequence[float]):
    if not values or not _finite(values):
        return None
    return round(fmean(values), 3)


def _max(values: Sequence[float]):
    if not values or not _finite(values):
        return None
    return round(max(values), 3)


def run_storm(graph: Graph, seed: int, k: float, rules=None, engines: Iterable[str] = ENGINES) -> dict:
    """engine -> (person_hours, hours_to_restored); a stalled run counts as (inf, inf)."""
    storm = generate_storm(graph, seed, rules)
    out = {}
    for engine in engines:
        r = simulate(graph, storm, engine, k=k, record_frames=False)
        out[engine] = (math.inf, math.inf) if r.stalled else (r.person_hours, r.hours_to_restored)
    return out


def tune_k(graph: Graph, seeds: Sequence[int] = TUNE_SEEDS, grid: Sequence[float] = K_GRID, rules=None):
    table = []
    for k in grid:
        values = [run_storm(graph, s, k, rules, engines=("A",))["A"][0] for s in seeds]
        table.append({"k": k, "meanPersonHoursA": _mean(values)})
    best = min(
        table,
        key=lambda row: (math.inf if row["meanPersonHoursA"] is None else row["meanPersonHoursA"], row["k"]),
    )
    return best["k"], table


def compare(seeds: Sequence[int], a_values: Sequence[float], b_values: Sequence[float], tol: float = TIE_TOLERANCE) -> dict:
    wins = ties = losses = 0
    losing_seeds = []
    largest_loss = 0.0
    for seed, a, b in zip(seeds, a_values, b_values):
        if a == b or (math.isfinite(a) and math.isfinite(b) and abs(a - b) <= tol):
            ties += 1
        elif a < b:
            wins += 1
        else:
            losses += 1
            losing_seeds.append(seed)
            if math.isfinite(a) and math.isfinite(b):
                largest_loss = max(largest_loss, a - b)
    n = len(a_values) or 1
    return {
        "meanA": _mean(a_values),
        "meanBaseline": _mean(b_values),
        "worstA": _max(a_values),
        "largestLoss": round(largest_loss, 3),
        "winRate": round(wins / n, 4),
        "tieRate": round(ties / n, 4),
        "lossRate": round(losses / n, 4),
        "losingSeeds": losing_seeds,
    }


def run_benchmark(
    graph: Graph,
    *,
    k: Optional[float] = None,
    tune_seeds: Sequence[int] = TUNE_SEEDS,
    test_seeds: Sequence[int] = TEST_SEEDS,
    rules: Optional[Mapping[str, float]] = None,
    commit: str = "unknown",
) -> dict:
    if set(tune_seeds) & set(test_seeds):
        raise ValueError("tuning and test seeds must not overlap")
    rules_used = {**DEFAULT_RULES, **(rules or {})}
    tuned = k is None
    tuning_table = None
    if tuned:
        k, tuning_table = tune_k(graph, tune_seeds, rules=rules_used)
    seeds = list(test_seeds)
    runs = [run_storm(graph, s, k, rules_used, engines=ENGINES + (RANDOM_ENGINE,)) for s in seeds]
    result = {
        "commit": commit,
        "engines": list(ENGINES),
        "k": k,
        "kTuned": tuned,
        "kTuning": tuning_table,
        "tuneSeeds": len(tune_seeds) if tuned else 0,
        "testSeeds": len(seeds),
        "testSeedRange": [min(seeds), max(seeds)] if seeds else None,
        "closureRules": rules_used,
        "tieTolerance": TIE_TOLERANCE,
        "caveat": CAVEAT,
    }
    for i, metric in enumerate(METRICS):
        a_values = [r["A"][i] for r in runs]
        result[metric] = {
            f"vs{b}": compare(seeds, a_values, [r[b][i] for r in runs]) for b in BASELINES
        }
    result["stalledStorms"] = {e: sum(1 for r in runs if math.isinf(r[e][0])) for e in ENGINES + (RANDOM_ENGINE,)}
    # Reported, not used for any choice: k was frozen on the tuning seeds above.
    result["kCheckOnTestSeeds"] = {
        str(kk): _mean([run_storm(graph, s, kk, rules_used, engines=("A",))["A"][0] for s in seeds])
        for kk in sorted({0.0, k})
    }
    return result


def _person_hours(graph: Graph, storm, engine: str, k: float) -> float:
    r = simulate(graph, storm, engine, k=k, record_frames=False)
    return math.inf if r.stalled else r.person_hours


def optimality_gap(
    graph: Graph,
    *,
    rules: Mapping[str, float] = SMALL_STORM_RULES,
    seeds: Sequence[int] = SMALL_STORM_SEEDS,
    count: int = SMALL_STORM_COUNT,
    max_blocked: int = SMALL_STORM_MAX_BLOCKED,
    k: Optional[float] = None,
) -> dict:
    """Each engine's person-hours against the best dispatch found by exhaustive search.

    Only storms with at most ``max_blocked`` blocked roads (and at least one village cut
    off) are used, because the search grows quickly. The gap says nothing about the large
    test storms; it is a sanity check that the heuristic is near the best on small ones.
    """
    from .engines import DEFAULT_K
    from .optimal import best_person_hours
    from .reach import cut_off_villages

    k = DEFAULT_K if k is None else k
    engines = ENGINES + (RANDOM_ENGINE,)
    rows = []
    skipped = 0
    for seed in seeds:
        if len(rows) >= count:
            break
        storm = generate_storm(graph, seed, rules)
        if len(storm.blocked) > max_blocked or not cut_off_villages(graph, storm.blocked):
            continue
        best = best_person_hours(graph, storm)
        if best is None:
            skipped += 1
            continue
        rows.append((seed, len(storm.blocked), best,
                     {e: _person_hours(graph, storm, e, k) for e in engines}))
    out = {
        "storms": len(rows),
        "skippedTooBig": skipped,
        "rules": {**DEFAULT_RULES, **rules},
        "maxBlockedRoads": max_blocked,
        "meanBlockedRoads": _mean([r[1] for r in rows]),
        "seeds": [r[0] for r in rows],
        "note": "Best = lowest person-hours over every dispatch order under the same move rules "
                "(exhaustive search, machines may wait). Small simulated storms only.",
    }
    for e in engines:
        gaps = [((r[3][e] - r[2]) / r[2]) if r[2] > 0 else 0.0 for r in rows]
        out[e] = {
            "meanGapPct": round(100 * fmean(gaps), 2) if gaps else None,
            "worstGapPct": round(100 * max(gaps), 2) if gaps else None,
            "matchesBest": sum(1 for g in gaps if g <= 1e-6),
        }
    return out


def load_published_results():
    """Results copied into the layer by benchmark/run.py; None until published."""
    try:
        with open(long_path(PUBLISHED_PATH), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None
