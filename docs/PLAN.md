# Snowbound — Clean Idea and Execution Plan (WeMakeDevs x AWS Winter Hacks)

Status: final, corrected version (v4). Built from your plan drafts plus every review fix, including the end-to-end flow review.
Window: Thu 17 Dec 2026 8 AM IST to Sun 20 Dec 2026 midnight IST. Target submit: Sun 6 PM IST.
Stack: Python 3.12 everywhere (engines, simulator, tests, Lambdas), AWS SAM in `ap-south-1`, Leaflet + OpenFreeMap on AWS Amplify Hosting.

---

## 0. One-line pitch

A dispatch assistant for a snow-clearing engineer. It decides which blocked roads to clear first so fewer villages stay cut off from a hospital. A Hindi voice note from a field crew triggers a re-plan, and a human approves it. A 100-storm benchmark measures it against two fair baselines, and says so when it loses.

## 1. Honesty rules (put these in the README and say them in the video)

1. Roads are real OpenStreetMap segments. Which agency maintains each road is NOT verified (OSM does not reliably record this). Label them "OpenStreetMap road segments".
2. Village populations are approximate (Census 2011 based). Junction population = 0 is a modelling assumption. `isCritical` flags (sub-health centre, school) are approximate unless confirmed.
3. Storm closures are SIMULATED. They are not a real record of any road being blocked.
4. The optimizer is a heuristic, not an optimal solver. Benchmark results hold for THIS graph and THESE closure rules only.
5. If a baseline wins some storms, report it. Ties are reported separately.
6. Say "measured in simulation", never "proven" or "guaranteed".
7. No claim that any engineer or department uses or endorses this.
8. ETAs in the live demo are estimates from the plan, not tracked progress (section 4, time model).
9. List all AI tools used in the README. Credit OSM (ODbL) and Census 2011. (Open-Meteo is not used, so it is not credited.)

## 2. Checked facts (cite only these)

- Late Jan 2026 Himachal snowstorms: closures reached about 1,291 roads with 385 machines deployed (All India Radio, 24 Jan 2026). Other reports on other days gave smaller counts (535 roads / 264 machines; 889 roads), so say "peaked at about 1,291 closed roads in late January 2026".
- Not verified: a Kullu-only road count for that date. Do not state one.
- Not verified: which agency clears which stretch (BRO led the Atal Tunnel corridor clearance in one March 2026 report; PWD clears many link roads). Say: "we treat the main valley road as the open spine; which agency clears each stretch varies."

## 3. Scope

### The person and the moment
An Executive Engineer in a Kullu valley division, 6 AM after a heavy snowfall. The engineer has about 5 to 6 machines and 12 to 18 blocked link roads. Nearest-first clearing can leave upstream villages cut off from hospitals for longer.

### Build (must ship)
1. `snowbound_core` Python package: shared simulator, shared assignment loop, three scoring rules (Engine A Frontier Heuristic, B Nearest-First, C Highest-Population-First). Used unchanged by pytest, the benchmark and the Lambdas.
2. pytest suite (section 17 list) plus the tune/test benchmark with commit-stamped JSON.
3. Voice pipeline: S3 → Transcribe (hi-IN, custom vocabulary if supported) → EventBridge (COMPLETED and FAILED) → Bedrock (strict enum, with road and machine names) → idempotent validated write.
4. Plan creation two ways: `POST /plans` (the 6 AM initial plan, and "Re-plan now") and event-driven (filtered DynamoDB Streams after a crew update). Both go to Step Functions (Standard) with approve, reject and timeout branches.
5. Dashboard on Amplify: map (red to green), benchmark card, "Plan now" / "Re-plan now" button, plan card with per-machine ETA schedule, approve/reject, voice upload, Simulate button (3 sample clips), reset button, adaptive polling of `GET /state` (section 9, item 18).

### Cut (do not build)
Amazon Location Service; live weather polling (not built; storms are simulated, no weather data is used); state-wide GIS; OR-Tools (only if Day 2 finishes early); Cognito (document as next step); WebSockets; two synchronized animated maps (single map with baseline toggle is the default; split-screen only if time allows).

## 4. Definitions

**Two different reachability sets (do not merge them):**
- **Hospital-connected set H:** every node with an open road path to at least one hospital/health-centre node, via open link roads and the open valley spine. Used ONLY for the cut-off definition and the metrics.
- **Machine-reachable set R:** depots, open spine nodes, each machine's current node, and everything reachable from them over open edges. Used ONLY for frontier edges and travel times. A hospital behind a blocked road is NOT in R until a road to it is cleared.

