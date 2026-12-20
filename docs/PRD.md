# Snowbound PRD

Draft, 18 Dec 2026. Written with Claude for team review.

Snowbound is a dispatch assistant that tells a snow-clearing engineer which blocked roads to clear first, so fewer villages stay cut off from a hospital. It is team Ascend’s entry to WeMakeDevs x AWS Winter Hacks 2026 (17 to 20 Dec 2026). Source of truth: [docs/PLAN.md](PLAN.md) (plan v4); where this PRD and the plan differ, the plan wins.

## Problem

After heavy snow, a road division has far more blocked roads than machines. In late January 2026, closures in Himachal Pradesh peaked at about 1,291 roads with 385 machines deployed (All India Radio, 24 Jan 2026). Other reports on other days gave smaller counts (535 roads and 264 machines; 889 roads).

The usual rule of thumb is to clear the nearest road first. That can leave upstream villages cut off from a hospital for longer, because the road that reconnects the most people is often not the nearest one. Field updates also arrive as phone calls in Hindi, so the plan goes stale as soon as a road opens or a machine breaks.

Not verified, so not stated: a Kullu-only closure count for that date, and which agency (PWD or BRO) clears which stretch.

## User and moment

**Primary user:** an Executive Engineer in a Kullu valley road division. It is 6 AM after a heavy snowfall. They have about 5 to 6 machines and 12 to 18 blocked link roads, and must decide where each machine goes first.

**Secondary user:** a field crew member (machine operator or supervisor) who reports “Naggar link road is open” or “JCB 3 broke down” as a Hindi voice note.

**Third audience:** hackathon judges. They see only the repo, a video under 3 minutes and the writeup, so the product must explain itself in about 20 seconds with no login.

## Goals

1. Propose a clearing plan that reduces person-hours cut off from a hospital, with an estimated start and clear time per machine.
2. Turn a Hindi crew voice note into a structured update and re-plan within about a minute, with no page refresh.
3. Keep a human in charge: no plan changes machine assignments until the engineer approves it. A plan nobody answers times out and is escalated, not applied.
4. Measure the planner honestly against two fair baselines (nearest-first, biggest-village-first) over 100 simulated storms, and show where it loses.
5. Run visibly on AWS, deployed in `ap-south-1`, so the video shows the AWS pipeline working.

## Non-goals

- Live closure data. Storms are simulated; there is no official API for Himachal road closures.
- State-wide coverage or full GIS ingestion. One hand-built Kullu valley graph only.
- An optimal solver. OR-Tools is cut unless Day 2 finishes early.
- Live GPS tracking of machines. ETAs are plan estimates.
- Login and roles (Cognito is a documented next step), WebSockets, Amazon Location Service, live weather polling, a split-screen comparison map.
- Any claim that an engineer or department uses or endorses this.

## Features

Priority follows `docs/DESIGN.md` section 6: if time runs short, cut from the bottom. The benchmark and the approval step are never cut.

| # | Feature | What the user does | States the UI must show | Must ship |
| --- | --- | --- | --- | --- |
| 1 | Map | Sees the valley: blocked roads, cut-off and connected villages, hospitals, depots, machines | Loading road graph; tiles failed (roads still draw on paper); village flips cut off to connected with one green pulse | Yes |
| 2 | Headline number | Reads people cut off from a hospital now, and what the plan reconnects | Number plus “estimated” plan line | Yes |
| 3 | Plan now / Re-plan now | Asks for a plan at 6 AM, or again after reject or timeout | Idle; Planning (disabled); Re-plan pending; Re-plan failed, press again | Yes |
| 4 | Plan card | Reads one row per machine: road, est. start, est. clear, villages and people reconnected; totals | PENDING, APPROVING, APPROVED, REJECTED, SUPERSEDED, ESCALATED, NOTHING TO DO | Yes |
| 5 | Approve / Reject | Decides on the plan before the deadline | Countdown bar (15 min, or 30 s demo); orange in last 20%; “Timed out, escalating”; 409 “plan changed, refresh”; 503 “try again” | Yes |
| 6 | Crew voice note | Records (20 s max), uploads, or presses Simulate (3 sample clips) | Recording; uploading; transcribing with elapsed timer; result with Hindi transcript and extracted road, machine, status | Yes |
| 7 | AWS pipeline strip | Watches S3 upload, Transcribe, Bedrock, Step Functions, Plan updated light up | Each step lit only from real `/state` signals, never on a timer | Yes |
| 8 | Notes feed | Reads what did not change the plan | UNCLEAR, NO CHANGE, FAILED, ESCALATED, session expired | Yes |
| 9 | Machines list | Sees each machine’s status | FREE, ASSIGNED (with road), BROKEN | Yes |
| 10 | Benchmark card | Expands to see wins, ties and losses per metric and baseline | Collapsed by default; losing rows marked “baseline better here” | Yes |
| 11 | Reset | Starts the session over from the seed storm | Clears plans, events and notes | Yes |
| 12 | Replay | Plays engines A, B and C on the session’s storm on a simulated clock | Engine toggle, play/pause, “t = 2.5 h, simulated” | Minimal |
| 13 | Phone layout | Uses the panel as a bottom sheet under 760 px | Headline and plan first | If time |
| 14 | Busy banner | Waits through throttling | “Busy, retrying” with 1 s, 2 s, 4 s back-off on HTTP 429 | Yes |

### Core user flows

1. **Morning plan.** Open the URL, no login. See cut-off villages in orange. Press Plan now. A PENDING plan appears with estimated ETAs. Press Approve. Machines become ASSIGNED.
2. **Crew update.** Press Simulate crew voice note (or record). The pipeline strip lights step by step. A new plan replaces the old one without a page refresh. Approve it.
3. **Unclear note.** The third sample clip is deliberately unclear. It appears as an UNCLEAR note and no re-plan happens.
4. **Timeout.** With the 30 s demo window on, leave the plan alone. It shows ESCALATED, and Re-plan now appears.
5. **Judge check.** Expand the benchmark card and read the measured result with its caveat.

