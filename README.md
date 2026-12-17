# Snowbound

A dispatch assistant for a snow-clearing engineer. It decides which blocked roads to clear first so fewer villages stay cut off from a hospital. A Hindi voice note from a field crew triggers a re-plan, and a human approves it. A 100-storm benchmark measures it against two fair baselines, and says so when it loses.

Built for WeMakeDevs x AWS Winter Hacks 2026 by team Ascend. Work started on 17 Dec 2026, inside the event window. The full plan is in [docs/PLAN.md](docs/PLAN.md).

## Honesty notes

1. Roads are real OpenStreetMap road segments. Which agency maintains each road is not verified.
2. Village populations are approximate (Census 2011 based). Junction population 0 is a modelling assumption. `isCritical` flags are approximate unless confirmed.
3. Storm closures are simulated. They are not a record of any real road being blocked.
4. The optimizer is a heuristic, not an optimal solver. Benchmark results hold for this graph and these closure rules only.
5. If a baseline wins some storms, we report it. Ties are reported separately.
6. Results are "measured in simulation", never "proven" or "guaranteed".
7. No engineer or department uses or endorses this.
8. ETAs in the live demo are estimates from the plan, not tracked progress.
9. Credits: OpenStreetMap contributors (ODbL), Census of India 2011, Open-Meteo. AI tools used are listed below.

## Repository layout

| Folder | What goes there | Owner |
|---|---|---|
| `contracts/` | Shared JSON shapes (graph, plan, `/state`). Change only if all owners agree. | all |
| `snowbound_core/` | Graph, simulator, assignment loop, scoring engines | A |
| `tests/` | pytest | A |
| `benchmark/` | 100-storm benchmark runner and results | A |
| `backend/` | AWS SAM app (`template.yaml`, Lambdas, Step Functions) | B |
| `frontend/` | Map dashboard (Leaflet + OpenFreeMap, Amplify Hosting) | C |
| `scripts/` | One-off helpers (vocabulary upload, seeding) | B |

## AWS setup checks (region ap-south-1, Mumbai)

Fill these in after running each check. Facts marked "docs" were read from AWS documentation on 17 Dec 2026 and still need confirming in the console.

| Check | Expected (docs) | Result in our account | Checked by / date |
|---|---|---|---|
| Zero spend budget emailing the team | n/a | _todo_ | |
| Bedrock: Amazon Nova Lite in Mumbai | Not in-region. Use the APAC inference profile `apac.amazon.nova-lite-v1:0` | _todo: works? exact ID shown_ | |
| Bedrock: Nova 2 Lite in Mumbai (optional) | Only via global profile `global.amazon.nova-2-lite-v1:0` | _todo_ | |
| Bedrock: Hindi test prompt reply quality | n/a | _todo_ | |
| Transcribe batch job, Hindi (`hi-IN`) | Supported for batch and streaming | _todo: finished?_ | |
| Transcribe spelling of "Naggar" and "JCB" | n/a | _todo: paste transcript_ | |
| Transcribe custom vocabulary offered for `hi-IN` | Docs suggest yes; confirm in console | _todo_ | |

## AI tools used

- Claude (Anthropic): planning, research and code assistance
- ChatGPT (OpenAI): planning and review

## License

To be added (MIT planned).
