# Deploying Snowbound to AWS

How the backend was deployed on 19 Dec 2026, from a Windows laptop, to region `ap-south-1` (Mumbai) as the CloudFormation stack `snowbound`. Everything is in `backend/template.yaml`. Account IDs are masked as `111122223333`.

## What gets created

One SAM stack: a DynamoDB table (with Streams and TTL), an S3 bucket for voice notes, an HTTP API with its Lambda functions, the Step Functions plan-approval workflow, an EventBridge rule for Transcribe job results, an SQS dead-letter queue and a Lambda layer holding `snowbound_core`. Costs are pay-per-use. Cost has not been priced here; the account has a zero-spend budget alert.

## Prerequisites

- An AWS account and an IAM user with CLI access keys (not the root account). Run `aws configure` with region `ap-south-1` and type the keys in yourself. Never commit keys, `samconfig.toml` or `frontend/config.js` (all are in `.gitignore`).
- AWS CLI v2 and SAM CLI (`winget install Amazon.SAM-CLI` on Windows).
- **Python 3.12.** `sam build` needs the same runtime as the Lambdas (`python3.12`). A machine with only Python 3.13 fails at build. Windows: `winget install Python.Python.3.12 --scope user`. Python 3.13 can stay installed.

## Steps

```bash
git clone https://github.com/Darunkumar19/snowbound.git
cd snowbound                    # or: git pull origin main
python scripts/build_layer.py   # copies snowbound_core into backend/.layer/python/
cd backend
sam validate --lint
sam build
sam deploy --stack-name snowbound --region ap-south-1 \
  --capabilities CAPABILITY_IAM --resolve-s3 \
  --no-confirm-changeset --no-fail-on-empty-changeset
```

The first deploy took about 3 minutes and succeeded without changes. All parameters keep their defaults:

| Parameter | Default | Meaning |
|---|---|---|
| `Extractor` | `rules` | Crew notes are matched in code against the graph's aliases. `bedrock` uses Nova Lite instead. |
| `BedrockModelId` | `apac.amazon.nova-lite-v1:0` | Only used when `Extractor=bedrock`. The IAM policy allows this profile and nothing else. |
| `VoiceJobsPerDay` | `200` | Stack-wide cap on Transcribe jobs per UTC day. |
| `AllowedOrigin` | `*` | CORS origin. Set it to the Amplify URL after the frontend is deployed. |
| `VocabularyName` | empty | Optional Transcribe custom vocabulary. |

## Outputs

```bash
aws cloudformation describe-stacks --stack-name snowbound --region ap-south-1 \
  --query "Stacks[0].Outputs"
```

| Output | Value on 19 Dec 2026 |
|---|---|
| `ApiUrl` | `https://v8r254cnwf.execute-api.ap-south-1.amazonaws.com` |
| `BucketName` | `snowbound-audiobucket-ovw81py395hc` |
| `StateMachineArn` | `arn:aws:states:ap-south-1:111122223333:stateMachine:PlanApprovalStateMachine-exIq0UfKZaEt` |

## Smoke test

Any lowercase UUID v4 works as the session ID.

```bash
SID=$(python -c "import uuid;print(uuid.uuid4())")
API=https://v8r254cnwf.execute-api.ap-south-1.amazonaws.com
curl -H "x-session-id: $SID" $API/state                    # 200, 21 cut-off villages, no plan
curl -X POST -H "x-session-id: $SID" $API/plans            # 201, plan PENDING with machine assignments
curl -H "x-session-id: $SID" $API/state                    # currentPlan.status = PENDING
```

Result on 19 Dec: `GET /state` 200, `POST /plans` 201 (assignments for JCB-03, JCB-01 and others), the Step Functions execution for the plan was RUNNING, waiting for approve or reject. A later independent `GET /state` from another machine also returned 200, and a CORS preflight returned 204.

**Not tested:** `POST /voice-update` (Transcribe was not yet activated on the account), the approve and reject endpoints, the 30-second demo timeout, and the Bedrock extractor. The plan flow is therefore verified only as far as a PENDING plan.

## After the first deploy

1. Copy `frontend/config.example.js` to `frontend/config.js`, set the API URL, and publish `frontend/` on Amplify Hosting (`scripts/sync_frontend.sh`).
2. Redeploy with `--parameter-overrides AllowedOrigin=https://<your-amplify-domain>` so only the dashboard can call the API from a browser.
3. Record the three Hindi clips in `samples/` and run `scripts/upload_samples.sh`, then optionally `scripts/create_vocabulary.sh`.
4. Check one real Transcribe EventBridge payload (plan section 9, item 6) and confirm the Nova Lite destination Regions with `aws bedrock get-inference-profile --region ap-south-1 --inference-profile-identifier apac.amazon.nova-lite-v1:0 --query "models[].modelArn"` if you switch to `Extractor=bedrock`.

## Redeploying and tearing down

Redeploy: pull `main`, run the build and deploy commands above again. SAM updates the stack in place.

Tear down (deletes the table and the bucket's stack-owned resources; empty the bucket first): `aws s3 rm s3://<BucketName> --recursive`, then `aws cloudformation delete-stack --stack-name snowbound --region ap-south-1`.
