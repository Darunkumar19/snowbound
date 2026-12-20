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
9. Credits: OpenStreetMap contributors (ODbL, road data read through the Overture Maps Foundation extract on AWS Open Data), Census of India 2011. AI tools used are listed in [AI_TOOLS.md](AI_TOOLS.md).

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

## Graph data

`snowbound_core/data/kullu_valley_graph.json`: 36 nodes and 38 roads in the Kullu valley,
built by `scripts/build_kullu_graph.py` (Bhuntar-Manali highway spine, the left-bank road
from Naggar to Aleo, the roads north of Manali to Solang and Kothi, and the Parvati valley
to Pulga). 33 roads can close in a simulated storm; the highway spine never closes.

| What | Source | Status |
|---|---|---|
| Road lengths, `osmWayIds` | OpenStreetMap (ODbL), via Overture Maps release 2026-12-16.0 on AWS Open Data; routed between the chosen end points | Measured |
| Village points | OSM place nodes | Measured |
| Populations (25 villages, 35,146 people) | Census 2011 village totals mapped by name | Approximate; not yet checked against the official Primary Census Abstract |
| Hospitals: DH Kullu, CH Manali, CHC Jari | NHM Himachal delivery-points list (10 Oct 2023) | Placed on the town point; "Jari" is our reading of a scanned list, unconfirmed |
| `isCritical` (Burwa, Malana) | OSM-mapped school buildings | Approximate; OSM school coverage is sparse |
| `clearTimeHours` = 0.5 + 0.35 h/km, depots, machines | none | Modelling assumptions |

Per-node and per-road sources are in `snowbound_core/data/kullu_valley_sources.json`.
`frontend/kullu_valley_roads.geojson` holds the real road shapes for the map.

## Benchmark result (measured in simulation)

100 simulated storms (seeds 1000-1099) on this graph with the rules in
`benchmark/closure_rules.md`; k = 0.2, tuned on seeds 0-49 only. Lower is better.
Full numbers, losing seeds included: `snowbound_core/data/benchmark_results.json`.

| Metric | A (Snowbound) mean | Baseline mean | A wins | Ties | A loses |
|---|---|---|---|---|---|
| Person-hours cut off, vs B (nearest-first) | 115,441 | 128,353 | 86 | 3 | 11 |
| Person-hours cut off, vs C (largest village first) | 115,441 | 121,427 | 67 | 15 | 18 |
| Hours until no village is cut off, vs B | 13.6 | 14.0 | 36 | 41 | 23 |
| Hours until no village is cut off, vs C | 13.6 | 13.8 | 22 | 63 | 15 |
| Person-hours cut off, vs R (random valid choice) | 115,441 | 177,774 | 100 | 0 | 0 |
| Hours until no village is cut off, vs R | 13.6 | 18.8 | 88 | 2 | 10 |

R is a floor, not a rival: each free machine takes a random reachable blocked road
(same frontier and coverage rules, fixed hash per storm so runs repeat).

**Optimality gap on small storms.** On 40 small simulated storms (block probability
0.15, at most 6 blocked roads, seeds from 2000) `snowbound_core/optimal.py` finds the
lowest possible person-hours by exhaustive search under the same move rules. Mean gap
above that best: A 0.19% (matches it in 37 of 40), B 1.03% (36), C 1.21% (36), R 43.68% (3).
This says the heuristic is near the best on small storms only; the 100 test storms are too
big to search, so their gap is unknown.

**The k term.** k was tuned on seeds 0-49 and frozen at 0.2. On the test storms k = 0
scores slightly better (115,368 vs 115,441 person-hours, 0.06%), so the downstream term
adds nothing measurable on this graph. We report it rather than re-tune on test data.

Engine A's heuristic targets person-hours, not the time until the last village is
reconnected, and on that second metric it is close to both baselines. The result holds for
this graph and these closure rules only.

## Deploy (ap-south-1)

Needs AWS CLI, SAM CLI and Python 3.12.

```bash
python scripts/build_layer.py        # copies snowbound_core/ into backend/.layer/
cd backend
sam build
sam deploy --guided --region ap-south-1 --stack-name snowbound \
  --parameter-overrides AllowedOrigin=*
# Optional: Extractor=bedrock BedrockModelId=apac.amazon.nova-lite-v1:0 to classify with Bedrock instead of the rule matcher
cd ..
scripts/upload_samples.sh snowbound   # after recording samples/*.mp3
scripts/sync_frontend.sh snowbound    # writes frontend/config.js + frontend/graph.json
```

Then deploy `frontend/` with Amplify Hosting and redeploy the stack with
`AllowedOrigin=<the Amplify URL>`. If the first deploy rejects the per-route throttling
(`RouteSettings`), comment that block out, deploy, then restore it and deploy again.