### Design direction

A survey-office field map: map fills the screen, paper and slate tones, muted OpenFreeMap tiles. Safety orange only for blocked roads and things needing action. Serif headings, monospace for every number. No Inter, gradients or card grids. Cut-off villages use a hollow ring and a “CUT OFF” tag, so colour blindness does not hide the meaning. Full brief: `docs/DESIGN.md` (merged).

## Success metrics

**Product metrics (measured in simulation).** Two metrics per storm, per engine: person-hours cut off (population of cut-off villages integrated over time), and hours until no village is cut off. A village is cut off only if it has no open road path to any hospital.

Current result on the real OSM graph, 100 test storms (seeds 1000 to 1099), `k` = 0.2 tuned on seeds 0 to 49 only. Source: `snowbound_core/data/benchmark_results.json` (run after the second-front change); re-copy after any later run.

| Metric | Against | Engine A mean | Baseline mean | Win / tie / loss (of 100) |
| --- | --- | --- | --- | --- |
| Person-hours cut off | Nearest-first (B) | 115,441 | 128,353 | 86 / 3 / 11 |
| Person-hours cut off | Biggest-village-first (C) | 115,441 | 121,427 | 67 / 15 / 18 |
| Hours to access restored | Nearest-first (B) | 13.6 h | 14.0 h | 36 / 41 / 23 |
| Hours to access restored | Biggest-village-first (C) | 13.6 h | 13.8 h | 22 / 63 / 15 |
| Person-hours cut off | Random valid choice (R) | 115,441 | 177,774 | 100 / 0 / 0 |
| Hours to access restored | Random valid choice (R) | 13.6 h | 18.8 h | 88 / 2 / 10 |

Optimality gap (40 small storms, at most 6 blocked roads, exhaustive search in `snowbound_core/optimal.py`): A 0.19% above the best on average (best in 37 of 40), B 1.03%, C 1.21%, R 43.68%. Small storms only. On the test storms k = 0 scores 0.06% better than the tuned k = 0.2, so the downstream term is not shown to help.

The honest story: Engine A clearly reduces person-hours cut off, but is roughly level with both baselines on time until all access is restored. Say both.

**Hackathon metrics (Gate 2 and submit).**

- [ ] On the live Amplify URL: Plan now, Approve, Simulate, new plan appears with no refresh, Approve.
- [ ] Two browsers at once stay independent.
- [ ] An outsider uses it with no instructions.
- [ ] Video under 3 minutes shows AWS working, and opens signed out.
- [ ] pytest green; benchmark JSON stamped with the commit.

## Honesty rules

These go in the README and the video (PLAN.md section 1).

1. Roads are real OpenStreetMap segments; the maintaining agency is not verified.
2. Populations are approximate (Census 2011 based); junction population 0 is an assumption; `isCritical` is approximate.
3. Storm closures are simulated, never a record of a real blocked road.
4. The planner is a heuristic; results hold for this graph and these closure rules only.
5. Report baseline wins and ties separately.
6. Say “measured in simulation”, never “proven” or “guaranteed”.
7. No claim that any engineer or department uses or endorses this.
8. Live ETAs are plan estimates, not tracked progress.
9. List every AI tool in `AI_TOOLS.md`; credit OSM (ODbL) and Census 2011 (Open-Meteo is not used, so it is not credited).

## Fit to the judging criteria

| Criterion | How Snowbound answers it |
| --- | --- |
| Idea and impact | One person, one winter moment: the engineer at 6 AM. Grounded in the January 2026 closure peak. |
| Built on AWS (mandatory) | API Gateway, Lambda, DynamoDB Streams, S3, Transcribe hi-IN, EventBridge, Bedrock Nova Lite, Step Functions callback approval, SAM, Amplify, all in `ap-south-1`. The pipeline strip shows it on screen. |
| Design and usability | Survey-office map, one loud colour, no login, phone bottom sheet. |
| Execution | One working flow end to end beats many half features; Gate 2 is the bar. |
| Demo video | Opens with the measured result, then the plan, the voice note, the approval and honest limits. |

The criteria names are from the official rules page; how judges weight them is not published.

## Risks

| Risk | Mitigation |
| --- | --- |
| Bedrock and Transcribe are blocked on the AWS Free plan (Transcribe needs the Paid plan; Bedrock Nova Lite returned “Operation not allowed”) | Spoken (browser), typed and sample notes go through `/voice-text` and a rule matcher; recorded audio needs a paid plan; backup screen recording |
| Hindi transcription misses road names | Aliases in the Bedrock prompt; custom vocabulary if `hi-IN` supports it; UNCLEAR note path |
| Four-service event chain breaks | Test each hop alone; Gate 2; backup recording |
| Heuristic does not win | Report honestly; the measurement is the story |
| Many judges hit throttles | Higher `/state` limit, back-off, adaptive polling |

## Open items

- [ ] Upgrade the AWS plan, then test Transcribe `hi-IN` and Bedrock in `ap-south-1` (not done; recorded audio is untested end to end).
- [ ] Native-speaker check of Hindi sample clips and Devanagari aliases.
- [ ] Confirm census mapping (taken from census2011.co.in, not the official Primary Census Abstract) and the hospital read as “CHC Jari”.
- [ ] Decide whether `public_event` gets `transcriptHi` (needs owners A, B and C to agree; contracts are frozen).
- [ ] Keep student verification screenshots for all four members (DK reported it done on 18 Dec).
- [ ] Re-open the All India Radio source before submitting.
