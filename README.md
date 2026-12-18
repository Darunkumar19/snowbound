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
| `samples/` | The three demo crew voice clips (recorded by the team) | B |

## Run locally (no AWS needed)

Python 3.12+.

```bash
python -m pip install pytest
python -m pytest                      # unit tests, incl. API shapes vs contracts/
python -m pip install boto3 "moto[dynamodb,stepfunctions]"   # optional: AWS failure-path tests
python benchmark/run.py --quick       # smoke run only, never publish it
python benchmark/run.py --find-demo   # tuning seeds where Engine A beats B and C
python benchmark/run.py               # full run: tune k on 0-49, report on 1000-1099
```

Commit `benchmark/closure_rules.md` before the first full benchmark run.

## Deploy (ap-south-1)

Needs AWS CLI, SAM CLI and Python 3.12.

```bash
python scripts/build_layer.py        # copies snowbound_core/ into backend/.layer/
cd backend
sam build
sam deploy --guided --region ap-south-1 --stack-name snowbound \
  --parameter-overrides BedrockModelId=apac.amazon.nova-lite-v1:0 AllowedOrigin=*
cd ..
scripts/upload_samples.sh snowbound   # after recording samples/*.webm
scripts/sync_frontend.sh snowbound    # writes frontend/config.js + frontend/graph.json
```

Then deploy `frontend/` with Amplify Hosting and redeploy the stack with
`AllowedOrigin=<the Amplify URL>`. If the first deploy rejects the per-route throttling
(`RouteSettings`), comment that block out, deploy, then restore it and deploy again.

## Skeleton status

- `snowbound_core/data/kullu_valley_graph.json` is **placeholder data** (approximate
  coordinates, invented populations). Replace it with the OSM-based graph.
- Pick the demo storm with `--find-demo` once the real graph is in. On the placeholder
  graph the default seed (7) is a tie between all engines. The sample clips must name
  roads that are blocked in the chosen storm.
- `bedrock:InvokeModel` is allowed on `*`; narrow it once the model ID is confirmed.
- The map uses OpenFreeMap vector tiles (Positron style) through MapLibre GL and the
  `@maplibre/maplibre-gl-leaflet` bridge. Design rules are in [docs/DESIGN.md](docs/DESIGN.md).

## Dashboard without the API (fixture mode)

To work on the dashboard before the stack is deployed, serve `frontend/` and open
`index.html?fixture=1`:

```bash
python scripts/make_fixture.py        # rebuild frontend/fixtures/demo.json after graph or engine changes
python -m http.server -d frontend 8000   # then open http://localhost:8000/?fixture=1
```

Fixture mode plays plans, approvals, voice notes, the timeout and replay from
`frontend/fixtures/demo.json`, which `scripts/make_fixture.py` computes with `snowbound_core`.
Only the Hindi transcripts are hand-written. The page shows a "Fixture data, no API" tag.
Never record the live AWS part of the video in fixture mode.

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
