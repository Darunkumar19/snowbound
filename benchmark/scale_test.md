# Synthetic scale test

`python scripts/scale_test.py` checks how the planner behaves, and how long it takes, on a
graph several times larger than the Kullu one.

**Everything in it is synthetic.** The graph is generated from a seed: about 225 invented
places and about 300 invented roads, 150 villages, 6 hospitals and 12 machines, in the
same version-2 graph schema as the real data. No OpenStreetMap or Census data
is used, and none of it describes a real valley. The storms are simulated with the same
closure rules as the real benchmark (`benchmark/closure_rules.md`), on seeds 5000 and up so
they never overlap the Kullu tuning (0-49) or test (1000-1099) seeds.

It runs Engine A, nearest-first (B) and highest-population-first (C) through the existing
simulator and `assign` loop, unchanged, and prints mean person-hours cut off, the time of
the first plan of each storm, and A's win, tie and loss rates against B and C.

- **The real Kullu benchmark is unchanged.** This script does not read or write
  `benchmark/results.json` or `snowbound_core/data/benchmark_results.json`.
- Do not quote these numbers as results on real roads. They hold for one invented graph and
  these closure rules, measured in simulation. Timings depend on the machine they run on.
- `k` is the frozen Kullu value (0.2); it was not re-tuned for this graph.

## Extended scenarios (`--extended`, about a minute)

All synthetic, all run through the unchanged `assign` loop (the breakdown and re-block
scenario uses its own small event loop in `scripts/scale_test.py`, not the real simulator).

- **Breakdowns and re-blocks:** 3 machines break for 4-12 h, and 10 roads re-block if they
  have been cleared by then (events fall in the first 24 h). A breaking machine drops its job.
- **Closure-probability sweep:** 0.2, 0.35, 0.45 (default) and 0.6.
- **Five other graph seeds:** different invented layouts, 20 storms each.

Findings, measured in simulation on invented graphs (run of 20 Dec 2026):
- **Re-blocks no longer stall.** Before the trapped-machine rule, 30 storms with breakdowns and re-blocks
  stalled in 10 (Engine A), 9 (nearest-first) and 6 (highest-population-first): a machine trapped behind a
  re-blocked road was never sent anywhere. Now a trapped machine clears its own way out, the first road on the
  cheapest way back to a hospital-connected road, and all 30 storms finish for every engine. A beat
  nearest-first in all 30 and highest-population-first in 28 (93%). The Kullu benchmark has no re-blocks and
  gives identical results before and after this change (all 600 runs, every frame).
- **Closure-probability sweep:** A beat nearest-first in 93 to 100% of storms and highest-population-first in
  87 to 97%.
- **Other graph seeds:** A beat nearest-first in 80 to 100% of storms (worst: 80% on graph seed 2) and
  highest-population-first in 90 to 95%. Baselines winning is reported, not hidden.

## Bigger graphs and many hospitals

Time for one plan (Engine A, every machine free), mean of five storms on a laptop, synthetic graphs.
"Before" is `main` at `0f98698`; "after" adds a per-plan region cache and cheaper bookkeeping, with
the same choices (the Kullu results are identical).

| Roads | Hospitals | Machines | One plan before | One plan after | Whole storm, after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 303 | 6 | 12 | 11 ms | 13 ms | 0.1 s |
| 1,126 | 26 | 20 | 144 ms | 43 ms | 1.4 s |
| 2,793 | 61 | 30 | 994 ms | 205 ms | 12 s |

`tests/test_big_graph.py` checks the 1,126-road graph: a plan in under 2 s, every storm finishes, half the
hospitals closed still finishes, and breakdowns with re-blocks never stall. `tests/test_aws_flows.py` runs the
whole API (plan, approve, crew report, typed note, hospital closure) on it.

Known limit: the replay (`POST /replay/run`) returns every frame of three simulated runs. On the 1,126-road
graph that is about 4.4 MB, close to the 6 MB Lambda response limit, so a graph of more than about 1,500 roads
needs a smaller replay (frame diffs, or one engine at a time) before it can run on the live stack.