**Cut off:** a village is cut off if and only if it is not in H. (A village next to a hospital inside a closed pocket is NOT cut off; it still reaches a hospital.) Used identically by every engine, the simulator and the metrics code. Unit-tested.

**Metrics (per storm, per engine):**
1. Person-hours cut off = integral over time of the total population of cut-off villages.
2. Hours to access restored = time until no village is cut off. (Every closed edge is clearable in this model, so this is always finite.)

**Time model (be explicit, it is not the same in replay and live):**
- **Replay and benchmark:** a simulated clock in the shared simulator. Machines travel and clear at modelled speeds; time advances event by event.
- **Live session:** driven by crew reports, not a clock. Approving a plan marks machines `ASSIGNED` to edges. An edge opens only when a crew note says it is cleared; that frees its machine and triggers a re-plan. Plan ETAs are estimates computed at `plannedAt` and are shown as "estimated", not tracked.

## 5. Graph data (`kullu_valley_graph.json`)

- About 25 to 30 nodes: 10 to 15 villages (real OSM coordinates, approximate populations), junctions (population 0), 2 to 3 health centres (`isHospital`), 1 to 2 depots (`isDepot`), plus open valley spine nodes (`isSpine`). Villages that hold a sub-health centre or school get `isCritical: true` (approximate).
- About 30 to 40 edges: OSM segments with `name`, `aliases` (Latin and Devanagari spellings a crew might say), `lengthKm`, `clearTimeHours`, `isSpine` (always open), `osmWayIds`. Closure flags are generated per storm seed.
- Machines have `id`, `aliases` (e.g. "JCB 3", "जेसीबी तीन"), type, start node, speed.
- Include at least one ring (alternate path) and at least one hospital that can be cut off in a pocket, so both reachability sets are exercised.
- Hand-build it. Do not attempt full GIS ingestion.

## 6. Engines: shared loop, three scoring rules

All three engines run in the SAME simulator with the SAME assignment loop. They differ only in how they score a (machine, frontier edge) pair. This keeps the comparison fair: any advantage comes from the scoring, not from extra rules only Engine A gets.

### Shared assignment loop (all engines)
1. Compute R (section 4). A **frontier edge** is a blocked edge (u, v) with u in R and v not in R.
2. For every free machine and frontier edge, compute `travelTime(m, u)` over open edges inside R.
3. Score every pair with the engine's rule. Take the best pair, mark the machine busy and the edge assigned (no double-booking).
4. **Coverage rule:** add the nodes that edge will connect to R into a `covered` set. Recompute downstream values for the remaining frontier edges with `covered` excluded. Skip any edge whose marginal reconnected population is 0. On a ring this stops two machines being sent to reconnect the same villages from two sides.
5. Repeat until no free machine or no useful frontier edge remains. Left-over machines are `idle`.
6. Output, per assignment: `etaStartMin` (travel), `etaClearedMin` (travel + clear), `reconnects[]`, `marginalPopulation`, `score`.

The simulator calls this loop at t = 0 and whenever a machine finishes or breaks.

### Scoring rules
For a frontier edge e = (u, v), a bounded BFS from v into nodes not in R and not covered (depth ≤ 5) gives:
- `P_down`: population of cut-off villages reached (villages already in H count as 0).
- `w_crit`: 1.5 if that region contains an `isCritical` node, else 1.0.
- `T_down`: total clearing time of blocked edges in that region.

| Engine | Score (higher is better) |
|---|---|
| A, Frontier Heuristic | `P_down * w_crit / (travelTime(m, u) + clearTime(e) + k * T_down)`, `k` starts at 0.4 and is tuned (section 7) |
| B, Nearest-First | `-(travelTime(m, u))` among edges with marginal population > 0 |
| C, Highest-Population-First | Target the largest-population cut-off, uncovered village; score is 1 for the frontier edge on the shortest path to it, else 0; ties broken by travel time |

## 7. Benchmark protocol (honest by construction)

1. Write the closure-generation rules BEFORE looking at results (probability a link road is blocked, distribution of clear times, machine breakdown chance if any). Commit them as `benchmark/closure_rules.md`.
2. Tune `k` on 50 tuning seeds only. Freeze it in code.
3. Report on 100 unseen test seeds. Do not re-tune after seeing them.
4. For EACH metric separately, against B and against C separately, report: A's mean, the baseline's mean, A's worst storm, the largest single-storm loss of A against that baseline, strict win rate (A strictly lower), tie rate (equal within 0.01 h), loss rate.
5. List the seeds where the baseline wins.
6. Save as `benchmark/results.json` stamped with the git commit hash. The dashboard shows this file.
7. Card caveat: "100 simulated storms on this graph with these closure rules".

