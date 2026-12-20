"""Failure paths of the AWS glue, run against moto (mocked DynamoDB + Step Functions).

Skipped when moto is not installed:  python -m pip install boto3 "moto[dynamodb,stepfunctions]"
"""

import importlib.util
import json
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("moto")
boto3 = pytest.importorskip("boto3")
from botocore.exceptions import ClientError  # noqa: E402
from moto import mock_aws  # noqa: E402

from snowbound_core import aws, ids  # noqa: E402

SID = "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b"
ROOT = Path(__file__).resolve().parents[1]


def _clear_clients():
    for fn in (aws.table, aws.ddb_client, aws.s3, aws.sfn, aws.transcribe, aws.bedrock, aws.sns):
        fn.cache_clear()


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TABLE_NAME", "snowbound-test")
    monkeypatch.setenv("BUCKET_NAME", "snowbound-test-bucket")
    with mock_aws():
        _clear_clients()
        boto3.client("dynamodb").create_table(
            TableName="snowbound-test",
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"},
                                  {"AttributeName": "SK", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        )
        sm = boto3.client("stepfunctions").create_state_machine(
            name="approval",
            definition=json.dumps({"StartAt": "Wait", "States": {"Wait": {"Type": "Wait", "Seconds": 3600, "End": True}}}),
            roleArn="arn:aws:iam::123456789012:role/sfn",
        )
        monkeypatch.setenv("STATE_MACHINE_ARN", sm["stateMachineArn"])
        aws.create_state(SID)
        yield
        _clear_clients()


def _throttle(op):
    return ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, op)


def _executions():
    return boto3.client("stepfunctions").list_executions(stateMachineArn=aws.env("STATE_MACHINE_ARN"))["executions"]


# ------------------------------------------------------------------ reviewer bug 1


def test_retry_starts_workflow_for_plan_stuck_in_pending(env):
    plan_id = ids.plan_id_for_event("1734400000000-a1b2c3")
    real = aws.sfn()
    with mock.patch.object(real, "start_execution", side_effect=_throttle("StartExecution")):
        with pytest.raises(ClientError):
            aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-a1b2c3")
    stuck = aws.get_plan(SID, plan_id)
    assert stuck["status"] == "PENDING" and "executionArn" not in stuck and _executions() == []

    # The stream retry calls plan_and_start again with the same planId.
    assert aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-a1b2c3") is None
    fixed = aws.get_plan(SID, plan_id)
    assert fixed["executionArn"].endswith(":" + plan_id)
    assert [e["name"] for e in _executions()] == [plan_id]
    assert aws.get_state(SID)["currentPlanId"] == plan_id


def test_retry_is_a_no_op_once_workflow_started(env):
    plan_id = ids.plan_id_for_event("1734400000000-b2c3d4")
    assert aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-b2c3d4") is not None
    aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-b2c3d4")
    assert len(_executions()) == 1


def test_execution_started_but_arn_not_saved(env):
    plan_id = ids.plan_id_for_event("1734400000000-c3d4e5")
    real_update = aws.table().update_item
    calls = {"n": 0}

    def flaky_update(**kw):
        if ":e" in kw.get("ExpressionAttributeValues", {}):
            calls["n"] += 1
            if calls["n"] == 1:
                raise _throttle("UpdateItem")
        return real_update(**kw)

    with mock.patch.object(aws.table(), "update_item", side_effect=flaky_update):
        with pytest.raises(ClientError):
            aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-c3d4e5")
        aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-c3d4e5")
    assert aws.get_plan(SID, plan_id)["executionArn"].endswith(":" + plan_id)
    assert len(_executions()) == 1


def test_superseded_plan_is_not_resumed(env):
    old = ids.plan_id_for_event("1734400000000-d4e5f6")
    with mock.patch.object(aws.sfn(), "start_execution", side_effect=_throttle("StartExecution")):
        with pytest.raises(ClientError):
            aws.plan_and_start(SID, old, "EVENT", "1734400000000-d4e5f6")
    new = ids.plan_id_for_event("1734400001000-e5f6a7")
    aws.plan_and_start(SID, new, "EVENT", "1734400001000-e5f6a7")
    aws.plan_and_start(SID, old, "EVENT", "1734400000000-d4e5f6")  # late retry of the old event
    assert aws.get_plan(SID, old)["status"] == "SUPERSEDED"
    assert aws.get_state(SID)["currentPlanId"] == new
    assert [e["name"] for e in _executions()] == [new]


# ------------------------------------------------------------------ reviewer bug 2


