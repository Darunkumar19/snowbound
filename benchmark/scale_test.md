# Synthetic scale test

`python scripts/scale_test.py` checks how the planner behaves, and how long it takes, on a
graph several times larger than the Kullu one.

**Everything in it is synthetic.** The graph is generated from a seed: about 225 invented
places and about 300 invented roads, 150 villages, 6 hospitals and 12 machines, in the
same version-2 graph schema as the real data. No OpenStreetMap, Census or Open-Meteo data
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

Findings from the first run, measured in simulation on invented graphs:
- Re-blocks can leave a run unfinished: in 30 storms Engine A stalled in 10, nearest-first in 9 and
  highest-population-first in 6. In the one stalled storm traced, machines were trapped in pockets behind
  a re-blocked road and every cut-off village sat in a pocket counted as machine-reachable, so the loop found no
  road to clear. Breakdowns alone never stalled. The Kullu benchmark has no re-blocks, so it is not affected, but
  the planner has no rule for a trapped machine. The script reports stalls openly and compares only storms
  that every engine finished.
- A won most storms in the sweep and on the other graphs but lost some: for example 15% against
  highest-population-first on graph seed 1. Baselines winning is reported, not hidden.