## 8. Architecture (AWS SAM, everything in `template.yaml`)

```
Browser (Amplify)  --HTTPS, X-Session-Id (UUID v4), optional X-Demo-Timeout-->  API Gateway HTTP API
  GET  /state                 lazily create session state; return state, plan, notes, flags, benchmark
  POST /session/reset         stop executions, clear session items, reseed state, stamp lastResetAt
  POST /replay/run            simulator timeline frames for A, B, C on the session's storm
  POST /plans                 run Engine A now, start approval (initial 6 AM plan and "Re-plan now")
  POST /upload-url            S3 presigned POST, exact key uploads/<sessionId>/<eventId>.<ext>
  POST /voice-update          { key } or { source: "sample", sampleId }; HeadObject check
                              (or CopyObject from samples/); StartTranscriptionJob (hi-IN, async); 202
  POST /plans/{id}/decision   APPROVE | REJECT

Voice pipeline (async, no 30 s API limit issue):
  Transcribe job -> EventBridge rule (status COMPLETED or FAILED) -> ExtractStatusFunction
     parse sessionId + eventId from job name; validate both
     drop if eventId epoch < lastResetAt (remove from pendingVoiceJobs)
     FAILED: put NOTE# "transcription failed"; remove from pendingVoiceJobs
     read transcript JSON from S3 (transcripts/)
     Bedrock with road names/aliases and machine aliases -> strict enum JSON
     valid and changes state:
        TransactWriteItems =
          Update STATE#CURRENT (apply change, remove job from pendingVoiceJobs,
                                set replanPendingSince = now)
          Put EVENT#<eventId> with attribute_not_exists  (idempotent)
     valid but no change (road already open, machine already broken)
        or invalid: put NOTE#<eventId> with attribute_not_exists; remove job from pending; no replan

Re-plan + approval:
  DynamoDB Streams (filter: INSERT and SK begins_with "EVENT#", BatchSize 1,
                    MaximumRetryAttempts 2, OnFailure -> SQS queue)
    -> ReplanFunction  (POST /plans calls the same plan_and_start() code directly)
         GetItem STATE#CURRENT with ConsistentRead
         planId = "p-" + eventId   (manual: "p-m-" + epochMillis + "-" + random)
         supersede the plan in STATE.currentPlanId if PENDING or APPROVING
           (conditional update -> SUPERSEDED, then StopExecution, ignore already-ended)
         run Engine A; Put PLAN#<planId> (PENDING) with attribute_not_exists
         Update STATE: currentPlanId = planId, remove replanPendingSince
         StartExecution(name = planId)   (same name twice = no second execution)
    -> PlanApprovalStateMachine (type STANDARD)
         StoreTaskToken (lambda:invoke.waitForTaskToken, TimeoutSecondsPath)
           writes $$.Task.Token and $$.Execution.Id to PLAN#
         Choice on decision:
           APPROVE -> PlanOutcomeFunction(action APPLY)
           REJECT  -> PlanOutcomeFunction(action REJECT)
         Catch States.Timeout -> PlanOutcomeFunction(action ESCALATE)
```

Functions: Api handlers (state, reset, replay, plans, upload-url, voice-update, decision), ExtractStatusFunction, ReplanFunction, StoreTaskTokenFunction, PlanOutcomeFunction (one handler, branches on `action`). `snowbound_core` ships as one SAM layer (`CoreLayer`, `BuildMethod: python3.12`) attached to every function, so the Lambdas run the exact code pytest tests.

## 9. Engineering safeguards (each one fixes a known failure)

