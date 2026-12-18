# Snowbound TRD

Draft, 18 Dec 2026. Written with Claude for team review.

Snowbound is a serverless AWS SAM app in `ap-south-1` around one tested Python package, `snowbound_core`, which the tests, the benchmark and every Lambda run unchanged. Source of truth: `docs/PLAN.md` sections 4 to 10 and 17, and `backend/template.yaml`. Where this TRD and the plan differ, the plan wins. Product requirements are in [PRD.md](PRD.md).

## Stack

| Layer | Choice |
| --- | --- |
| Language | Python 3.12 everywhere (Lambda runtime `python3.12`) |
| Infrastructure as code | AWS SAM, everything in `backend/template.yaml` |
| Region | `ap-south-1` (Mumbai) |
| Core logic | `snowbound_core` shipped as one SAM layer (`CoreLayer`, `BuildMethod: python3.12`) |
| Frontend | Plain HTML, CSS and JS, no build step; Leaflet 1.9.4 + MapLibre GL 5.24.2 + maplibre-gl-leaflet 0.1.4 for OpenFreeMap vector tiles; hosted on Amplify Hosting |
| AI | Amazon Bedrock, Nova Lite through the `apac.amazon.nova-lite-v1:0` inference profile; Amazon Transcribe `hi-IN` |
| Tests | pytest (`pytest.ini` at root); moto for AWS tests (they skip without it) |

## AWS components

| Component | Resource | Role |
| --- | --- | --- |
| API Gateway HTTP API | `HttpApi` | Public routes, CORS, per-route throttling |
| Lambda | `ApiFunction` | All HTTP routes |
| Lambda | `ExtractFunction` | Transcribe result to Bedrock extraction to idempotent state write |
| Lambda | `ReplanFunction` | Runs Engine A, writes PLAN#, starts approval execution |
| Lambda | `TokenFunction` | Stores the Step Functions task token on PLAN# |
| Lambda | `OutcomeFunction` | APPLY, REJECT or ESCALATE, branching on `action` |
| DynamoDB | `StateTable` | Single table, on-demand, TTL on `expiresAt`, Streams `NEW_IMAGE` |
| S3 | `AudioBucket` | `uploads/`, `transcripts/` (48 h lifecycle), `samples/` (kept) |
| SQS | `ReplanFailureQueue` | On-failure destination for the stream mapping |
| Step Functions | `PlanApprovalStateMachine` | Standard workflow, callback approval with timeout |
| EventBridge | Rule | Transcribe job state COMPLETED or FAILED |
| Amplify Hosting | (console) | Serves `frontend/` |

## Request flows

**Plan now (manual).**

1. Browser calls `POST /plans` with `X-Session-Id`.
2. `ApiFunction` calls the same `plan_and_start()` code as `ReplanFunction`.
3. Engine A runs; PLAN# is written as PENDING; a Step Functions execution named `planId` starts.
4. `TokenFunction` stores the task token; the state machine waits for a decision.

**Crew voice note (async).**

1. Browser gets a presigned POST from `/upload-url` (exact key, 5 MB max), uploads to `uploads/<sessionId>/<eventId>.<ext>`.
2. `POST /voice-update` checks the object (or copies a sample) and starts a Transcribe `hi-IN` job named `snowbound_<sessionId>_<eventId>`; returns 202.
3. EventBridge fires on COMPLETED or FAILED and invokes `ExtractFunction`.
4. `ExtractFunction` sends the transcript plus all road and machine names and aliases to Bedrock, validates the returned IDs, and writes STATE + EVENT# in one transaction (or a NOTE#).
5. A DynamoDB Streams filter (INSERT of `EVENT#` only) invokes `ReplanFunction`, which supersedes the old plan and starts a new approval.

**Decision.** `POST /plans/{id}/decision` moves the plan PENDING to APPROVING (or REJECTING), then calls `SendTaskSuccess`. The state machine routes to `OutcomeFunction` APPLY or REJECT; a timeout routes to ESCALATE.

## API