## Status

Deployed in `ap-south-1` (stack `snowbound`, dashboard on Amplify). Planning, approval,
timeout escalation and crew reports work on the live stack. Recorded audio needs Amazon
Transcribe, which the account cannot use while it is on the AWS Free plan; spoken, typed and
sample notes go through `/voice-text` instead and need no Transcribe (see below).
`/voice-text` and `/hospital` are new routes: they work on the live site after the next
`sam deploy` and Amplify upload.

- `snowbound_core/data/kullu_valley_graph.json` is the real graph (see "Graph data" below).
- Pick the demo storm with `--find-demo` (tuning seeds only). The sample clips must name
  roads that are blocked in the chosen storm.
- Transcribe is billed per job and the API is public, so `/voice-update` allows 3 notes in flight per session and `VoiceJobsPerDay` (default 200) per UTC day for the whole stack. Set `AllowedOrigin` to the Amplify URL before sharing the link.
- Another valley: set `SNOWBOUND_GRAPH` on the Lambdas to a version-2 graph file (`contracts/graph.json`). The planner has no Kullu-specific code; see [benchmark/scale_test.md](benchmark/scale_test.md) for runs on synthetic graphs of up to about 2,800 roads and 61 hospitals, and its limits.
- Crew transcripts are classified by a rule matcher on the graph's aliases (`snowbound_core/extraction.py`). Bedrock is an optional switch (`Extractor=bedrock`); its `bedrock:InvokeModel` permission is on `*` and should be narrowed if it is ever turned on.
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

## Known status of the live demo

- **Voice notes without Transcribe:** **Speak** records with the microphone and turns the speech into text on the user's device with Whisper (tiny, fine-tuned for Hindi by ARTPARK-IISc, `ARTPARK-IISc/whisper-tiny-vaani-hindi`, Apache-2.0; ONNX conversion `astronova001/whisper-tiny-hindi-ONNX`) running in a Web Worker through transformers.js (Hugging Face, Apache-2.0). The audio never leaves the device; only the text is sent. The first use downloads the model from Hugging Face (about 120 MB, then cached by the browser). The text goes to `POST /voice-text`, where the same rule matcher reads it and the same EVENT# or NOTE# is written, so the DynamoDB stream re-plans exactly as after a transcribed note. The crew's note can also be **typed** (Hindi, Hinglish or English, for example "naggar road khul gayi"), and the three **sample** buttons send the Hindi text of the sample clips. None of these need a paid AWS plan.
- **Recorded or uploaded audio:** in the dashboard both are read on the device by Whisper, the same as Speak. Audio sent to the API directly (`/voice-update`) still goes through Amazon Transcribe, which is blocked on the AWS Free plan.
- **Hospital closures:** click a hospital on the map and choose "Mark hospital closed". Villages that reach only closed hospitals count as cut off, and the stream re-plans. The last open hospital cannot be closed. Reset reopens them all.
- **Machine positions** are plan positions, not live GPS.
- **Roadmap (not built):** weather pre-positioning, SOS from crew, voice confidence, Bedrock fallback.
- **Alerts:** there is no SMS. When a plan is not approved in time it is escalated by **email only**, through an Amazon SNS topic, and only if `EscalationEmail` was set at deploy time.
- **Crew reports:** the dashboard's "Crew reports cleared" button writes the same event a voice note would and starts a re-plan.

## AWS setup checks (region ap-south-1, Mumbai)

Checks we have run. Facts marked "docs" were read from AWS documentation on 17 Dec 2026 and still need confirming in the console.

| Check | Expected (docs) | Result in our account | Checked by / date |
|---|---|---|---|
| Zero spend budget emailing the team | n/a | "My Zero-Spend Budget" exists ($1). | Claude, 19 Dec |
| Bedrock: Amazon Nova Lite in Mumbai (optional) | Not in-region. Use the APAC inference profile `apac.amazon.nova-lite-v1:0` | Blocked: "Operation not allowed" in the playground, so the demo uses the rule matcher | Deepak, 18 Dec |
| Transcribe batch job, Hindi (`hi-IN`) | Supported for batch and streaming | Blocked: `SubscriptionRequiredException`. The account is on the AWS Free plan and Transcribe needs the Paid plan, so **recorded audio does not work on the live demo until the account is upgraded**. Spoken (browser), typed and sample notes use `/voice-text` and do not need Transcribe | Claude, 19 Dec; updated 20 Dec |

## AI tools used

The full list, with what each tool was used for, is in [AI_TOOLS.md](AI_TOOLS.md). Team rules for Claude Code are in [CLAUDE.md](CLAUDE.md).

## License

MIT, copyright 2026 Team Ascend. See [LICENSE](LICENSE).
