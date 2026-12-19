"""Run the tune/test benchmark and publish the result for the dashboard.

    python benchmark/run.py               # tune k on seeds 0-49, test on 1000-1099
    python benchmark/run.py --k 0.4       # skip tuning, use a fixed k
    python benchmark/run.py --quick       # 5 tune + 10 test storms, NOT for publishing
    python benchmark/run.py --find-demo   # list seeds where A beats both baselines

Writes benchmark/results.json and copies it into the layer data folder so GET /state can
serve it. Results carry the git commit; "-dirty" means uncommitted changes.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from snowbound_core.benchmark import (  # noqa: E402
    PUBLISHED_PATH,
    TEST_SEEDS,
    TUNE_SEEDS,
    optimality_gap,
    run_benchmark,
    run_storm,
)
from snowbound_core.engines import DEFAULT_K  # noqa: E402
from snowbound_core.graph import load_default_graph, load_graph, long_path  # noqa: E402

OUT = ROOT / "benchmark" / "results.json"


def git_commit() -> str:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True,
                                      stderr=subprocess.DEVNULL).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True,
                                        stderr=subprocess.DEVNULL).strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "uncommitted"


def find_demo(graph, k: float, seeds) -> None:
    print("seed  A_ph     B_ph     C_ph     (person-hours cut off; lower is better)")
    for s in seeds:
        r = run_storm(graph, s, k)
        a, b, c = r["A"][0], r["B"][0], r["C"][0]
        if a < b and a < c:
            print(f"{s:<5} {a:<8.0f} {b:<8.0f} {c:<8.0f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=float, help="fixed k (skips tuning)")
    ap.add_argument("--graph", help="graph JSON (default: layer data)")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--quick", action="store_true", help="tiny run for smoke tests; never publish it")
    ap.add_argument("--find-demo", action="store_true", help="list tuning seeds where A beats B and C")
    args = ap.parse_args()

    graph = load_graph(args.graph) if args.graph else load_default_graph()
    if args.find_demo:
        # Demo seeds come from the TUNING range so the test set stays untouched.
        find_demo(graph, args.k if args.k is not None else DEFAULT_K, TUNE_SEEDS)
        return 0

    tune = TUNE_SEEDS[:5] if args.quick else TUNE_SEEDS
    test = TEST_SEEDS[:10] if args.quick else TEST_SEEDS
    result = run_benchmark(graph, k=args.k, tune_seeds=tune, test_seeds=test, commit=git_commit())
    if not args.quick:
        result["optimalityGap"] = optimality_gap(graph, k=result["k"])
    if args.quick:
        result["caveat"] = "QUICK SMOKE RUN - not a published result. " + result["caveat"]

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(long_path(out), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
    if not args.quick:
        shutil.copyfile(long_path(out), long_path(PUBLISHED_PATH))
        print(f"published to {PUBLISHED_PATH.relative_to(ROOT)}")

    ph = result["personHoursCutOff"]
    print(f"k={result['k']} ({'tuned' if result['kTuned'] else 'fixed'}), test storms={result['testSeeds']}, commit={result['commit']}")
    for base in ("vsB", "vsC", "vsR"):
        m = ph[base]
        print(f"  person-hours A {m['meanA']} vs {base[2:]} {m['meanBaseline']}: "
              f"win {m['winRate']:.0%} tie {m['tieRate']:.0%} loss {m['lossRate']:.0%}")
    print(f"  stalled storms: {result['stalledStorms']}")
    print(f"  k check on test seeds (not used to choose k): {result['kCheckOnTestSeeds']}")
    gap = result.get("optimalityGap")
    if gap:
        print(f"  optimality gap on {gap['storms']} small storms: " + ", ".join(
            f"{e} {gap[e]['meanGapPct']}% (best in {gap[e]['matchesBest']})" for e in ("A", "B", "C", "R")))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