1. **No replan loop.** The stream filter only matches INSERT of `EVENT#` items. PLAN# writes and STATE#CURRENT updates (MODIFY) never retrigger it. Reset deletes are REMOVE events, also ignored.
2. **Atomic event and state.** One `TransactWriteItems` writes the state change and the event. `ReplanFunction` reads STATE#CURRENT with ConsistentRead.
3. **Idempotent under retries.** EventBridge and Lambda async delivery are at-least-once. The event key is `EVENT#<eventId>` (from the job name, not processing time) with `attribute_not_exists`, so a retried extraction cannot create a second event. A transaction that fails only because the event already exists is treated as success. `planId` derives from `eventId`, the PLAN# put uses `attribute_not_exists`, and the execution name is the `planId`, so a retried `ReplanFunction` cannot create a second plan or execution.
4. **Session ID is validated everywhere.** Every route and every async function checks `sessionId` against `^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$` and rejects anything else with 400 (or drops the job). The presigned POST pins the exact key and a `content-length-range` up to 5 MB. This also guarantees no underscore in the session ID.
5. **Job name parsing.** Job name `snowbound_<sessionId>_<eventId>`, allowed characters `[0-9a-zA-Z._-]`. `eventId` = `<epochMillis>-<6 random lowercase alphanumerics>`, validated by regex. Underscore is only the delimiter.
6. **Reset guard without a lookup.** `eventId` carries the start epoch. `ExtractStatusFunction` ignores any job whose epoch is before `STATE#CURRENT.lastResetAt`. Do not rely on the EventBridge event containing a creation time; as I recall it carries job name and status only. Verify one real payload on Day 1.
7. **Lazy, self-healing session state.** `GET /state` creates `STATE#CURRENT` from the seed storm with `attribute_not_exists` if it is missing (first visit or TTL expiry). A missing `lastResetAt` counts as 0. Every write refreshes `expiresAt` (now + 24 h) on STATE#CURRENT. If an async function finds no state, it writes a NOTE# "session expired, press Reset" and stops.
8. **Standard workflow only.** `.waitForTaskToken` callbacks are not supported on Express workflows. Set `Type: STANDARD`.
9. **Valid callback pattern.** `lambda:invoke.waitForTaskToken` to a Lambda that stores the token (the DynamoDB integration cannot do callbacks). `TimeoutSecondsPath` reads `approvalTimeoutSeconds` (900 normal, 30 demo), clamped server-side to 15 to 900 from a session setting or `X-Demo-Timeout`.
10. **Decision state machine (no stuck APPROVING).**
    - Decision endpoint: conditional update `PENDING -> APPROVING` (or `REJECTING`), set `decidedAt`. Then `SendTaskSuccess`.
    - `TaskTimedOut` / `InvalidToken` / `TaskDoesNotExist`: return 409 "plan changed or expired, refresh". The plan's final status is set by ESCALATE or SUPERSEDE, both of which accept APPROVING.
    - Throttling or other transient error: roll back `APPROVING -> PENDING` conditionally and return 503 "try again".
    - APPLY: one transaction with conditions `PLAN.status = APPROVING` and `STATE.currentPlanId = planId`; sets PLAN APPROVED and marks machines ASSIGNED. If the condition fails, mark the plan SUPERSEDED, apply nothing.
    - ESCALATE: conditional on status IN (`PENDING`, `APPROVING`) -> ESCALATED. Logs and notifies, applies nothing.
    - REJECT: `REJECTING -> REJECTED`, applies nothing.
    - After REJECTED or ESCALATED the UI shows "Re-plan now" (`POST /plans`).
11. **Supersede is safe mid-approval.** `ReplanFunction` supersedes the current plan if it is PENDING or APPROVING, then calls `StopExecution`. A decision that races with it gets 409 from item 10.
12. **Poison-pill protection.** BatchSize 1, 2 retries, SQS on-failure destination. One bad event cannot stall a shard for 24 hours. If a replan finally fails, `replanPendingSince` expires (item 18) and the UI shows "re-plan failed, press Re-plan now".
13. **Bad or redundant extraction is visible.** Invalid output, "already open", or "already broken" becomes a NOTE# (never EVENT#), shown in the UI, and does not replan.
14. **Bounded AI.** Bedrock (12 s client timeout inside a 25 s Lambda timeout) returns only `{road_id, machine_id, status}` with status in `CLEARED | BLOCKED | MACHINE_BROKEN`. The prompt lists every edge's `id`, `name` and `aliases`, and every machine's `id` and `aliases`. Code validates the returned IDs against the graph before any write.
15. **Throttling is global per route, not per browser.** HTTP API route limits are shared by all callers. Set `GET /state` 50 req/s burst 100; `/replay/run`, `/plans`, `/session/reset`, `/plans/{id}/decision` 15 req/s burst 30; `/upload-url` and `/voice-update` 2 req/s burst 5 (protects Transcribe and Bedrock). The UI shows "busy, retrying" on 429 and backs off (1 s, 2 s, 4 s). AWS Budget alert on Day 1.
16. **CORS.** API allows `Content-Type, X-Session-Id, X-Demo-Timeout`. S3 bucket allows POST from the Amplify origin.
17. **S3 lifecycle.** Separate 48 h expiry rules scoped to `uploads/` and `transcripts/` only. Sample clips live in `samples/`, untouched.
18. **Dashboard sees every new plan (adaptive polling).** `/state` returns three signals:
    - `pendingVoiceJobs`: string set of eventIds, added by `/voice-update`, removed on EVENT#, NOTE#, FAILED and reset-drop paths. Entries older than 3 minutes (epoch is in the eventId) are ignored by `/state`.
    - `replanPendingSince`: set in the same transaction as EVENT# (and by `POST /plans`), removed by `ReplanFunction` after PLAN# is written. Ignored if older than 2 minutes.
    - the current plan's status.
    Browser polls every 3 s while a voice job or a replan is pending, every 10 s while the plan is PENDING or APPROVING, and stops otherwise or when the tab is hidden. This closes the gap between the event write and the plan write.