| Route | Purpose | Throttle (req/s, burst) |
| --- | --- | --- |
| `GET /state` | Lazily create session; return state, plan, notes, events, flags, benchmark | 50, 100 |
| `POST /session/reset` | Stop executions, clear items, reseed, stamp `lastResetAt` | 15, 30 |
| `POST /replay/run` | Simulator frames for A, B, C on the session storm | 15, 30 |
| `POST /plans` | Run Engine A now and start approval | 15, 30 |
| `POST /plans/{id}/decision` | APPROVE or REJECT | 15, 30 |
| `POST /upload-url` | S3 presigned POST | 2, 5 |
| `POST /voice-update` | `{key}` or `{source: "sample", sampleId}`; start Transcribe | 2, 5 |

HTTP API throttles are shared by all callers of a route, not per browser. CORS allows `Content-Type, X-Session-Id, X-Demo-Timeout`.

## Core engine (`snowbound_core`)

**Two reachability sets, never merged.**

- **H, hospital-connected:** nodes with an open path to any hospital via open link roads and the always-open spine. Used only for the cut-off definition and metrics. A village is cut off if and only if it is not in H.
- **R, machine-reachable:** depots, open spine nodes, each machine’s current node, and everything reachable from them over open edges. Used only for frontier edges and travel times.

**Shared assignment loop (all three engines).**

1. A frontier edge is a blocked edge (u, v) with u in R and v not in R.
2. For each free machine and frontier edge, compute travel time to u over open edges inside R.
3. Score each pair with the engine’s rule; take the best; mark machine busy and edge assigned (no double-booking).
4. Coverage rule: add the nodes that edge reconnects to a `covered` set, recompute downstream values for the rest, skip edges whose marginal reconnected population is 0. This stops two machines working the same ring from both sides.
5. Repeat until no free machine or useful edge remains. Output per assignment: `etaStartMin`, `etaClearedMin`, `reconnects[]`, `marginalPopulation`, `score`.

**Scoring rules.** A bounded BFS (depth 5) from v gives `P_down` (cut-off population reached), `w_crit` (1.5 if the region holds an `isCritical` node, else 1.0) and `T_down` (clear time of blocked edges there).

| Engine | Score (higher is better) |
| --- | --- |
| A, Frontier Heuristic | `P_down * w_crit / (travelTime + clearTime + k * T_down)`, `k` = 0.2 tuned |
| B, Nearest-First | `-travelTime`, among edges with marginal population above 0 |
| C, Biggest-Village-First | 1 for the frontier edge on the shortest path to the largest uncovered cut-off village, else 0; ties by travel time |

**Time model.** Replay and benchmark use a simulated clock (event by event). The live session is driven by crew reports: approving marks machines ASSIGNED; an edge opens only when a crew note says CLEARED. Live ETAs are estimates computed at `plannedAt`.

## Benchmark

Closure rules are committed in `benchmark/closure_rules.md` before results: every link road closes with probability 0.45, clear time = base x uniform(0.7, 1.6), `random.Random(seed)`, roads in sorted id order. `k` is tuned on seeds 0 to 49; results are reported on 1000 to 1099 and never re-tuned. Output: per metric and per baseline, means, worst storm, largest loss, win, tie (within 0.01 h) and loss rates, losing seeds, git commit. Not modelled: avalanches, weather while clearing, shifts, fuel, mid-run breakdowns, roads re-closing.

## Graph data

On open PR 4: 36 nodes, 38 real OpenStreetMap road segments, 3 hospitals, 5 machines, built by `scripts/build_kullu_graph.py` from OSM data via Overture Maps on AWS Open Data. Unverified: census mapping, the hospital read as “CHC Jari”, Devanagari aliases.

## Frozen contracts (`contracts/`)

Three JSON shapes are frozen; a change needs owners A, B and C to agree, and `tests/test_contracts.py` must pass.

- **Graph** (`graph.example.json`): `nodes` (id, name, lat, lon, population, isHospital, isCritical, isDepot, isSpine), `edges` (id, u, v, name, aliases, lengthKm, clearTimeHours, isSpine, osmWayIds), `machines` (id, aliases, type, startNode, speedKmh).
- **Plan** (`plan.example.json`): planId, trigger (MANUAL or EVENT), triggerEventId, engine, plannedAt, status, assignments\[\], idleMachines\[\], metrics.
- **State** (`state.example.json`): sessionId, blockedEdges, machines, cutOffVillages, pendingVoiceJobs, replanPending, currentPlan (+ approvalDeadline), notes, events, benchmark, lastResetAt.

