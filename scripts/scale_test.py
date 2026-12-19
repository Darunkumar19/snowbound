"""Synthetic scale test for the planner.

    python scripts/scale_test.py                     # 300-road graph, 12 machines, 50 storms
    python scripts/scale_test.py --storms 50 --json out.json

Everything here is SYNTHETIC. The graph is generated from a seed: the places, roads,
populations and hospitals are invented, they are not OpenStreetMap or Census data and do
not describe any real valley. The storms are simulated with the same closure rules as the
real benchmark. The point is only to see how the unchanged planner behaves, and how long
it takes, on a graph several times larger than the Kullu one. The real Kullu benchmark
(benchmark/run.py, snowbound_core/data/benchmark_results.json) is not touched by this
script and is unchanged. Do not quote these numbers as results on real roads.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from snowbound_core.benchmark import compare  # noqa: E402
from snowbound_core.engines import DEFAULT_K, ENGINE_NAMES, ENGINES, assign  # noqa: E402
from snowbound_core.graph import Graph, load_graph  # noqa: E402
from snowbound_core.simulator import DEFAULT_RULES, generate_storm, simulate  # noqa: E402

LABEL = "SYNTHETIC: invented graph and simulated storms, not real roads, not the Kullu benchmark"
GRAPH_SEED = 7
STORM_SEED_START = 5000  # far from the Kullu tune (0-49) and test (1000-1099) seeds
SPINE_LEN = 10


def _dist_km(a: tuple, b: tuple) -> float:
    """Planar distance on an invented 0-100 km square."""
    return math.hypot(a[0] - b[0], a[1] - b[1])


def generate_graph(
    seed: int = GRAPH_SEED,
    *,
    villages: int = 150,
    junctions: int = 60,
    extra_hospitals: int = 5,
    machines: int = 12,
    extra_road_fraction: float = 0.35,
) -> dict:
    """A connected synthetic graph in the version-2 graph schema (same loader as Kullu).

    Layout: an always-open spine (a 10-node path with the depots and one hospital), then
    every other place is joined to its nearest existing place, plus some extra roads to
    make loops. Same seed, same graph.
    """
    rng = random.Random(seed)
    pos: dict = {}  # node id -> (x_km, y_km)
    nodes: list = []
    edges: list = []

    def add_node(nid: str, xy: tuple, **kw) -> None:
        pos[nid] = xy
        nodes.append({
            "id": nid, "name": f"Synthetic {nid}",
            "lat": round(30.0 + xy[1] / 111.0, 5), "lon": round(77.0 + xy[0] / 111.0, 5),
            "population": kw.get("pop", 0), "isHospital": kw.get("hospital", False),
            "isCritical": kw.get("critical", False), "isDepot": kw.get("depot", False),
            "isSpine": kw.get("spine", False),
        })

    def add_edge(u: str, v: str, *, spine: bool = False) -> None:
        length = max(0.5, round(_dist_km(pos[u], pos[v]) * 1.3, 2))
        edges.append({
            "id": f"E_{len(edges):04d}", "u": u, "v": v, "name": f"Synthetic road {len(edges):04d}",
            "aliases": [], "lengthKm": length,
            "clearTimeHours": round(max(0.3, length * rng.uniform(0.15, 0.45)), 2),
            "isSpine": spine,
        })

    # Spine: a path across the middle of the square. S0 and S5 are depots; S9 is a hospital.
    for i in range(SPINE_LEN):
        add_node(f"S{i}", (10 + i * 80 / (SPINE_LEN - 1), 50 + rng.uniform(-3, 3)), spine=True,
                 depot=i in (0, 5), hospital=i == SPINE_LEN - 1)
    for i in range(SPINE_LEN - 1):
        add_edge(f"S{i}", f"S{i + 1}", spine=True)

    def random_xy() -> tuple:
        return (rng.uniform(0, 100), rng.uniform(0, 100))

    kinds = (["H"] * extra_hospitals) + (["J"] * junctions) + (["V"] * villages)
    rng.shuffle(kinds)
    counters = {"H": 0, "J": 0, "V": 0}
    for kind in kinds:
        nid = f"{kind}{counters[kind]:03d}"
        counters[kind] += 1
        xy = random_xy()
        if kind == "V":
            # Log-uniform 80 to 6000: many small villages, a few big ones.
            pop = int(round(math.exp(rng.uniform(math.log(80), math.log(6000))), -1))
            add_node(nid, xy, pop=pop, critical=rng.random() < 0.15)
        elif kind == "H":
            add_node(nid, xy, hospital=True)
        else:
            add_node(nid, xy)
        nearest = min((n for n in pos if n != nid), key=lambda n: (_dist_km(pos[n], xy), n))
        add_edge(nid, nearest)

    # Extra roads to the second-nearest neighbour create loops (alternative routes).
    ids = sorted(pos)
    linked = {frozenset((e["u"], e["v"])) for e in edges}
    target = int(round(extra_road_fraction * len(nodes)))
    added = 0
    for nid in rng.sample(ids, len(ids)):
        if added >= target:
            break
        if nid.startswith("S"):
            continue
        for other in sorted((n for n in ids if n != nid), key=lambda n: (_dist_km(pos[n], pos[nid]), n))[:4]:
            if frozenset((nid, other)) not in linked and not other.startswith("S"):
                linked.add(frozenset((nid, other)))
                add_edge(nid, other)
                added += 1
                break

    fleet = []
    for i in range(machines):
        fleet.append({
            "id": f"SYN-{i + 1:02d}", "aliases": [], "type": "JCB" if i % 3 else "Snow blower",
            "startNode": "S0" if i % 2 == 0 else "S5", "speedKmh": rng.choice([15, 20, 25]),
        })
    return {"version": 2, "synthetic": True, "label": LABEL, "seed": seed, "nodes": nodes, "edges": edges, "machines": fleet}


def _timed_initial_plan(graph: Graph, storm, engine: str) -> float:
    """Wall-clock seconds for the first plan of a storm: every machine free, nothing started."""
    free = {m.id: m.start_node for m in graph.machines.values()}
    t0 = time.perf_counter()
    assign(graph, engine, blocked=storm.blocked, clear_h=storm.clear_h, free_machines=free,
           active_positions=free.values(), k=DEFAULT_K)
    return time.perf_counter() - t0


def run_scale_test(raw: dict, storms: int, first_seed: int = STORM_SEED_START) -> dict:
    graph = load_graph(raw)
    seeds = list(range(first_seed, first_seed + storms))
    ph = {e: [] for e in ENGINES}
    plan_s = {e: [] for e in ENGINES}
    sim_s = {e: [] for e in ENGINES}
    for seed in seeds:
        storm = generate_storm(graph, seed)
        for e in ENGINES:
            plan_s[e].append(_timed_initial_plan(graph, storm, e))
            t0 = time.perf_counter()
            r = simulate(graph, storm, e, record_frames=False)
            sim_s[e].append(time.perf_counter() - t0)
            ph[e].append(math.inf if r.stalled else r.person_hours)
    out = {
        "synthetic": True,
        "label": LABEL,
        "graph": {
            "seed": raw.get("seed", GRAPH_SEED), "nodes": len(graph.nodes), "roads": len(graph.edges),
            "linkRoads": len(graph.link_edge_ids), "villages": len(graph.village_ids),
            "hospitals": sum(1 for n in graph.nodes.values() if n.is_hospital),
            "machines": len(graph.machines),
        },
        "storms": storms, "stormSeeds": [seeds[0], seeds[-1]], "closureRules": DEFAULT_RULES, "k": DEFAULT_K,
        "engines": {},
    }
    for e in ENGINES:
        finite = [v for v in ph[e] if math.isfinite(v)]
        out["engines"][e] = {
            "name": ENGINE_NAMES[e],
            "meanPersonHoursCutOff": round(fmean(finite), 1) if len(finite) == len(ph[e]) else None,
            "stalledStorms": len(ph[e]) - len(finite),
            "meanFirstPlanMs": round(1000 * fmean(plan_s[e]), 1),
            "maxFirstPlanMs": round(1000 * max(plan_s[e]), 1),
            "meanFullStormSimSec": round(fmean(sim_s[e]), 2),
        }
    out["AversusBaselines"] = {
        f"vs{b}": {k: v for k, v in compare(seeds, ph["A"], ph[b]).items() if k != "losingSeeds"}
        for b in ("B", "C")
    }
    return out


def print_report(res: dict) -> None:
    g = res["graph"]
    print(f"*** {res['label']} ***")
    print(f"graph seed {g['seed']}: {g['nodes']} places, {g['roads']} roads ({g['linkRoads']} can close), "
          f"{g['villages']} villages, {g['hospitals']} hospitals, {g['machines']} machines")
    print(f"{res['storms']} simulated storms, seeds {res['stormSeeds'][0]}-{res['stormSeeds'][1]}, "
          f"k={res['k']}, closure rules {res['closureRules']}")
    print()
    print(f"{'engine':<30}{'mean person-hours':>19}{'stalled':>9}{'1st plan ms (mean/max)':>26}{'storm sim s':>13}")
    for e, row in res["engines"].items():
        mean = "n/a (stalled)" if row["meanPersonHoursCutOff"] is None else f"{row['meanPersonHoursCutOff']:.1f}"
        print(f"{e + ' ' + row['name']:<30}{mean:>19}{row['stalledStorms']:>9}"
              f"{row['meanFirstPlanMs']:>14.1f} /{row['maxFirstPlanMs']:>8.1f}{row['meanFullStormSimSec']:>13.2f}")
    print()
    for base, c in res["AversusBaselines"].items():
        print(f"A {base}: wins {c['winRate']:.0%}, ties {c['tieRate']:.0%}, losses {c['lossRate']:.0%}, "
              f"largest single loss {c['largestLoss']} person-hours (measured in simulation, synthetic graph)")
    print()
    print("Synthetic results only. The real Kullu benchmark is unchanged and is the only benchmark to quote.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storms", type=int, default=50)
    ap.add_argument("--graph-seed", type=int, default=GRAPH_SEED)
    ap.add_argument("--villages", type=int, default=150)
    ap.add_argument("--junctions", type=int, default=60)
    ap.add_argument("--machines", type=int, default=12)
    ap.add_argument("--json", help="also write the result to this file")
    args = ap.parse_args()

    raw = generate_graph(args.graph_seed, villages=args.villages, junctions=args.junctions, machines=args.machines)
    res = run_scale_test(raw, args.storms)
    print_report(res)
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