19. **Bedrock cross-region profiles.** If you use an inference profile, grant `bedrock:InvokeModel` on both the profile ARN and the underlying model ARNs in every region it can route to.
20. **Browser audio formats.** Chrome records WebM/Opus, Safari records MP4. Map MIME type to extension and Transcribe `MediaFormat`. Test a real recorded clip early.
21. **Simulate button runs the real pipeline.** `POST /voice-update` with `source: "sample"` copies `samples/<sampleId>` to `uploads/<sessionId>/<eventId>.<ext>` and starts a normal job. Three clips, cycled: road cleared, machine broken, deliberately unclear (shows the NOTE# path). Because the first clip only works once per session, the UI picks the next clip that still changes state, or suggests Reset.
22. **Transcribe custom vocabulary (optional accuracy boost).** Vocabulary `snowbound-hi` (`hi-IN`) lists every village, road and machine name. Check the CloudFormation resource reference for a Transcribe vocabulary resource; if it exists, define it in `template.yaml`, otherwise create it with `scripts/create_vocabulary.sh` (`aws transcribe create-vocabulary`) after `sam deploy`. Creation is async: the script waits until the state is `READY`, and `/voice-update` only passes `VocabularyName` when the vocabulary is READY. **Verify on Day 1** that `hi-IN` batch jobs accept custom vocabularies in `ap-south-1` and which characters and columns (`DisplayAs`) are allowed. Do not depend on `DisplayAs`: Bedrock plus the alias list does the ID mapping either way.

## 10. DynamoDB (single table `SnowboundStateTable`)

On-demand billing, TTL on `expiresAt`, Streams `NEW_IMAGE`.

| Entity | PK | SK | Attributes |
|---|---|---|---|
| Session state | `SESSION#<id>` | `STATE#CURRENT` | blockedEdges[], machines[] (id, status FREE/ASSIGNED/BROKEN, atNode, edgeId), currentPlanId, pendingVoiceJobs (SS), replanPendingSince, approvalTimeoutSeconds, lastResetAt, updatedAt, expiresAt |
| Crew event | `SESSION#<id>` | `EVENT#<eventId>` | roadId, machineId, status, transcriptHi, source (VOICE/SAMPLE), expiresAt |
| UI note | `SESSION#<id>` | `NOTE#<eventId or ts>` | kind (UNCLEAR, NO_CHANGE, FAILED, EXPIRED, REPLAN_FAILED), message, transcriptHi, expiresAt (does not trigger Streams) |
| Dispatch plan | `SESSION#<id>` | `PLAN#<planId>` | trigger (MANUAL/EVENT), triggerEventId, assignments[] (machineId, edgeId, etaStartMin, etaClearedMin, reconnects[], marginalPopulation, score), idleMachines[], plannedAt, status (PENDING, APPROVING, REJECTING, APPROVED, REJECTED, SUPERSEDED, ESCALATED), taskToken, executionArn, metrics, decidedAt, expiresAt |

**How crew updates change state:** CLEARED on a blocked edge opens it and frees any machine assigned to it. BLOCKED on an open edge closes it. MACHINE_BROKEN marks the machine BROKEN; its edge stays blocked. Anything that would not change state becomes a NOTE# (`NO_CHANGE`).

## 11. Schedule (IST)

### Day 1, Thu 17 Dec evening
- 6:00 to 6:30 PM: AWS Budget alert; fresh public GitHub repo (no pre-event commits, never squash); check Bedrock model access and Transcribe hi-IN in `ap-south-1`, including custom vocabulary support. **Commit the JSON contracts in section 17 as fixture files before anyone codes.**
- 6:30 to 9:45 PM: hand-build graph (with names and aliases); write closure rules; implement `snowbound_core` (simulator, shared loop, three scoring rules); pytest list in section 17; tune on 50 seeds; run 100 test seeds; export commit-stamped JSON.
- 9:45 to 11:30 PM: `template.yaml` skeleton (table with Streams and TTL, bucket with CORS and prefix lifecycle, HTTP API with CORS and throttling, CoreLayer, `/state` with lazy create, `/session/reset`, `/replay/run`); `sam deploy`. If solo and behind, move deploy to Day 2 morning.
- **Gate 1:** pytest green. Check one real Transcribe EventBridge payload (COMPLETED and, if you can force one, FAILED) when you first test it.

### Day 2, Fri 18 Dec
- 9:00 AM to 1:30 PM: voice pipeline (`/upload-url`, `/voice-update` incl. sample source, vocabulary script if supported, EventBridge rule for COMPLETED and FAILED, ExtractStatusFunction with idempotent transaction and NOTE# kinds). Test real Chrome and Safari clips; check "Naggar" and "JCB-03" map correctly.
- 2:30 to 6:30 PM: `POST /plans`, filtered stream mapping with SQS failure destination, ReplanFunction (deterministic planId, supersede, execution name), Standard state machine, token storage, decision endpoint (item 10). Test: approve, reject, 30 s timeout, approve at the last second, a second voice note while a plan is pending, a retried event (invoke ExtractStatusFunction twice with the same event).
- 6:30 to 10:00 PM: Amplify dashboard: map, benchmark card, Plan now / Re-plan now, plan card with estimated ETAs, approve/reject, demo-timeout toggle, voice upload, Simulate, Reset, adaptive polling, 429 back-off. If behind, single map with baseline toggle.
- **Gate 2:** on the live Amplify URL, Plan now → approve, then Simulate → new plan appears with no page refresh → approve. Cut order if late: split-screen, SNS notification, custom vocabulary, OR-Tools. Never cut the benchmark or the approval step.

### Day 3, Sat 19 Dec
- 10:00 AM to 2:00 PM: spillover buffer only.
- 2:00 to 5:30 PM: upload the 3 sample clips to `samples/`; honest labels; outsider test with a friend and no instructions; two-browser test (two sessions at once do not affect each other).
- 5:30 to 7:00 PM: architecture diagram; **feature freeze at 7 PM**.
- 7:00 to 9:00 PM: record a backup happy-path screen capture.

### Day 4, Sun 20 Dec
- 10:00 AM to 1:30 PM: record and edit the video (cut the 20 to 30 s Transcribe wait). Upload to YouTube early and test in an incognito window.
- 1:30 to 4:30 PM: README and writeup.
- 4:30 to 6:00 PM: final checks and submit. Midnight is the hard deadline; 6 PM leaves buffer.

## 12. Demo script (3 minutes, max)

- 0:00 to 0:20: open with the measured result, worded to match `results.json`:
  - If A beats both baselines on person-hours: "In 100 simulated storms, our plan cut person-hours cut off by X% versus nearest-first and Y% versus biggest-village-first, and lost Z storms."
  - If results are mixed: "In 100 simulated storms our plan beat nearest-first in X% and biggest-village-first in Y%. Here is where it loses and why."
  Then: "Late January 2026, closures peaked around 1,291 roads in Himachal with 385 machines. At 6 AM an engineer must pick which roads to clear first."
- 0:20 to 1:15: press Plan now, show the plan card with estimated ETAs; run the replay; villages flip red to green. Show the benchmark card per metric with wins, ties and losses. Caveats: "this graph, these rules, simulated closures on OSM roads".
- 1:15 to 2:00: press Simulate Crew Voice Note; cut the wait; show the Bedrock extraction, the new plan appearing by itself, click Approve. Mention Reject and the 30 s timeout branch.
- 2:00 to 2:45: architecture slide, then `template.yaml`, the Step Functions graph (callback, Choice, timeout branch), pytest benchmark output.
- 2:45 to 3:00: honest limits (simulated closures, estimated ETAs, Cognito next) and close.

## 13. Risks

| Risk | Mitigation |
|---|---|
| Day 1 too heavy (graph data plus simulator plus engines plus deploy) | Hand-build 25 to 30 nodes; split work; deploy may slip to Day 2 |
| Event chain breaks (4 AWS services) | Gate 2; test each hop alone first; keep backup recording |
| Hindi transcription misses road names | Aliases in Bedrock prompt; custom vocabulary if supported; test early; NOTE# path; optional fuzzy match on aliases |
| Retries create duplicates | Idempotent keys and execution names (section 9, item 3); explicit retry test on Day 2 |
| Many judges at once hit throttles | Higher `/state` limit, 429 back-off, adaptive polling |
| People block each other | Frozen JSON contracts (section 17); each owner tests against fixture files |
| Heuristic does not win | Report honestly; tune only on tuning seeds; story is the measurement, not the win |
| Judges hit AWS after deadline | Keep stack up through judging; budget alert; throttling |
| AWS use questioned | Lambda, API Gateway, DynamoDB, S3, Amplify clearly count; confirm Step Functions, Transcribe, Bedrock with organisers |

## 14. Verify before you claim

- 1,291 / 385 figure is from All India Radio, 24 Jan 2026 (already checked); re-open the link before submitting.
- Transcribe EventBridge payload shape (job name, status; creation time absent).
- Transcribe custom vocabulary for `hi-IN` batch jobs in `ap-south-1`: supported or not, character rules, whether a CloudFormation resource exists.
- Which graph villages really have a sub-health centre or school (`isCritical`); label approximate if unconfirmed.
- Bedrock model access and inference-profile ARNs in `ap-south-1`.
- Hindi sample phrasing and Devanagari aliases checked by a native speaker.
- OSM road segments and ODbL attribution displayed on the map.
- Student verification on AWS Builder Center completed.

## 15. Submission checklist

- [ ] Public repo, git history within event dates, no squashing
- [ ] `template.yaml`, `snowbound_core` layer, pytest suite, closure-rules file, commit-stamped benchmark JSON
- [ ] README: problem, both reachability sets and the cut-off definition, time model, heuristic and baseline scoring, benchmark per metric with wins/ties/losses and caveats, architecture diagram, data credits, honest limits, AI tools used
- [ ] YouTube video, 3 minutes or less, AWS visible, opens in incognito
- [ ] Live Amplify URL works with no login; Plan now, Reset and Simulate tested; a new plan appears without a page refresh; two browsers stay independent
- [ ] Budget alert active

## 16. Corrections applied (for your reference)

Earlier rounds: replan loop (stream filter) · callback via Lambda not DynamoDB integration · Standard workflow · per-session isolation and reset · two non-straw-man baselines · tune/test seed split · win and tie definitions · session ID through the async path · StopExecution and conditional escalate · Reject branch · atomic write plus consistent read · NOTE# for bad extractions · stream retry and SQS destination · prefix-scoped lifecycle and protected samples · demo-timeout header · consolidated outcome function · reset guard via eventId time · approve/supersede race guard · OSM agency not claimed · "measuring" not "proving" · `w_crit` replaces `w_hosp` · marginal recompute on rings · per-machine ETA schedule · `/state` polling · custom vocabulary · demo opens with the result · frozen JSON contracts.

This round (v4):
1. `POST /plans` creates the initial 6 AM plan and serves "Re-plan now" after reject or escalation.
2. `replanPendingSince` closes the polling gap between EVENT# and PLAN#; polling is adaptive.
3. Idempotency: `EVENT#<eventId>`, deterministic `planId`, execution name = planId, conditional puts.
4. ESCALATE and SUPERSEDE accept APPROVING; transient decision errors roll back to PENDING; APPLY checks it is still the current plan.
5. Edges and machines carry `name` and `aliases`, passed to Bedrock.
6. Separate hospital-connected set H and machine-reachable set R.
7. Explicit time model: simulated clock in replay, crew-report driven live; ETAs labelled estimates.
8. `pendingVoiceJobs` set with age expiry replaces the boolean; FAILED jobs and reset-drops clear it.
9. Strict UUID validation for `sessionId` on every route and async path; exact presigned key.
10. Throttling recognised as global per route; higher `/state` limit; 429 back-off.
11. Simulate goes through `/voice-update` with `source: "sample"`; 3 cycled clips; NO_CHANGE notes.
12. Lazy state creation, TTL refresh, expired-session note.
13. All engines share the simulator, assignment loop and coverage rule; they differ only in scoring.
14. Benchmark reported per metric; demo line conditional on real results; `snowbound_core` ships as a SAM layer; vocabulary wording no longer asserts CloudFormation has no resource.

## 17. Work split and shared JSON contracts

Three owners work in parallel from Day 1 evening. Commit the shapes below as `contracts/*.json` fixture files **tonight**, before anyone codes; after that a contract changes only if all three agree.

| Owner | Owns | Done when |
|---|---|---|
| **A, engines** | `kullu_valley_graph.json`, closure rules, `snowbound_core` (simulator, loop, scoring), pytest, benchmark JSON | Gate 1 green; `plan()` returns the plan contract |
| **B, AWS backend** | `template.yaml`, CoreLayer, API handlers, voice pipeline, vocabulary script, Streams mapping, Step Functions, DynamoDB | Gate 2 hop by hop, including the retry and last-second-approve tests |
| **C, dashboard and story** | Amplify dashboard (map, cards, adaptive polling, 429 back-off), sample clips and native-speaker check, architecture diagram, README, video, outsider test | Dashboard runs on fixture files on Day 1, live API on Day 2 |

**pytest list owned by A (minimum):**
- cut-off uses H; a village beside a hospital inside a closed pocket is NOT cut off
- frontier edges use R; a hospital behind a blocked road is not a travel start point
- ring reachability
- ring double-assignment: two frontier edges into the same region, two free machines, only one is assigned there (for A, B and C)
- `w_crit` is 1.5 only when the region holds an `isCritical` node
- no double-booking (machine or edge)
- simulator: all three engines see identical storms and timing for a seed
- benchmark runs end to end on two seeds and writes per-metric results

**Graph contract** (`kullu_valley_graph.json`):
```json
{
  "version": 2,
  "nodes": [
    {"id": "N_NAGGAR", "name": "Naggar", "lat": 32.115, "lon": 77.168, "population": 3200,
     "isHospital": false, "isCritical": true, "isDepot": false, "isSpine": false}
  ],
  "edges": [
    {"id": "E_NAGGAR_PATLIKUHAL", "u": "N_PATLIKUHAL", "v": "N_NAGGAR",
     "name": "Naggar link road", "aliases": ["Naggar road", "नग्गर लिंक रोड"],
     "lengthKm": 6.2, "clearTimeHours": 2.5, "isSpine": false, "osmWayIds": [123456]}
  ],
  "machines": [
    {"id": "JCB-03", "aliases": ["JCB 3", "जेसीबी तीन"], "type": "JCB",
     "startNode": "N_DEPOT_KULLU", "speedKmh": 20}
  ]
}
```

**Plan contract** (returned by `plan()`, stored as PLAN#):
```json
{
  "planId": "p-1734400000000-a1b2c3",
  "trigger": "EVENT",
  "triggerEventId": "1734400000000-a1b2c3",
  "engine": "A",
  "plannedAt": "2026-12-18T06:00:00+05:30",
  "status": "PENDING",
  "assignments": [
    {"machineId": "JCB-03", "edgeId": "E_NAGGAR_PATLIKUHAL",
     "etaStartMin": 25, "etaClearedMin": 175,
     "reconnects": ["N_NAGGAR"], "marginalPopulation": 3200, "score": 14.2}
  ],
  "idleMachines": [],
  "metrics": {"personHoursCutOff": 41250, "hoursToAccessRestored": 9.5}
}
```

**`GET /state` response:**
```json
{
  "sessionId": "uuid-v4",
  "blockedEdges": ["E_NAGGAR_PATLIKUHAL"],
  "machines": [{"id": "JCB-03", "status": "ASSIGNED", "atNode": "N_PATLIKUHAL", "edgeId": "E_NAGGAR_PATLIKUHAL"}],
  "cutOffVillages": ["N_NAGGAR"],
  "pendingVoiceJobs": ["1734400000000-a1b2c3"],
  "replanPending": false,
  "currentPlan": { "...": "plan contract above, plus approvalDeadline" },
  "notes": [{"ts": "2026-12-18T06:05:00+05:30", "kind": "UNCLEAR", "message": "could not understand crew note", "transcriptHi": "..."}],
  "events": [{"eventId": "...", "roadId": "E_...", "machineId": "JCB-03", "status": "CLEARED"}],
  "benchmark": {
    "commit": "abc1234", "testSeeds": 100,
    "personHoursCutOff": {"vsB": {"winRate": 0.0, "tieRate": 0.0, "lossRate": 0.0}, "vsC": {"winRate": 0.0, "tieRate": 0.0, "lossRate": 0.0}},
    "hoursToAccessRestored": {"vsB": {"winRate": 0.0, "tieRate": 0.0, "lossRate": 0.0}, "vsC": {"winRate": 0.0, "tieRate": 0.0, "lossRate": 0.0}}
  },
  "lastResetAt": "..."
}
```
(`replanPending` is computed by `/state` from `replanPendingSince` and its 2-minute expiry. Coordinates, populations and numbers are placeholders for shape only. Devanagari aliases need a native-speaker check.)