## DynamoDB single table

PK `SESSION#<id>` for all items.

| SK | Holds | Triggers Streams re-plan |
| --- | --- | --- |
| `STATE#CURRENT` | blockedEdges, machines (FREE, ASSIGNED, BROKEN), currentPlanId, pendingVoiceJobs (set), replanPendingSince, approvalTimeoutSeconds, lastResetAt, expiresAt | No (MODIFY) |
| `EVENT#<eventId>` | roadId, machineId, status, transcriptHi, source | Yes (INSERT) |
| `NOTE#<id>` | kind (UNCLEAR, NO\_CHANGE, FAILED, EXPIRED, REPLAN\_FAILED), message, transcriptHi | No |
| `PLAN#<planId>` | plan contract fields, taskToken, executionArn, decidedAt | No |

Crew update semantics: CLEARED opens a blocked edge and frees its machine; BLOCKED closes an open edge; MACHINE\_BROKEN marks the machine BROKEN and leaves its edge blocked. Anything that would not change state becomes a NO\_CHANGE note.

## Plan approval state machine

Standard workflow (Express does not support `.waitForTaskToken`). Plan status moves through these transitions:

| From | Trigger | To | Applies changes |
| --- | --- | --- | --- |
| (new) | ReplanFunction or `POST /plans` | PENDING | No |
| PENDING | Decision endpoint, APPROVE | APPROVING | No |
| PENDING | Decision endpoint, REJECT | REJECTING | No |
| APPROVING | OutcomeFunction APPLY, still current plan | APPROVED | Yes, machines ASSIGNED in one transaction |
| APPROVING | APPLY, but a newer plan is current | SUPERSEDED | No |
| REJECTING | OutcomeFunction REJECT | REJECTED | No |
| PENDING or APPROVING | Timeout (`States.Timeout`) | ESCALATED | No |
| PENDING or APPROVING | A newer plan is created | SUPERSEDED, then StopExecution | No |
| APPROVING | Transient error on SendTaskSuccess | PENDING (rollback), HTTP 503 | No |

`StoreTaskToken` uses `lambda:invoke.waitForTaskToken` with `TimeoutSecondsPath` reading `approvalTimeoutSeconds`: 900 s normally, 30 s in demo mode, clamped server-side to 15 to 900. A decision that hits `TaskTimedOut`, `InvalidToken` or `TaskDoesNotExist` returns 409. After REJECTED or ESCALATED the UI offers Re-plan now.

## Engineering safeguards

Each one fixes a known failure (PLAN.md section 9).

| Safeguard | How |
| --- | --- |
| No re-plan loop | Stream filter matches only INSERT with SK beginning `EVENT#`; PLAN# and STATE updates never retrigger |
| Atomic event and state | One `TransactWriteItems` writes the state change and EVENT#; ReplanFunction reads STATE with ConsistentRead |
| Idempotent under retries | `EVENT#<eventId>` from the job name with `attribute_not_exists`; `planId` = `p-` + eventId; execution name = planId |
| Session ID validated | UUID v4 regex on every route and async path; 400 or drop otherwise |
| Job name parsing | `snowbound_<sessionId>_<eventId>`; eventId = `<epochMillis>-<6 lowercase alphanumerics>` |
| Reset guard | Drop any job whose eventId epoch is before `lastResetAt` |
| Lazy, self-healing state | `/state` creates STATE#CURRENT if missing; writes refresh 24 h TTL; async functions write an EXPIRED note if state is gone |
| Poison-pill protection | Stream BatchSize 1, 2 retries, SQS on-failure queue; stale `replanPendingSince` shows “re-plan failed” |
| Bounded AI | Bedrock returns only `{road_id, machine_id, status}` with status in CLEARED, BLOCKED, MACHINE\_BROKEN; 12 s client timeout in a 25 s Lambda; IDs validated against the graph before any write |
| Visible bad extractions | Invalid, already-open or already-broken results become NOTE#, never EVENT# |
| Adaptive polling | Poll `/state` every 3 s while a voice job or re-plan is pending, 10 s while a plan awaits a decision, else stop; pause when tab hidden |
| Bedrock IAM | On PR 6: `bedrock:InvokeModel` only on the `apac.amazon.nova-lite-v1:0` profile and the model in its destination Regions, with an inference-profile condition |
| S3 hygiene | 48 h expiry scoped to `uploads/` and `transcripts/`; `samples/` untouched; 5 MB upload cap |
| Audio formats | Map browser MIME (Chrome WebM/Opus, Safari MP4) to extension and Transcribe `MediaFormat` |

