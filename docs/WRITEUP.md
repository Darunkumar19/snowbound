# Snowbound: submission writeup (draft)

Draft for the Winter Hacks form. Honesty rules: [PLAN.md](PLAN.md) section 1.

## The person and the moment

An Executive Engineer in a Kullu valley division at 6 AM after heavy snow, with a handful of
machines and a dozen or more blocked link roads. Which road to clear first decides how long
villages stay cut off from a hospital. In late January 2026, closures peaked at about 1,291
roads in Himachal with 385 machines deployed (All India Radio, 24 Jan 2026). We have no
verified Kullu-only count, so we do not state one.

## What we built

Snowbound is a dispatch assistant. It proposes which blocked roads each machine should clear
first, so fewer villages stay cut off from a hospital. A crew member can send a Hindi voice
note ("the Naggar link road is open", "JCB 3 broke down"). The note becomes a structured
update, the plan is recomputed, and the engineer approves or rejects the new plan.

- **Graph:** 36 places and 38 real OpenStreetMap road segments in the Kullu valley, three
  hospitals, five machines.
- **Planner:** a heuristic ("Engine A") that scores a road by the people it reconnects to a
  hospital. Two baselines use the same simulator and assignment loop: nearest-first and
  largest-village-first.
- **Benchmark:** 100 simulated storms (seeds 1000 to 1099), `k` tuned on seeds 0 to 49 only.
  Person-hours cut off: Engine A beat nearest-first in 86 storms, tied 4, lost 10. Against
  largest-village-first: won 69, tied 16, lost 15. On hours until no village is cut off it is
  close to both baselines (won 33, tied 43, lost 24 against nearest-first). Measured in
  simulation, on this graph and these closure rules only. (Checked against
  `snowbound_core/data/benchmark_results.json`, commit 8d260d9, on 19 Dec.)
- **Human in the loop:** nothing is applied until the engineer approves; an unanswered plan
  times out and is escalated, not applied.

## Where AWS fits

See the diagram and table in [ARCHITECTURE.md](ARCHITECTURE.md): API Gateway, Lambda, S3,
Transcribe (`hi-IN`), EventBridge, DynamoDB with Streams, Step Functions
(Standard, callback approval), SNS for escalation emails, SAM, and Amplify Hosting, all in
`ap-south-1`. Deployed; the planning, approval, timeout and re-plan paths were run on the live
stack on 19 Dec. **Amazon Transcribe is not available on the AWS Free plan**, so recorded audio
has not gone through Transcribe end to end. Instead, a crew note can be spoken into the
spoken and turned into text on the device by Whisper (a Hindi fine-tune by ARTPARK-IISc, run in the browser with transformers.js; the audio never leaves the device), typed, or
sent as a sample; that text goes to `/voice-text`, the same rule matcher reads it, and the
DynamoDB stream re-plans as it would after a transcribed note. **There is no SMS.** Escalation is an email through SNS, sent only when
`EscalationEmail` is set at deploy time.

The transcript is classified into `{road_id, machine_id, status}` by matching the graph's
own road and machine names (Hindi and Roman) and a few status words such as खुल गई, बंद and
खराब. The answer is checked against the graph's real road and machine IDs, and anything
unclear (no road, two roads, a negation) becomes a visible note instead of a change. Snowbound
runs no AI model; on the Speak path, speech-to-text is done on the user's device by Whisper (OpenAI), fine-tuned for Hindi by ARTPARK-IISc (Apache-2.0) and converted to ONNX by astronova001, run through transformers.js (Hugging Face, Apache-2.0); the first use downloads about 120 MB from Hugging Face. The stack can switch this step to Amazon Bedrock
(`Extractor=bedrock`); we did not use that in the demo.

## Honest limits

- Roads are OpenStreetMap segments. Which agency maintains each road is not verified.
- Village populations are approximate (Census 2011 based, mapped by name; not yet checked
  against the official Primary Census Abstract). Junction population 0 is an assumption.
- Hospital "CHC Jari" is our reading of a scanned list and is unconfirmed. `isCritical` flags
  are approximate.
- Storm closures are simulated, not a record of any real blocked road.
- Clearing times and machine speeds are modelling assumptions.
- ETAs in the live demo are estimates from the plan, not tracked progress.
- The planner is a heuristic, not an optimal solver. We report where it loses.
- It has no Kullu-specific code and was run on synthetic graphs of up to about 2,800 roads and
  61 hospitals (simulation only, `benchmark/scale_test.md`). A new valley needs its own graph,
  census figures, hospital list and place names. The replay is too large for the Lambda response
  limit above about 1,500 roads.
- A hospital can be marked closed from the map; villages that reach only closed hospitals count as
  cut off. Machines are never tracked live: positions are plan positions.
- Whisper-tiny's accuracy on Hindi place names has not been checked by a native
  speaker; typing the note is the fallback.
- The three sample voice notes are synthetic: Amazon Polly's Hindi voice reading scripted
  lines. They are not field recordings. The Hindi wording has not been checked by a native speaker.
- Alerts are email only (SNS, if `EscalationEmail` is set at deploy). There is no SMS.
- No engineer or department uses or endorses this.

## Roadmap (not built)

Weather-based pre-positioning of machines, an SOS path from crew, a confidence score on voice
readings, a Bedrock fallback when the rule matcher cannot read a note (the stack has an optional
`Extractor=bedrock` switch, untested on this account), and authentication (Cognito).

## AI tools used

Listed in [AI_TOOLS.md](../AI_TOOLS.md).

## Credits

Road data: OpenStreetMap contributors (ODbL), obtained through Overture Maps on AWS Open
Data. Map tiles: OpenFreeMap and OpenMapTiles. Populations: Census 2011. Leaflet and MapLibre GL are used under their open-source licences.
