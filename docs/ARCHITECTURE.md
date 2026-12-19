# Architecture

Source of truth: [PLAN.md](PLAN.md) section 8 and `backend/template.yaml`. This page is the
diagram for the README and the video. Region `ap-south-1`.

```mermaid
flowchart LR
  subgraph Browser["Browser (Leaflet map, Amplify Hosting)"]
    UI[Dashboard]
  end
  UI -->|HTTPS + X-Session-Id| APIGW[API Gateway HTTP API]
  APIGW --> API[Lambda: API handlers<br/>state, plans, decision, reset, replay]
  API <--> DDB[(DynamoDB<br/>SnowboundStateTable)]
  UI -->|presigned POST or sample| S3[(S3: uploads, samples, transcripts)]
  APIGW --> VU[Lambda: voice-update] -->|StartTranscriptionJob hi-IN| TR[Amazon Transcribe]
  S3 --> TR
  TR -->|job COMPLETED / FAILED| EB[EventBridge]
  EB --> EX[Lambda: ExtractStatus]
  EX -.->|optional, EXTRACTOR=bedrock| BR[Amazon Bedrock<br/>Nova Lite]
  EX -->|one transaction: state + EVENT#| DDB
  DDB -->|Streams: INSERT EVENT# only| RP[Lambda: Replan<br/>Engine A]
  API -->|POST /plans| RP
  RP -->|PLAN# + StartExecution| SF{{Step Functions Standard<br/>wait for approval}}
  SF -->|APPROVE / REJECT / timeout| PO[Lambda: PlanOutcome]
  PO --> DDB
  Core[[snowbound_core layer<br/>graph, simulator, 3 engines]] -.same code.- API
  Core -.-> EX
  Core -.-> RP
  Core -.-> Pytest[pytest + 100-storm benchmark]
```

## Where AWS fits

| Service | What it does here |
|---|---|
| API Gateway (HTTP API) | Routes from the dashboard, with per-route throttling |
| Lambda | All logic; every function carries the same `snowbound_core` layer that pytest and the benchmark run |
| S3 | Voice clips, transcripts, the three sample clips |
| Amazon Transcribe | Hindi (`hi-IN`) speech to text, batch job per clip |
| EventBridge | Delivers the Transcribe COMPLETED or FAILED event |
| Lambda: ExtractStatus | Turns the transcript into `{road_id, machine_id, status}` by matching the graph's road and machine aliases and a few Hindi status words in code. The answer is validated against the graph, so it cannot invent a road |
| Amazon Bedrock (optional, off by default) | With `Extractor=bedrock`, Nova Lite does the same classification instead; same validation. Not used in the demo: model access is not enabled on our account |
| DynamoDB (+ Streams) | Per-session state, plans, events; a new event triggers a re-plan |
| Step Functions (Standard) | Human approval: callback task, approve, reject, timeout |
| SAM / CloudFormation | The whole stack is `backend/template.yaml` |
| Amplify Hosting | Serves the dashboard |

The optimizer (Engine A) is a heuristic that runs in Lambda; it is not an AWS service and
not an optimal solver.

## Status (18 Dec 2026)

Not deployed yet. The diagram shows the design in the template. Mark each box as verified
only after `sam deploy` and a real run; the video must show the AWS console, not this page.