## Security and secrets

- No login in the demo; session isolation is by random UUID v4 per browser. Cognito is a documented next step.
- Never commit keys, account IDs, `.env`, `samconfig.toml` or `frontend/config.js`. Config comes from environment variables or SAM parameters.
- Frontend inserts data with `textContent`, never `innerHTML`; CDN libraries load with SRI hashes.
- Zero-spend AWS budget alert is set.

## Testing

Run `pytest` from the repo root before every push; install moto so AWS tests run instead of skipping. 58 tests passed with moto after PR 1’s fix commit.

**Engine tests (owner A, minimum list).**

- Cut-off uses H: a village beside a hospital inside a closed pocket is not cut off.
- Frontier edges use R: a hospital behind a blocked road is not a travel start point.
- Ring reachability, and ring double-assignment (only one of two machines sent into the same region), for A, B and C.
- `w_crit` is 1.5 only when the region holds an `isCritical` node.
- No double-booking of machine or edge.
- All three engines see identical storms and timing for a seed.
- Benchmark runs end to end on two seeds and writes per-metric results.
- `tests/test_contracts.py` keeps the frozen contracts honest.

**Live pipeline tests (Gate 2, owner B).** Approve; reject; 30 s timeout; approve at the last second; a second voice note while a plan is pending; the same event invoked twice (no second plan or execution); real Chrome and Safari clips; “Naggar” and “JCB-03” map correctly; two browsers stay independent.

**UI checks (owner C).** Fixture mode (`index.html?fixture=1`) for design work; outsider test with no instructions; phone layout.

## Deploy

1. AWS account activated; Bedrock model access for Nova Lite and Transcribe `hi-IN` confirmed in `ap-south-1`.
2. Install SAM CLI; `sam build` and `sam deploy` from the PR 6 branch (or `main` once merged). Outputs: `ApiUrl`, `BucketName`, `StateMachineArn`, `ReplanFailureQueueUrl`.
3. `scripts/upload_samples.sh` puts the three clips in `samples/`.
4. `scripts/create_vocabulary.sh` creates `snowbound-hi` if `hi-IN` custom vocabularies are supported; `/voice-update` passes it only when READY.
5. `scripts/sync_frontend.sh` writes `config.js` with the API URL and copies the graph into frontend/; then zip `frontend/` and upload it to Amplify Hosting by hand (or connect the repo).
6. Run Gate 2 on the live Amplify URL. Keep the stack up through judging.

## Status on 18 Dec 2026

| Item | Where | State |
| --- | --- | --- |
| Plan, contracts, skeleton, CLAUDE.md, AI\_TOOLS.md, license | `main` (PRs 1, 2) | Merged |
| Real Kullu graph and published benchmark | PR 4 | Open, waiting on teammate review |
| Design brief, survey-office restyle, fixture mode | PR 5 | Open |
| PRs 4 and 5 merged, OSM shapes on map, ARCHITECTURE.md, WRITEUP.md draft | PR 7 | Open; not yet viewed in a browser with tiles |
| Narrow Bedrock IAM, Step Functions retries, 5 MB limit | PR 6 | Open, not deployed |
| AWS account | DK’s account | Blocked: “account is being verified” since about 10:35 AM |

## Verify before claiming

- [ ] Transcribe EventBridge payload shape (job name and status; creation time believed absent, unverified).
- [ ] Transcribe custom vocabulary for `hi-IN` batch jobs in `ap-south-1`, and whether a CloudFormation resource exists.
- [ ] Nova Lite inference profile ARN and its destination Regions, from the console, before deploy.
- [ ] Census mapping, “CHC Jari”, `isCritical` flags and Devanagari aliases.
- [ ] OSM attribution visible on the map.
- [ ] Contract question: add `transcriptHi` to `public_event` (needs A, B and C).
