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
