# Deploying Snowbound to AWS

How the backend was deployed on 19 Dec 2026, from a Windows laptop, to region `ap-south-1` (Mumbai) as the CloudFormation stack `snowbound`. Everything is in `backend/template.yaml`. Account IDs are masked as `111122223333`.

## What gets created

One SAM stack: a DynamoDB table (with Streams and TTL), an S3 bucket for voice notes, an HTTP API with its Lambda functions (including `POST /crew-report`, `POST /voice-text` and `POST /hospital`), the Step Functions plan-approval workflow, an SNS topic for escalations, an EventBridge rule for Transcribe job results, an SQS dead-letter queue and a Lambda layer holding `snowbound_core`. Costs are pay-per-use. Cost has not been priced here; the account has a zero-spend budget alert.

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
  --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides \
    AllowedOrigin=https://main.d24abmps0njdwd.amplifyapp.com \
    EscalationEmail=you@example.com \
    VoiceJobsPerDay=200 VoiceJobsPerIpPerDay=50 WritesPerIpPerDay=300 \
    SessionsPerIpPerDay=500 EscalationEmailsPerDay=50 \
    Extractor=rules
```

**Pass every parameter you care about on every `sam deploy`.** `sam deploy` resets any parameter you leave out to its template default. Leaving out `EscalationEmail` removes the SNS email subscription, leaving out `AllowedOrigin` reopens CORS to `*`, and leaving out `VoiceJobsPerIpPerDay`, `VoiceJobsPerDay` or `WritesPerIpPerDay` puts the caps back to their defaults. The very first deploy can omit `--parameter-overrides` (all defaults); the first deploy on 19 Dec took about 3 minutes. To see what the live stack currently uses before a redeploy: `aws cloudformation describe-stacks --stack-name snowbound --region ap-south-1 --query "Stacks[0].Parameters"` (a `NoEcho` value such as `IpHashSalt` shows as `****`, so keep your own copy).

| Parameter | Default | Meaning |
|---|---|---|
| `AllowedOrigin` | `*` | CORS origin, no trailing slash. Set it to the Amplify URL once the frontend exists. |
| `EscalationEmail` | empty | Email subscribed to the escalation SNS topic. AWS sends a confirmation mail first; alerts arrive only after its link is clicked. Empty means no subscription. |
| `Extractor` | `rules` | Crew notes are matched in code against the graph's aliases. `bedrock` uses Nova Lite instead. |
| `BedrockModelId` | `apac.amazon.nova-lite-v1:0` | Only used when `Extractor=bedrock`. The IAM policy allows this profile and nothing else. |
| `VoiceJobsPerDay` | `200` | Stack-wide cap on Transcribe jobs per UTC day. |
| `VoiceJobsPerIpPerDay` | `50` | Per-caller-IP cap per UTC day (the IP is stored only as a salted daily hash). A judging room often shares one IP, so keep it above the number of people testing. |
| `WritesPerIpPerDay` | `300` | Per-caller-IP cap per UTC day on `POST /plans`, `/hospital` and `/crew-report` together. Each starts a re-plan and a Step Functions execution, so this bounds what one script can cost. Exists from the security-hardening change on; leave it out before that. |
| `SessionsPerIpPerDay` | `500` | Per-caller cap per UTC day on new sessions (any UUID starts one and writes a DynamoDB item). A browser keeps its session id, so people never meet it. Exists from the review-fixes change on; leave it out before that. |
| `EscalationEmailsPerDay` | `50` | Stack-wide cap per UTC day on escalation emails. Past it the dashboard still shows the escalation; only the mail is skipped. Exists from the review-fixes change on. |
| `IpHashSalt` | empty | Optional secret salt (`NoEcho`) for that hash. Empty uses the random ID inside the stack's ARN. Not echoed back by AWS, so keep your own copy and pass it each time. |
| `VocabularyName` | empty | Optional Transcribe custom vocabulary. |

The two caps and the salt exist only after PR 14 (per-IP limit) is merged; before that, leave `VoiceJobsPerIpPerDay` and `IpHashSalt` out or the deploy fails on an unknown parameter.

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

That first smoke test went only as far as a PENDING plan. Approve, reject and the approval timeout have since been tested. `POST /crew-report` has been tested on the live stack (it records a crew report from the dashboard on the same event path as a voice note and triggers a re-plan), and the SNS email subscription is confirmed. Still not tested: `POST /voice-update` (see the Free plan blocker below), an escalation email actually arriving, and the Bedrock extractor.

**Free plan blocker for voice.** While the account is on the AWS Free plan, Transcribe refuses the call with `SubscriptionRequiredException: The AWS Access Key Id needs a subscription for the service`. Check the plan with `aws freetier get-account-plan-state` (on 19 Dec it returned `accountPlanType: FREE`). Once the voice code in PR 14 is deployed, `POST /voice-update` answers `503` with "Voice notes are unavailable on this account right now" instead of a 500; before that, the API re-raises the error and the sample buttons and uploads show "internal error" (500). Fixing it means upgrading to a paid plan, which is the account owner's decision (it ends the zero-cost guarantee; check the AWS Billing console for what changes). Until then, notes spoken into the browser, typed, or sent with the sample buttons go through `POST /voice-text`, which needs no Transcribe, as does the crew-report button. (`/voice-text` and `/hospital` exist from the 20 Dec change on; redeploy the stack and the Amplify site to get them.)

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

## Security headers

The page sets its Content-Security-Policy in a `<meta>` tag, which cannot set `frame-ancestors`, and
Amplify adds no security headers by default. Apply [customHttp.yml](../customHttp.yml) to the app once
(it adds HSTS, `frame-ancestors 'none'`, `X-Frame-Options`, `nosniff`, `Referrer-Policy` and a
`Permissions-Policy` that keeps the microphone for this page). A manual zip deploy does not read the file
from the zip; the setting is kept on the app, so later deployments keep it:

```bash
aws amplify update-app --app-id <appId> --region ap-south-1 --custom-headers file://customHttp.yml
curl -sI https://main.<appId>.amplifyapp.com/ | grep -iE "strict-transport|frame|nosniff|permissions"
```

## Lock CORS to the dashboard

`AllowedOrigin` defaults to `*`. After the Amplify URL exists, redeploy with it (no trailing slash) using the full command in Steps, which already passes `AllowedOrigin` together with `EscalationEmail` and the caps. Do not run a deploy with `AllowedOrigin` alone: every parameter you leave out resets to its default (see above). For the first CORS lock-down only the HTTP API and bucket CORS rules changed.

Checks on 19 Dec: a CORS preflight from the Amplify origin returned 204 with `access-control-allow-origin` set to that origin; the same request from `https://example.com` returned 204 with no allow-origin header, so a browser blocks it. The page loaded the Kullu valley map (21 cut-off villages, 16 blocked roads) and called `GET /state` successfully with no console errors. "Plan now" was not clicked on the live page.

