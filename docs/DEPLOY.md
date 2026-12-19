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

## Frontend on Amplify Hosting (manual deploy, no Git connection)

Done on 19 Dec 2026. Amplify app `d24abmps0njdwd` in `ap-south-1`, branch `main`, live at `https://main.d24abmps0njdwd.amplifyapp.com`.

```bash
bash scripts/sync_frontend.sh snowbound      # writes frontend/graph.json and frontend/config.js (gitignored)
cd frontend && tar.exe -a -c -f ../frontend.zip *   # index.html must sit at the zip root
aws amplify create-app --name snowbound --region ap-south-1                    # returns the app id
aws amplify create-branch --app-id <appId> --branch-name main --region ap-south-1
aws amplify create-deployment --app-id <appId> --branch-name main --region ap-south-1   # returns jobId and zipUploadUrl
curl -T ../frontend.zip "<zipUploadUrl>"                                        # no extra headers; expect HTTP 200
aws amplify start-deployment --app-id <appId> --branch-name main --job-id <jobId> --region ap-south-1
aws amplify get-job --app-id <appId> --branch-name main --job-id <jobId> --region ap-south-1   # wait for SUCCEED
```

`frontend/config.js` is in `.gitignore` and stays out of the repo. It is generated from the stack outputs and shipped only inside the zip. To publish a frontend change, rebuild the zip and repeat the last four commands (`create-deployment` onwards).

## Lock CORS to the dashboard

`AllowedOrigin` defaults to `*`. After the Amplify URL exists, redeploy with it (no trailing slash):

```bash
cd backend
sam deploy --stack-name snowbound --region ap-south-1 \
  --capabilities CAPABILITY_IAM --resolve-s3 \
  --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides AllowedOrigin=https://main.d24abmps0njdwd.amplifyapp.com
```

Only the HTTP API and the bucket CORS rules changed. **Pass this override on every later `sam deploy`**, otherwise the parameter may fall back to `*`.

Checks on 19 Dec: a CORS preflight from the Amplify origin returned 204 with `access-control-allow-origin` set to that origin; the same request from `https://example.com` returned 204 with no allow-origin header, so a browser blocks it. The page loaded the Kullu valley map (21 cut-off villages, 16 blocked roads) and called `GET /state` successfully with no console errors. "Plan now" was not clicked on the live page.

## Still to do

1. Record the three Hindi clips in `samples/` and run `scripts/upload_samples.sh`; optionally `scripts/create_vocabulary.sh`.
2. Once Transcribe is activated on the account, test `POST /voice-update`, and check one real Transcribe EventBridge payload (plan section 9, item 6).
3. To use the Bedrock extractor, deploy with `Extractor=bedrock` and first confirm the Nova Lite destination Regions: `aws bedrock get-inference-profile --region ap-south-1 --inference-profile-identifier apac.amazon.nova-lite-v1:0 --query "models[].modelArn"`.
4. Test approve, reject and the 30-second demo timeout on the live stack.

## Redeploying and tearing down

Redeploy: pull `main`, run the build and deploy commands above again, **with the `AllowedOrigin` override**. SAM updates the stack in place.

Tear down (empty the bucket first, then delete the stack and the Amplify app): `aws s3 rm s3://<BucketName> --recursive`, `aws cloudformation delete-stack --stack-name snowbound --region ap-south-1`, `aws amplify delete-app --app-id <appId> --region ap-south-1`.
