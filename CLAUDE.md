# CLAUDE.md: Snowbound team rules for Claude Code

Snowbound is team Ascend's entry to WeMakeDevs x AWS Winter Hacks 2026 (17 to 20 Dec 2026). It decides which blocked roads a snow-clearing engineer should clear first. Full plan: [docs/PLAN.md](docs/PLAN.md). When this file and the plan disagree, the plan wins; say so and ask.

## Stack

- Python 3.12 everywhere (Lambda runtime `python3.12`).
- Backend: AWS SAM, region `ap-south-1` (Mumbai). Everything lives in `backend/template.yaml`.
- Frontend: plain HTML/JS map with Leaflet and OpenFreeMap tiles, hosted on AWS Amplify Hosting.
- Bedrock models in Mumbai go through inference profiles (for example `apac.amazon.nova-lite-v1:0`). Check the console before hard-coding an ID.

## Folder layout

| Folder | What goes there | Owner |
|---|---|---|
| `contracts/` | Shared JSON shapes (graph, plan, `/state`). Frozen, see below. | all |
| `snowbound_core/` | Graph, simulator, assignment loop, scoring engines, shared AWS helpers | A |
| `tests/` | pytest (`pytest.ini` at the root) | A |
| `benchmark/` | 100-storm benchmark runner, closure rules, results | A |
| `backend/` | SAM app: `template.yaml`, `functions/`, `statemachine/` | B |
| `frontend/` | Map dashboard | C |
| `samples/` | Hindi voice sample clips | C |
| `scripts/` | Helpers: layer build, vocabulary, frontend sync, uploads | B |
| `docs/` | `PLAN.md` and other written material | all |

## Honesty rules (from docs/PLAN.md section 1)

1. Roads are real OpenStreetMap road segments. Which agency maintains each road is not verified.
2. Village populations are approximate (Census 2011 based). Junction population 0 is a modelling assumption. `isCritical` flags are approximate unless confirmed.
3. Storm closures are simulated. Never present them as a record of a real blocked road.
4. The optimizer is a heuristic, not an optimal solver. Benchmark results hold for this graph and these closure rules only.
5. If a baseline wins some storms, report it. Report ties separately.
6. Say "measured in simulation", never "proven" or "guaranteed".
7. Never claim an engineer or department uses or endorses this.
8. ETAs in the live demo are plan estimates, not tracked progress.
9. List every AI tool in [AI_TOOLS.md](AI_TOOLS.md). Credit OpenStreetMap (ODbL) and Census 2011. (Open-Meteo is not used, so it is not credited.)

Never invent facts, numbers, citations or AWS behaviour. If something is unverified, label it.

## Frozen contracts

The files in `contracts/` are frozen. Do not change a field name, type or meaning unless all three owners (A, B, C) have agreed. If code needs a change, stop and say so instead of editing the contract. `tests/test_contracts.py` must keep passing.

## Commits

- Commit often, one logical change per commit, with a real message that says what changed and why.
- Never squash, rebase away or rewrite shared history. Merge PRs with a merge commit.
- No pre-event work: nothing written before 17 Dec 2026 8 AM IST goes in, and no backdated commits. The history must match the event dates.
- Credit and license any third-party code you copy. Unlicensed code stays out.

## Secrets

Never commit keys, tokens or account IDs. That includes `.env`, `samconfig.toml`, `frontend/config.js` and AWS credentials (all are in `.gitignore`). Read config from environment variables or SAM parameters. If a secret is committed by mistake, tell the team at once and rotate it.

## Design direction

A "survey-office field map": the kind of map an engineer pins on the wall.

- Map first. The map fills the screen; panels sit at the edges.
- Slate or paper-toned background, muted map tiles.
- Safety orange for blocked roads, and only for things that need action.
- A serif display face for headings; monospace for every number (ETAs, counts, km).
- No Inter, no gradients, no card grids.

## Before every push

Run `pytest` from the repo root and push only when it passes. Some AWS tests skip without `moto`; install it to run them.
