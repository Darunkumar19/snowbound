# Storm closure rules

Commit this file **before** looking at any benchmark result. Any later change needs a
new commit and a re-run of the whole benchmark, never a quiet edit.

The code is `snowbound_core/simulator.py` (`DEFAULT_RULES`, `generate_storm`). It must
match this file.

| Rule | Value |
|---|---|
| Roads that can close | every non-spine (link) road; spine roads never close |
| Chance each link road is closed | 0.45, independent per road |
| Clearing time | base `clearTimeHours` × a multiplier drawn uniformly from 0.7 to 1.6 |
| Random draws | two per link road (closure, multiplier), roads in sorted id order, `random.Random(seed)` |
| Machines | start at their graph `startNode`; same for every engine |
| Re-planning | at t = 0 and each time a job finishes; same for every engine |

## Seeds

- Tuning: 0–49 (k is picked here, plus any demo storm).
- Test: 1000–1099 (reported). Never used for tuning or picking the demo storm.

## What these rules do not model

Avalanche risk, weather during clearing, crew shifts, fuel, machine breakdowns during the
run, roads that close again, and real closure frequencies. The storms are simulated.