## Sample voice clips

The three sample clips are synthetic Hindi voices made with Amazon Polly (`scripts/make_polly_samples.sh`, voice Kajal, MP3) and uploaded to `s3://<BucketName>/samples/`; the dashboard labels them as synthetic. They are not crew recordings. The API looks for `samples/*.mp3`. Team recordings, once they exist, replace them under the same names (`scripts/upload_samples.sh`).

## Still to do

1. Upgrade the AWS plan so Transcribe works, then test `POST /voice-update` and check one real Transcribe EventBridge payload (plan section 9, item 6). Optionally run `scripts/create_vocabulary.sh`.
2. Test the escalation email on the live stack (confirm the SNS subscription mail first).
3. After the next deploy, test `POST /voice-text` (Speak in Chrome, a typed note, each sample button) and `POST /hospital` (close and reopen Jari) on the live stack.
4. To use the Bedrock extractor, add `Extractor=bedrock` to the parameter list and first confirm the Nova Lite destination Regions: `aws bedrock get-inference-profile --region ap-south-1 --inference-profile-identifier apac.amazon.nova-lite-v1:0 --query "models[].modelArn"`.

## Redeploying and tearing down

Redeploy: pull `main`, run the build and deploy commands above again, **with every parameter in `--parameter-overrides`** (at least `AllowedOrigin` and `EscalationEmail`). The Amplify site is a manual zip upload, so merging to `main` does not update it; redo the Amplify deployment steps for frontend changes. SAM updates the stack in place.

Tear down (empty the bucket first, then delete the stack and the Amplify app): `aws s3 rm s3://<BucketName> --recursive`, `aws cloudformation delete-stack --stack-name snowbound --region ap-south-1`, `aws amplify delete-app --app-id <appId> --region ap-south-1`.

## Security notes (checked 20 Dec 2026)

Pen-tested against the real API code on mocked AWS (moto), 78 probes, all passing; the probes and their
results are summarised in the security-hardening pull request. What holds, and what the stack relies on:

- **No accounts.** Each browser gets a random session id (UUID v4, checked on every request); all state is
  stored under it, so one visitor cannot read, approve, close hospitals in or reset another visitor's session
  without that id. Closing a hospital changes only the caller's own session, never the shared demo.
- **Cost limits.** Per-route throttles in the template, plus daily per-caller caps (salted IP hash): voice notes
  (`VoiceJobsPerIpPerDay`), Transcribe stack-wide (`VoiceJobsPerDay`), re-plan starts (`WritesPerIpPerDay`),
  new sessions (`SessionsPerIpPerDay`) and escalation emails stack-wide (`EscalationEmailsPerDay`). A request
  the API refuses (400/409) gives its write slot back. An IPv6 caller counts as its /64. API Gateway throttles
  are shared by all callers, and AWS WAF cannot be attached to an HTTP API, so a determined flood from many
  addresses can still use up a route's rate for everyone; that needs CloudFront + WAF in front of the API.
- **Browser.** The page sets no HTML from data (`textContent` only) and carries a Content-Security-Policy
  `<meta>`: scripts from the site and unpkg (with SRI) only, the one inline script by hash, no `eval`, API
  calls only to `*.amazonaws.com`. A `<meta>` cannot set `frame-ancestors`; the response headers in
  [customHttp.yml](../customHttp.yml) do (see "Security headers" above).
- **Storage and IAM.** The bucket blocks public access and refuses non-HTTPS requests. `StartTranscriptionJob`
  may only write into the stack's bucket. `states:SendTaskSuccess` stays on `*` because IAM lists no resource
  type for it.
- **Not covered:** a load test on the live stack, AWS account settings (IAM users, MFA, billing alarms beyond
  the zero-spend budget), and anything under `?fixture=1`, which runs only in the browser on canned data.