def _load_extract():
    spec = importlib.util.spec_from_file_location("extract_app", ROOT / "backend" / "functions" / "extract" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bedrock_failure_writes_note_and_clears_pending_job(env):
    event_id = ids.new_event_id()
    aws.add_pending_job(SID, event_id)
    extract = _load_extract()
    event = {"detail": {"TranscriptionJobName": ids.job_name(SID, event_id), "TranscriptionJobStatus": "COMPLETED"}}
    with mock.patch.object(aws, "read_transcript", return_value="नग्गर रोड खुल गई"), \
         mock.patch.object(aws, "extract_update", side_effect=_throttle("Converse")):
        assert extract.handler(event, None) == {"note": "FAILED"}
    notes = aws.latest_items(SID, "NOTE#")
    assert notes[0]["kind"] == "FAILED" and notes[0]["SK"] == f"NOTE#{event_id}"
    assert event_id not in (aws.get_state(SID).get("pendingVoiceJobs") or {})
    # An EventBridge retry of the same job is now skipped as a duplicate.
    assert extract.handler(event, None) == {"skipped": "duplicate"}



def test_extract_update_uses_rules_unless_bedrock_is_switched_on(monkeypatch):
    monkeypatch.delenv("EXTRACTOR", raising=False)
    with mock.patch.object(aws, "bedrock", side_effect=AssertionError("Bedrock must not be called")):
        assert aws.extract_update("नग्गर रोड खुल गई") == {
            "status": "CLEARED", "road_id": "E_BRIDGE_NAGGAR", "machine_id": None}



def test_rule_extraction_end_to_end_writes_event_and_unblocks_road(env):
    """Transcribe COMPLETED -> rule matcher -> EVENT# + STATE in one transaction."""
    state = aws.get_or_create_state(SID)
    assert "E_BRIDGE_NAGGAR" in state["blockedEdges"]  # the demo storm (samples/README.md)
    event_id = ids.new_event_id()
    aws.add_pending_job(SID, event_id)
    extract = _load_extract()
    event = {"detail": {"TranscriptionJobName": ids.job_name(SID, event_id), "TranscriptionJobStatus": "COMPLETED"}}
    with mock.patch.object(aws, "read_transcript", return_value="नग्गर लिंक रोड खुल गई है"):
        assert extract.handler(event, None) == {"event": "OK"}
    state = aws.get_state(SID)
    assert "E_BRIDGE_NAGGAR" not in state["blockedEdges"]
    assert event_id not in (state.get("pendingVoiceJobs") or {})
    assert aws.latest_items(SID, "EVENT#")[0]["update"]["status"] == "CLEARED"


def test_unclear_transcript_becomes_note_not_event(env):
    aws.get_or_create_state(SID)
    event_id = ids.new_event_id()
    extract = _load_extract()
    event = {"detail": {"TranscriptionJobName": ids.job_name(SID, event_id), "TranscriptionJobStatus": "COMPLETED"}}
    with mock.patch.object(aws, "read_transcript", return_value="हां भाई, ऊपर वाली रोड पे काम चल रहा है"):
        assert extract.handler(event, None) == {"note": "UNCLEAR"}
    assert aws.latest_items(SID, "EVENT#") == []


def test_voice_quota_stops_at_the_daily_limit(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_DAY", "2")
    assert [aws.take_voice_quota() for _ in range(3)] == [True, True, False]


def test_failed_transcribe_start_gives_the_quota_slot_back(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_DAY", "1")
    assert aws.take_voice_quota()
    aws.refund_voice_quota()
    assert aws.take_voice_quota() and not aws.take_voice_quota()


def test_voice_update_refuses_when_session_has_too_many_jobs_in_flight(env):
    spec = importlib.util.spec_from_file_location("api_app", ROOT / "backend" / "functions" / "api" / "app.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    aws.get_or_create_state(SID)
    for _ in range(aws.MAX_PENDING_VOICE_JOBS):
        aws.add_pending_job(SID, ids.new_event_id())
    event = {"routeKey": "POST /voice-update", "headers": {"x-session-id": SID},
             "body": json.dumps({"source": "sample", "sample": "cleared"})}
    resp = api.handler(event, None)
    assert resp["statusCode"] == 429 and "error" in json.loads(resp["body"])


# ------------------------------------------------------------------ APPLY (plan item 10)


def _approving_plan(plan_id, event_suffix):
    aws.plan_and_start(SID, plan_id, "EVENT", event_suffix)
    aws.table().update_item(
        Key={"PK": aws.pk(SID), "SK": f"PLAN#{plan_id}"},
        UpdateExpression="SET #s = :a", ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":a": "APPROVING"},
    )


def test_apply_marks_plan_approved_and_assigns_machines(env):
    plan_id = ids.plan_id_for_event("1734400000000-f6a7b8")
    _approving_plan(plan_id, "1734400000000-f6a7b8")
    assert aws.plan_outcome(SID, plan_id, "APPLY") == "APPROVED"
    assert aws.get_plan(SID, plan_id)["status"] == "APPROVED"
    assert any(m["status"] == "ASSIGNED" for m in aws.get_state(SID)["machines"])


def test_apply_of_non_current_plan_is_superseded_not_stuck(env):
    plan_id = ids.plan_id_for_event("1734400000000-a7b8c9")
    _approving_plan(plan_id, "1734400000000-a7b8c9")
    aws.table().update_item(
        Key={"PK": aws.pk(SID), "SK": "STATE"},
        UpdateExpression="SET currentPlanId = :o", ExpressionAttributeValues={":o": "p-other"},
    )
    assert aws.plan_outcome(SID, plan_id, "APPLY") == "SUPERSEDED"
    assert aws.get_plan(SID, plan_id)["status"] == "SUPERSEDED"
    assert all(m["status"] == "FREE" for m in aws.get_state(SID)["machines"])


# ------------------------------------------------------------------ missing sample clip


def test_sample_button_says_clip_not_uploaded_instead_of_500(env):
    boto3.client("s3", region_name="ap-south-1").create_bucket(
        Bucket="snowbound-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    spec = importlib.util.spec_from_file_location("api_app", ROOT / "backend" / "functions" / "api" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    event = {"routeKey": "POST /voice-update", "headers": {"x-session-id": SID},
             "body": json.dumps({"source": "sample", "sample": "cleared"})}
    resp = mod.handler(event, None)
    assert resp["statusCode"] == 503
    assert "not uploaded" in json.loads(resp["body"])["error"]


# ------------------------------------------------------------------ crew report button (P0 item 2)


def _api_module():
    spec = importlib.util.spec_from_file_location("api_app", ROOT / "backend" / "functions" / "api" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _crew_report(mod, road):
    event = {"routeKey": "POST /crew-report", "headers": {"x-session-id": SID}, "body": json.dumps({"roadId": road})}
    return mod.handler(event, None)


def test_crew_report_opens_assigned_road_through_the_event_path(env):
    plan_id = ids.plan_id_for_event("1734400000000-c1c2c3")
    _approving_plan(plan_id, "1734400000000-c1c2c3")
    assert aws.plan_outcome(SID, plan_id, "APPLY") == "APPROVED"
    machine = next(m for m in aws.get_state(SID)["machines"] if m["status"] == "ASSIGNED")
    resp = _crew_report(_api_module(), machine["edgeId"])
    assert resp["statusCode"] == 202, resp["body"]
    body = json.loads(resp["body"])
    assert body["machineId"] == machine["id"]
    state = aws.get_state(SID)
    assert machine["edgeId"] not in state["blockedEdges"]
    assert next(m for m in state["machines"] if m["id"] == machine["id"])["status"] == "FREE"
    # Same EVENT# item a voice note writes, so the stream starts a re-plan.
    events = aws.latest_items(SID, "EVENT#")
    assert events and events[0]["update"]["status"] == "CLEARED" and events[0]["update"]["source"] == "dashboard"
    assert state.get("replanPendingSince")


def test_crew_report_refuses_a_road_nobody_is_clearing(env):
    mod = _api_module()
    blocked = aws.get_state(SID)["blockedEdges"][0]
    resp = _crew_report(mod, blocked)
    assert resp["statusCode"] == 409
    assert blocked in aws.get_state(SID)["blockedEdges"]
    assert _crew_report(mod, "E_NOT_A_ROAD")["statusCode"] == 400


def test_escalation_still_succeeds_when_the_alert_cannot_be_sent(env, monkeypatch):
    plan_id = ids.plan_id_for_event("1734400000000-d1d2d3")
    aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-d1d2d3")
    monkeypatch.setenv("ESCALATION_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:missing")
    assert aws.plan_outcome(SID, plan_id, "ESCALATE") == "ESCALATED"
    assert any(n["kind"] == "ESCALATED" for n in aws.latest_items(SID, "NOTE#"))

# ------------------------------------------------------------------ APPLY race (review item 7)


def test_apply_does_not_bring_back_a_machine_that_broke_mid_apply(env, monkeypatch):
    plan_id = ids.plan_id_for_event("1734400000000-e1e2e3")
    _approving_plan(plan_id, "1734400000000-e1e2e3")
    victim = aws.get_plan(SID, plan_id)["assignments"][0]["machineId"]
    from snowbound_core import state as state_mod
    real_apply = state_mod.apply_plan
    calls = []

    def apply_then_break(state, assignments):
        out = real_apply(state, assignments)
        if not calls:  # a crew note lands between APPLY's read and its write
            machines = [dict(m, status="BROKEN", edgeId=None) if m["id"] == victim else m for m in state["machines"]]
            aws.table().update_item(
                Key={"PK": aws.pk(SID), "SK": "STATE"},
                UpdateExpression="SET machines = :m, updatedAt = :u",
                ExpressionAttributeValues={":m": aws.to_ddb(machines), ":u": int(state["updatedAt"]) + 5},
            )
        calls.append(1)
        return out

    monkeypatch.setattr(state_mod, "apply_plan", apply_then_break)  # aws imports it at call time
    assert aws.plan_outcome(SID, plan_id, "APPLY") == "APPROVED"
    assert len(calls) == 2
    machines = {m["id"]: m for m in aws.get_state(SID)["machines"]}
    assert machines[victim]["status"] == "BROKEN"
    assert any(m["status"] == "ASSIGNED" for m in machines.values())


# ------------------------------------------------------------------ per-IP voice limit (review item 8)


def _load_api():
    spec = importlib.util.spec_from_file_location("api_app", ROOT / "backend" / "functions" / "api" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _voice_from(mod, ip):
    event = {"routeKey": "POST /voice-update", "headers": {"x-session-id": SID},
             "requestContext": {"http": {"sourceIp": ip}},
             "body": json.dumps({"source": "sample", "sample": "cleared"})}
    return mod.handler(event, None)


def test_one_ip_cannot_use_up_the_daily_voice_total(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_IP_PER_DAY", "2")
    s3 = boto3.client("s3", region_name="ap-south-1")
    s3.create_bucket(Bucket="snowbound-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    mod = _load_api()
    s3.put_object(Bucket="snowbound-test-bucket", Key=mod.SAMPLES["cleared"], Body=b"x")
    monkeypatch.setattr(aws, "start_transcription", lambda *a, **k: None)
    monkeypatch.setattr(aws, "MAX_PENDING_VOICE_JOBS", 100)
    codes = [_voice_from(mod, "203.0.113.7")["statusCode"] for _ in range(3)]
    assert codes == [202, 202, 429]
    assert _voice_from(mod, "198.51.100.9")["statusCode"] == 202  # another network still can
    # the address itself is never stored, only a daily hash
    items = aws.table().scan()["Items"]
    assert not any("203.0.113.7" in json.dumps(i, default=str) for i in items)


def test_client_quota_slot_is_refunded(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_IP_PER_DAY", "1")
    c = aws.client_key("203.0.113.7")
    assert aws.take_client_quota(c) and not aws.take_client_quota(c)
    aws.refund_client_quota(c)
    assert aws.take_client_quota(c)


def test_voice_note_gives_503_when_transcribe_needs_a_subscription(env, monkeypatch):
    s3 = boto3.client("s3", region_name="ap-south-1")
    s3.create_bucket(Bucket="snowbound-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    mod = _load_api()
    s3.put_object(Bucket="snowbound-test-bucket", Key=mod.SAMPLES["cleared"], Body=b"x")

    def refuse(*a, **k):
        raise ClientError({"Error": {"Code": "SubscriptionRequiredException",
                                     "Message": "The AWS Access Key Id needs a subscription for the service"}},
                          "StartTranscriptionJob")

    monkeypatch.setattr(aws, "start_transcription", refuse)
    r = _voice_from(mod, "203.0.113.7")
    assert r["statusCode"] == 503
    assert "unavailable" in json.loads(r["body"])["error"]
    # the refused job must not use up today's quota
    assert _voice_from(mod, "203.0.113.7")["statusCode"] == 503


# ------------------------------------------------------------------ wrong-typed input is a 400, not a 500


def _api():
    spec = importlib.util.spec_from_file_location("api_app", ROOT / "backend" / "functions" / "api" / "app.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    return api


@pytest.mark.parametrize("route,body", [
    ("POST /upload-url", {"contentType": 5}),
    ("POST /upload-url", {"contentType": ["audio/webm"]}),
    ("POST /upload-url", {"contentType": {"a": 1}}),
    ("POST /upload-url", {"contentType": True}),
    ("POST /voice-update", {"source": "sample", "sample": ["cleared"]}),
    ("POST /voice-update", {"source": "sample", "sample": {"a": 1}}),
    ("POST /voice-update", {"source": "sample", "sample": 5}),
    ("POST /voice-update", {"source": ["sample"]}),
    ("POST /voice-update", {"eventId": 5, "key": ["x"]}),
    ("POST /crew-report", {"roadId": ["E_BRIDGE_NAGGAR"]}),
    ("POST /crew-report", {"roadId": {"a": 1}}),
    ("POST /voice-text", {"source": "typed", "text": 5}),
    ("POST /voice-text", {"source": "typed", "text": "   "}),
    ("POST /voice-text", {"source": "typed"}),
    ("POST /voice-text", {"source": "typed", "text": "x" * 501}),
    ("POST /voice-text", {"source": "radio", "text": "naggar road cleared"}),
    ("POST /voice-text", {"source": ["typed"], "text": "naggar road cleared"}),
    ("POST /voice-text", {"source": "sample", "sample": ["cleared"]}),
    ("POST /voice-text", {"source": "sample", "sample": "loud"}),
    ("POST /hospital", {"nodeId": 5, "closed": True}),
    ("POST /hospital", {"nodeId": "N_NAGGAR", "closed": True}),
    ("POST /hospital", {"nodeId": "N_JARI", "closed": "yes"}),
    ("POST /hospital", {"nodeId": "N_JARI"}),
])
def test_wrong_typed_fields_are_400(env, route, body):
    api = _api()
    resp = api.handler({"routeKey": route, "headers": {"x-session-id": SID}, "body": json.dumps(body)}, None)
    assert resp["statusCode"] == 400, resp
    assert "error" in json.loads(resp["body"])


# ------------------------------------------------------------------ voice as text (no Transcribe) and hospital closures


def _post(api, route, body):
    resp = api.handler({"routeKey": route, "headers": {"x-session-id": SID}, "body": json.dumps(body)}, None)
    return resp["statusCode"], json.loads(resp["body"])


def test_sample_note_as_text_unblocks_the_road_without_transcribe(env):
    api = _api()
    assert "E_BRIDGE_NAGGAR" in aws.get_state(SID)["blockedEdges"]
    with mock.patch.object(aws, "start_transcription", side_effect=AssertionError("must not call Transcribe")):
        status, body = _post(api, "POST /voice-text", {"source": "sample", "sample": "cleared"})
    assert status == 202 and body["result"] == "EVENT"
    assert body["update"] == {"status": "CLEARED", "road_id": "E_BRIDGE_NAGGAR", "machine_id": None}
    state = aws.get_state(SID)
    assert "E_BRIDGE_NAGGAR" not in state["blockedEdges"] and state.get("replanPendingSince")
    event = aws.latest_items(SID, "EVENT#")[0]  # the stream re-plans on this, as after a voice note
    assert event["update"]["source"] == "sample" and event["update"]["transcript"] == api.SAMPLE_TEXT["cleared"]


def test_spoken_or_typed_text_is_read_by_the_same_matcher(env):
    api = _api()
    status, body = _post(api, "POST /voice-text", {"source": "browser", "text": "naggar road open ho gayi"})
    assert status == 202 and body["update"]["road_id"] == "E_BRIDGE_NAGGAR"
    # Same road again: understood, but nothing changes, so a NOTE# and no re-plan.
    status, body = _post(api, "POST /voice-text", {"source": "typed", "text": "Naggar link road cleared"})
    assert status == 200 and body["result"] == "NO_CHANGE"
    status, body = _post(api, "POST /voice-text", {"source": "sample", "sample": "broken"})
    assert status == 202 and body["update"]["machine_id"] == "JCB-03"
    assert next(m for m in aws.get_state(SID)["machines"] if m["id"] == "JCB-03")["status"] == "BROKEN"
    status, body = _post(api, "POST /voice-text", {"source": "sample", "sample": "unclear"})
    assert status == 200 and body["result"] == "UNCLEAR" and body["update"] is None
    note = aws.latest_items(SID, "NOTE#")[0]
    assert note["kind"] == "UNCLEAR" and note["transcriptHi"] == api.SAMPLE_TEXT["unclear"]


def test_closing_a_hospital_cuts_off_its_villages_and_triggers_a_replan(env):
    from snowbound_core.graph import load_default_graph
    from snowbound_core.views import state_view

    api = _api()
    graph = load_default_graph()

    def view():
        return state_view(graph, SID, aws.get_state(SID), aws.now_ms(), None, [], [], None)

    before = set(view()["cutOffVillages"])
    status, body = _post(api, "POST /hospital", {"nodeId": "N_JARI", "closed": True})
    assert status == 202 and body["closed"] is True
    after = view()
    assert after["closedHospitals"] == ["N_JARI"] and before <= set(after["cutOffVillages"])
    event = aws.latest_items(SID, "EVENT#")[0]
    assert event["update"] == {"status": "HOSPITAL_CLOSED", "node_id": "N_JARI", "source": "dashboard"}
    assert aws.get_state(SID).get("replanPendingSince")
    event_id = event["SK"].split("#", 1)[1]
    assert aws.plan_and_start(SID, ids.plan_id_for_event(event_id), "EVENT", event_id) is not None  # the re-plan
    assert _post(api, "POST /hospital", {"nodeId": "N_JARI", "closed": True})[0] == 409  # already closed
    assert _post(api, "POST /hospital", {"nodeId": "N_KULLU", "closed": True})[0] == 202
    status, body = _post(api, "POST /hospital", {"nodeId": "N_MANALI", "closed": True})
    assert status == 409 and "last open hospital" in body["error"]
    assert _post(api, "POST /hospital", {"nodeId": "N_JARI", "closed": False})[0] == 202
    assert view()["closedHospitals"] == ["N_KULLU"]
    aws.reset_session(SID)
    assert view()["closedHospitals"] == []


def test_whole_api_runs_on_a_big_synthetic_graph_with_many_hospitals(env, monkeypatch, tmp_path):
    # SYNTHETIC graph (scripts/scale_test.py): about 1,100 roads, 26 hospitals, 20 machines.
    from snowbound_core.graph import load_default_graph

    spec = importlib.util.spec_from_file_location("scale_test", ROOT / "scripts" / "scale_test.py")
    scale_test = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scale_test)
    path = tmp_path / "big_graph.json"
    path.write_text(json.dumps(scale_test.generate_graph(11, villages=600, junctions=200, extra_hospitals=25,
                                                         machines=20)), encoding="utf-8")
    monkeypatch.setenv("SNOWBOUND_GRAPH", str(path))
    load_default_graph.cache_clear()
    try:
        graph = load_default_graph()
        assert len(graph.edges) > 1000
        sid = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
        api = _api()

        def post(route, body):
            resp = api.handler({"routeKey": route, "headers": {"x-session-id": sid}, "body": json.dumps(body)}, None)
            return resp["statusCode"], json.loads(resp["body"])

        resp = api.handler({"routeKey": "GET /state", "headers": {"x-session-id": sid}}, None)
        assert resp["statusCode"] == 200 and json.loads(resp["body"])["cutOffVillages"]
        status, plan = post("POST /plans", {})
        assert status == 201 and len(plan["assignments"]) == 20
        plan_id = plan["planId"]
        aws.table().update_item(
            Key={"PK": aws.pk(sid), "SK": f"PLAN#{plan_id}"},
            UpdateExpression="SET #s = :a", ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":a": "APPROVING"},
        )
        assert aws.plan_outcome(sid, plan_id, "APPLY") == "APPROVED"
        road = plan["assignments"][0]["edgeId"]
        status, body = post("POST /crew-report", {"roadId": road})
        assert status == 202
        assert aws.plan_and_start(sid, ids.plan_id_for_event(body["eventId"]), "EVENT", body["eventId"]) is not None
        other = next(e for e in aws.get_state(sid)["blockedEdges"])
        status, body = post("POST /voice-text", {"source": "typed", "text": f"{graph.edges[other].name} khul gayi"})
        assert status == 202 and body["update"]["road_id"] == other
        status, _ = post("POST /hospital", {"nodeId": "H003", "closed": True})
        assert status == 202
    finally:
        load_default_graph.cache_clear()


@pytest.mark.parametrize("route", ["POST /voice-text", "POST /hospital", "POST /crew-report", "POST /upload-url"])
def test_deeply_nested_body_is_a_400_not_a_crash(env, route):
    api = _api()
    raw = "[" * 100_000 + "]" * 100_000
    resp = api.handler({"routeKey": route, "headers": {"x-session-id": SID}, "body": raw}, None)
    assert resp["statusCode"] == 400


def test_one_caller_cannot_start_unlimited_replans(env, monkeypatch):
    """/plans, /hospital and /crew-report each start a re-plan and a Step Functions run; one
    caller shares one daily cap across them, and other callers are not affected."""
    monkeypatch.setenv("WRITES_PER_IP_PER_DAY", "3")
    api = _api()

    def post(route, body, ip):
        event = {"routeKey": route, "headers": {"x-session-id": SID}, "body": json.dumps(body),
                 "requestContext": {"http": {"sourceIp": ip}}}
        return api.handler(event, None)["statusCode"]

    codes = [post("POST /hospital", {"nodeId": "N_JARI", "closed": i % 2 == 0}, "203.0.113.7") for i in range(2)]
    codes.append(post("POST /plans", {}, "203.0.113.7"))
    assert 429 not in codes
    assert post("POST /crew-report", {"roadId": "E_BRIDGE_NAGGAR"}, "203.0.113.7") == 429
    assert post("POST /plans", {}, "203.0.113.7") == 429
    assert post("POST /plans", {}, "198.51.100.9") == 201  # a different caller still gets through


def test_content_security_policy_allows_the_inline_theme_script():
    """The CSP lists the inline script by hash; editing the script without the hash would block it."""
    import base64
    import hashlib
    import re

    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    body = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    for text in (body, body.replace("\r\n", "\n"), body.replace("\r\n", "\n").replace("\n", "\r\n")):
        digest = base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()
        assert f"'sha256-{digest}'" in csp
    assert "'unsafe-eval'" not in csp and "object-src 'none'" in csp


# ------------------------------------------------------------------ review fixes (20 Dec)


def _replan_module():
    spec = importlib.util.spec_from_file_location("replan_app", ROOT / "backend" / "functions" / "replan" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stream_record(event_id):
    return {"dynamodb": {"Keys": {"PK": {"S": aws.pk(SID)}, "SK": {"S": f"EVENT#{event_id}"}}}}


def test_event_from_before_a_reset_does_not_plan_on_the_fresh_session(env):
    old_event = ids.new_event_id(aws.now_ms() - 5000)  # written, then Reset before the stream delivered it
    aws.reset_session(SID)
    out = _replan_module().handler({"Records": [_stream_record(old_event)]}, None)
    assert out["results"][0]["created"] is False
    state = aws.get_state(SID)
    assert state.get("currentPlanId") is None and aws.latest_items(SID, "PLAN#") == [] and _executions() == []


def test_event_after_a_reset_still_plans(env):
    aws.reset_session(SID)
    new_event = ids.new_event_id(aws.now_ms() + 1)
    out = _replan_module().handler({"Records": [_stream_record(new_event)]}, None)
    assert out["results"][0]["created"] is True
    assert aws.get_state(SID)["currentPlanId"] == ids.plan_id_for_event(new_event)


def test_refused_write_requests_do_not_use_up_the_daily_cap(env, monkeypatch):
    monkeypatch.setenv("WRITES_PER_IP_PER_DAY", "2")
    api = _api()

    def post(route, body):
        event = {"routeKey": route, "headers": {"x-session-id": SID}, "body": json.dumps(body),
                 "requestContext": {"http": {"sourceIp": "203.0.113.9"}}}
        return api.handler(event, None)["statusCode"]

    blocked = aws.get_state(SID)["blockedEdges"][0]
    refused = [post("POST /hospital", {"nodeId": "nope", "closed": True}),       # 400 bad node
               post("POST /hospital", {"nodeId": "N_JARI", "closed": False}),    # 409 already open
               post("POST /crew-report", {"roadId": blocked}),                   # 409 nobody clearing it
               post("POST /crew-report", "[" * 100_000)]                         # 400 nested body
    assert refused == [400, 409, 409, 400]
    # the two real writes still fit in the cap, and the third is refused
    assert [post("POST /hospital", {"nodeId": "N_JARI", "closed": c}) for c in (True, False)] == [202, 202]
    assert post("POST /plans", {}) == 429


def test_refused_sample_voice_note_copies_nothing_into_the_bucket(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_IP_PER_DAY", "1")
    s3 = boto3.client("s3", region_name="ap-south-1")
    s3.create_bucket(Bucket="snowbound-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    mod = _load_api()
    s3.put_object(Bucket="snowbound-test-bucket", Key=mod.SAMPLES["cleared"], Body=b"x")
    assert aws.take_client_quota(aws.client_key("203.0.113.7"))  # this network's one note is used
    assert _voice_from(mod, "203.0.113.7")["statusCode"] == 429
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket="snowbound-test-bucket").get("Contents", [])]
    assert not any(k.startswith("uploads/") for k in keys)


def test_missing_sample_clip_gives_the_quota_back(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_IP_PER_DAY", "1")
    boto3.client("s3", region_name="ap-south-1").create_bucket(
        Bucket="snowbound-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    mod = _load_api()
    assert _voice_from(mod, "203.0.113.7")["statusCode"] == 503
    assert _voice_from(mod, "203.0.113.7")["statusCode"] == 503  # not 429: the first one was refunded


def test_text_note_on_an_expired_session_gives_the_quota_back(env, monkeypatch):
    monkeypatch.setenv("VOICE_JOBS_PER_IP_PER_DAY", "1")
    api = _api()
    monkeypatch.setattr(aws, "apply_crew_note", lambda *a, **k: {"skipped": "session expired"})
    event = {"routeKey": "POST /voice-text", "headers": {"x-session-id": SID},
             "body": json.dumps({"source": "sample", "sample": "cleared"}),
             "requestContext": {"http": {"sourceIp": "203.0.113.7"}}}
    assert api.handler(event, None)["statusCode"] == 409
    assert aws.take_client_quota(aws.client_key("203.0.113.7"))  # the slot is free again


@pytest.mark.parametrize("code,expected", [("InvalidToken", "SUPERSEDED"), ("TaskDoesNotExist", "SUPERSEDED"),
                                           ("TaskTimedOut", "APPROVING")])
def test_decision_on_a_workflow_that_is_gone_does_not_leave_the_plan_stuck(env, monkeypatch, code, expected):
    plan_id = ids.plan_id_for_event("1734400000000-e1e2e3")
    aws.plan_and_start(SID, plan_id, "EVENT", "1734400000000-e1e2e3")
    aws.store_task_token(SID, plan_id, "token-1", "arn:x")

    def gone(**kwargs):
        raise ClientError({"Error": {"Code": code, "Message": "gone"}}, "SendTaskSuccess")

    monkeypatch.setattr(aws.sfn(), "send_task_success", gone)
    status, body = aws.decide(SID, plan_id, "APPROVE")
    assert status == 409 and body["code"] == code
    # A timed-out task is closed by the workflow's own Escalate state, which accepts APPROVING.
    assert aws.get_plan(SID, plan_id)["status"] == expected


def test_one_caller_cannot_open_unlimited_sessions(env, monkeypatch):
    monkeypatch.setenv("SESSIONS_PER_IP_PER_DAY", "2")
    api = _api()

    def get_state(sid, ip="203.0.113.7"):
        event = {"routeKey": "GET /state", "headers": {"x-session-id": sid},
                 "requestContext": {"http": {"sourceIp": ip}}}
        return api.handler(event, None)["statusCode"]

    sids = ["%08x-0000-4000-8000-000000000000" % i for i in range(3)]
    assert [get_state(s) for s in sids] == [200, 200, 429]
    assert aws.get_state(sids[2]) is None  # nothing was written for the refused one
    assert get_state(sids[0]) == 200       # an existing session is never refused
    assert get_state(SID) == 200           # nor one made before (the fixture's)
    assert get_state(sids[2], "198.51.100.9") == 200  # another caller still can


def test_ipv6_callers_share_one_cap_per_64():
    a = aws.client_key("2001:db8:1:2:aaaa::1")
    assert a == aws.client_key("2001:db8:1:2:ffff:ffff:ffff:ffff")
    assert a != aws.client_key("2001:db8:1:3::1")
    assert aws.client_key("::ffff:203.0.113.7") == aws.client_key("203.0.113.7")
    assert aws.client_key("203.0.113.7") != aws.client_key("203.0.113.8")


def test_escalation_emails_stop_at_the_daily_cap_but_the_note_is_still_written(env, monkeypatch):
    monkeypatch.setenv("ESCALATION_EMAILS_PER_DAY", "1")
    topic = boto3.client("sns").create_topic(Name="esc")["TopicArn"]
    monkeypatch.setenv("ESCALATION_TOPIC_ARN", topic)
    sent = []
    monkeypatch.setattr(aws.sns(), "publish", lambda **kw: sent.append(kw))
    for suffix in ("f1f2f3", "f4f5f6"):
        plan_id = ids.plan_id_for_event(f"1734400000000-{suffix}")
        aws.plan_and_start(SID, plan_id, "EVENT", f"1734400000000-{suffix}")
        assert aws.plan_outcome(SID, plan_id, "ESCALATE") == "ESCALATED"
    assert len(sent) == 1
    assert sum(n["kind"] == "ESCALATED" for n in aws.latest_items(SID, "NOTE#")) == 2


def test_content_security_policy_allows_the_pinned_speech_library():
    """Speak runs Whisper in a worker through transformers.js and its ONNX runtime. The CSP allows
    exactly those pinned paths; bumping a version in speech-worker.js without the CSP breaks Speak."""
    import re

    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    worker = (ROOT / "frontend" / "speech-worker.js").read_text(encoding="utf-8")
    lib = re.search(r'from "(https://cdn\.jsdelivr\.net/npm/@huggingface/transformers@[\d.]+)"', worker).group(1)
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";") if d.strip())
    assert lib in directives["script-src"] and lib in directives["worker-src"]
    assert "'wasm-unsafe-eval'" in directives["script-src"] and "'unsafe-eval'" not in csp
    assert "https://huggingface.co" in directives["connect-src"]
    assert "https://cdn.jsdelivr.net " not in csp + " "  # never the whole CDN, only pinned paths
    assert re.search(r'REVISION = "[0-9a-f]{40}"', worker)  # the model is pinned to one commit
