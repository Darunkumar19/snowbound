"""AWS glue shared by the Lambdas (plan sections 8-10). Only Lambdas import this module.

DynamoDB single table:
  PK = SESSION#<sid>
  SK = STATE                      live state (blockedEdges, machines, currentPlanId, ...)
       EVENT#<eventId>            crew update that changed state (Streams -> replan)
       PLAN#<planId>              plan + status PENDING/APPROVING/REJECTING/APPROVED/REJECTED/ESCALATED/SUPERSEDED/NOTHING_TO_DO
       NOTE#<eventId-format>      things the UI should show that did not change state
Every item carries expiresAt (TTL, 24 h).
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import time
from decimal import Decimal
from functools import lru_cache
from typing import Any, Optional

import boto3
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from . import ids
from .extraction import build_prompt, match_update, parse_extraction
from .graph import load_default_graph
from .state import apply_crew_update, clamp_timeout, initial_state, plan_for_state

log = logging.getLogger(__name__)

TTL_SECONDS = 24 * 3600
OPEN_PLAN_STATUSES = ("PENDING", "APPROVING", "REJECTING")
MEDIA_FORMATS = {
    "audio/webm": "webm",
    "audio/mp4": "mp4",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/ogg": "ogg",
    "audio/flac": "flac",
}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # plan section 9 item 4
# Transcribe is billed per job and the API is public, so cap it: a few voice notes in
# flight per session, and a stack-wide daily total (template parameter VoiceJobsPerDay).
MAX_PENDING_VOICE_JOBS = 3


def env(name: str, default: Optional[str] = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"missing environment variable {name}")
    return value


def now_ms() -> int:
    return int(time.time() * 1000)


def expires_at() -> int:
    return int(time.time()) + TTL_SECONDS


# ---------------------------------------------------------------- clients


@lru_cache(maxsize=None)
def table():
    return boto3.resource("dynamodb").Table(env("TABLE_NAME"))


@lru_cache(maxsize=None)
def ddb_client():
    return boto3.client("dynamodb")


@lru_cache(maxsize=None)
def s3():
    return boto3.client("s3", config=Config(signature_version="s3v4"))


@lru_cache(maxsize=None)
def sfn():
    return boto3.client("stepfunctions")


@lru_cache(maxsize=None)
def transcribe():
    return boto3.client("transcribe")


@lru_cache(maxsize=None)
def bedrock():
    return boto3.client(
        "bedrock-runtime",
        config=Config(connect_timeout=3, read_timeout=12, retries={"max_attempts": 1}),
    )


@lru_cache(maxsize=None)
def sns():
    return boto3.client("sns")


# ---------------------------------------------------------------- conversions


def to_ddb(value: Any) -> Any:
    """Python -> DynamoDB-safe (floats become Decimal)."""
    return json.loads(json.dumps(value), parse_float=Decimal)


def from_ddb(value: Any) -> Any:
    if isinstance(value, list):
        return [from_ddb(v) for v in value]
    if isinstance(value, dict):
        return {k: from_ddb(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def pk(session_id: str) -> str:
    return f"SESSION#{session_id}"


# ---------------------------------------------------------------- state


def get_state(session_id: str) -> Optional[dict]:
    item = table().get_item(Key={"PK": pk(session_id), "SK": "STATE"}, ConsistentRead=True).get("Item")
    return from_ddb(item) if item else None


def create_state(session_id: str) -> dict:
    """Create the session lazily (first GET /state). Safe under concurrent calls."""
    state = initial_state(load_default_graph(), now_ms())
    item = {"PK": pk(session_id), "SK": "STATE", **state, "expiresAt": expires_at()}
    try:
        table().put_item(Item=to_ddb(item), ConditionExpression="attribute_not_exists(PK)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return get_state(session_id) or state
    return from_ddb(to_ddb(item))


class SessionQuotaExceeded(Exception):
    """This caller has opened today's allowance of new sessions (SESSIONS_PER_IP_PER_DAY)."""


def get_or_create_state(session_id: str, client: Optional[str] = None) -> dict:
    """The session's STATE, created on first use. Any UUID starts a session, so with a caller key
    a new one counts against that caller's daily "session" cap: a script cycling UUIDs cannot
    fill the table. A browser keeps its session id (Reset reuses it), so people never meet the cap."""
    state = get_state(session_id)
    if state is not None:
        return state
    if client and not take_client_quota(client, "session"):
        raise SessionQuotaExceeded()
    return create_state(session_id)


def set_approval_timeout(session_id: str, seconds: object) -> None:
    table().update_item(
        Key={"PK": pk(session_id), "SK": "STATE"},
        UpdateExpression="SET approvalTimeoutSeconds = :t",
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeValues={":t": clamp_timeout(seconds)},
    )


def add_pending_job(session_id: str, event_id: str) -> None:
    table().update_item(
        Key={"PK": pk(session_id), "SK": "STATE"},
        UpdateExpression="SET pendingVoiceJobs.#e = :t",
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames={"#e": event_id},
        ExpressionAttributeValues={":t": now_ms()},
    )


def remove_pending_job(session_id: str, event_id: str) -> None:
    try:
        table().update_item(
            Key={"PK": pk(session_id), "SK": "STATE"},
            UpdateExpression="REMOVE pendingVoiceJobs.#e",
            ConditionExpression="attribute_exists(PK)",
            ExpressionAttributeNames={"#e": event_id},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def take_voice_quota() -> bool:
    """Count one Transcribe job against today's (UTC) stack-wide limit; False once it is used up."""
    limit = int(os.environ.get("VOICE_JOBS_PER_DAY", "200"))
    try:
        table().update_item(
            Key={"PK": "QUOTA#voice", "SK": time.strftime("%Y-%m-%d", time.gmtime())},
            UpdateExpression="ADD jobs :one SET expiresAt = :x",
            ConditionExpression="attribute_not_exists(jobs) OR jobs < :max",
            ExpressionAttributeValues={":one": 1, ":max": limit, ":x": expires_at() + TTL_SECONDS},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def client_key(source_ip: Optional[str]) -> Optional[str]:
    """A per-day hash of the caller's IP, so the quota table never stores the address itself."""
    if not source_ip:
        return None
    # IP_HASH_SALT is a secret (see the IpHashSalt parameter). Without it the bucket name is the
    # only salt, which is not secret, so a local run still works but the hash is weaker.
    secret = os.environ.get("IP_HASH_SALT") or os.environ.get("BUCKET_NAME", "")
    salt = f"{secret}|{time.strftime('%Y-%m-%d', time.gmtime())}"
    return hashlib.sha256(f"{salt}|{_caller_network(source_ip)}".encode()).hexdigest()[:20]


def _caller_network(source_ip: str) -> str:
    """The unit a daily cap counts. An IPv4 address is itself; an IPv6 address counts as its /64,
    because one home or phone is handed a whole /64 and could otherwise rotate through it to
    get a fresh cap on every request."""
    try:
        addr = ipaddress.ip_address(source_ip)
    except ValueError:
        return source_ip
    if addr.version == 6:
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


# Per-caller daily counters: kind -> (env var with the limit, default limit).
CLIENT_QUOTAS = {
    "voice": ("VOICE_JOBS_PER_IP_PER_DAY", "50"),
    "write": ("WRITES_PER_IP_PER_DAY", "300"),
    "session": ("SESSIONS_PER_IP_PER_DAY", "500"),
}


def _client_quota_key(client: str, kind: str = "voice") -> dict:
    return {"PK": f"QUOTA#{kind}ip#{client}", "SK": time.strftime("%Y-%m-%d", time.gmtime())}


def take_client_quota(client: str, kind: str = "voice") -> bool:
    """Count one request against this caller's daily limit for ``kind``; False once it is used up.

    "voice": voice notes (VOICE_JOBS_PER_IP_PER_DAY), so one script on one network cannot use up
    the stack-wide daily total while judges test. "write": requests that start a re-plan and a
    Step Functions execution (WRITES_PER_IP_PER_DAY), so one caller cannot run up a bill.
    """
    env_name, default = CLIENT_QUOTAS[kind]
    limit = int(os.environ.get(env_name, default))
    try:
        table().update_item(
            Key=_client_quota_key(client, kind),
            UpdateExpression="ADD jobs :one SET expiresAt = :x",
            ConditionExpression="attribute_not_exists(jobs) OR jobs < :max",
            ExpressionAttributeValues={":one": 1, ":max": limit, ":x": expires_at() + TTL_SECONDS},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def refund_client_quota(client: str, kind: str = "voice") -> None:
    """Give back a slot taken by take_client_quota(client, kind) for a request that started nothing."""
    try:
        table().update_item(
            Key=_client_quota_key(client, kind),
            UpdateExpression="ADD jobs :minus",
            ConditionExpression="jobs > :zero",
            ExpressionAttributeValues={":minus": -1, ":zero": 0},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def take_escalation_email_quota() -> bool:
    """Count one escalation email against today's (UTC) stack-wide limit; False once it is used up.

    Anyone can start a plan with the 15 s demo timeout, so without this cap a script could make
    the escalation topic mail the senior engineer every few seconds."""
    limit = int(os.environ.get("ESCALATION_EMAILS_PER_DAY", "50"))
    try:
        table().update_item(
            Key={"PK": "QUOTA#escalation", "SK": time.strftime("%Y-%m-%d", time.gmtime())},
            UpdateExpression="ADD jobs :one SET expiresAt = :x",
            ConditionExpression="attribute_not_exists(jobs) OR jobs < :max",
            ExpressionAttributeValues={":one": 1, ":max": limit, ":x": expires_at() + TTL_SECONDS},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def refund_voice_quota() -> None:
    """Give back a slot taken by take_voice_quota when the Transcribe job did not start."""
    try:
        table().update_item(
            Key={"PK": "QUOTA#voice", "SK": time.strftime("%Y-%m-%d", time.gmtime())},
            UpdateExpression="ADD jobs :minus",
            ConditionExpression="jobs > :zero",
            ExpressionAttributeValues={":minus": -1, ":zero": 0},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def put_note(session_id: str, kind: str, text: str, event_id: Optional[str] = None, **extra: Any) -> None:
    note_id = event_id or ids.new_event_id()
    item = {
        "PK": pk(session_id),
        "SK": f"NOTE#{note_id}",
        "kind": kind,
        "message": text,
        "createdAt": now_ms(),
        "expiresAt": expires_at(),
        **extra,
    }
    try:
        table().put_item(Item=to_ddb(item), ConditionExpression="attribute_not_exists(SK)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def get_plan(session_id: str, plan_id: str) -> Optional[dict]:
    item = table().get_item(Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"}, ConsistentRead=True).get("Item")
    return from_ddb(item) if item else None


def latest_items(session_id: str, prefix: str, limit: int = 10) -> list:
    resp = table().query(
        KeyConditionExpression=Key("PK").eq(pk(session_id)) & Key("SK").begins_with(prefix),
        ScanIndexForward=False,
        Limit=limit,
    )
    return [from_ddb(i) for i in resp.get("Items", [])]


def already_processed(session_id: str, event_id: str) -> bool:
    for sk in (f"EVENT#{event_id}", f"NOTE#{event_id}"):
        if table().get_item(Key={"PK": pk(session_id), "SK": sk}).get("Item"):
            return True
    return False


def record_crew_event(session_id: str, event_id: str, old_state: dict, new_state: dict, update: dict) -> str:
    """Write EVENT# and the new STATE in one transaction.

    Returns OK, DUPLICATE (EVENT# already exists) or STALE (STATE changed since read).
    """
    ts = now_ms()
    state_item = {
        **{k: v for k, v in new_state.items() if k not in ("PK", "SK")},
        "PK": pk(session_id),
        "SK": "STATE",
        "updatedAt": ts,
        "replanPendingSince": ts,
        "expiresAt": expires_at(),
    }
    state_item.get("pendingVoiceJobs", {}).pop(event_id, None)
    event_item = {
        "PK": pk(session_id),
        "SK": f"EVENT#{event_id}",
        "update": update,
        "createdAt": ts,
        "expiresAt": expires_at(),
    }
    ser = TypeSerializer()

    def marshal(d: dict) -> dict:
        return {k: ser.serialize(v) for k, v in to_ddb(d).items()}

    try:
        ddb_client().transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": env("TABLE_NAME"),
                        "Item": marshal(event_item),
                        "ConditionExpression": "attribute_not_exists(SK)",
                    }
                },
                {
                    "Put": {
                        "TableName": env("TABLE_NAME"),
                        "Item": marshal(state_item),
                        "ConditionExpression": "updatedAt = :u",
                        "ExpressionAttributeValues": {":u": ser.serialize(to_ddb(old_state["updatedAt"]))},
                    }
                },
            ]
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        reasons = [r.get("Code") for r in exc.response.get("CancellationReasons", [])]
        if reasons and reasons[0] == "ConditionalCheckFailed":
            return "DUPLICATE"
        return "STALE"
    return "OK"


NOTE_TEXT = {
    "NO_CHANGE": "Crew note understood, but it does not change the road state.",
    "UNCLEAR": "Could not tell which road or machine the crew meant. Please call the crew.",
    "FAILED": "Transcription failed. Please call the crew.",
    "AI_FAILED": "Could not read the voice note right now (service busy or timed out). Please call the crew or send it again.",
}


def apply_crew_note(session_id: str, event_id: str, state: dict, transcript: str, update: Optional[dict],
                    source: Optional[str] = None) -> dict:
    """Store what one crew note says, whatever turned it into text (Transcribe, the browser, typing).

    A note that changes the roads or machines becomes EVENT# + new STATE (the stream then
    re-plans); anything else becomes a NOTE# the dashboard shows. Returns {"event": OK or
    DUPLICATE}, {"note": kind} or {"skipped": "session expired"}.
    """
    said = transcript[:500]
    if update is None:
        put_note(session_id, "UNCLEAR", NOTE_TEXT["UNCLEAR"], event_id=event_id, transcriptHi=said)
        remove_pending_job(session_id, event_id)
        return {"note": "UNCLEAR"}
    graph = load_default_graph()
    stored = {**update, "transcript": said, **({"source": source} if source else {})}
    for _attempt in range(3):  # optimistic lock on STATE.updatedAt
        new_state, note_kind = apply_crew_update(graph, state, update)
        if new_state is None:
            put_note(session_id, note_kind, NOTE_TEXT[note_kind], event_id=event_id, transcriptHi=said)
            remove_pending_job(session_id, event_id)
            return {"note": note_kind}
        result = record_crew_event(session_id, event_id, state, new_state, stored)
        if result in ("OK", "DUPLICATE"):
            return {"event": result}
        state = get_state(session_id)
        if state is None:
            return {"skipped": "session expired"}
    raise RuntimeError("state kept changing")


# ---------------------------------------------------------------- plans


def _supersede_open_plans(session_id: str, except_plan: Optional[str] = None) -> None:
    for plan in latest_items(session_id, "PLAN#", limit=20):
        if plan["planId"] == except_plan or plan.get("status") not in OPEN_PLAN_STATUSES:
            continue
        try:
            table().update_item(
                Key={"PK": pk(session_id), "SK": f"PLAN#{plan['planId']}"},
                UpdateExpression="SET #s = :sup",
                ConditionExpression="#s IN (:p, :a, :r)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":sup": "SUPERSEDED", ":p": "PENDING", ":a": "APPROVING", ":r": "REJECTING"},
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            continue
        if plan.get("executionArn"):
            try:
                sfn().stop_execution(executionArn=plan["executionArn"], cause="superseded by a newer plan")
            except ClientError:
                pass  # already finished


def plan_and_start(session_id: str, plan_id: str, trigger: str, trigger_event_id: Optional[str] = None) -> Optional[dict]:
    """Compute a plan from current state, store it and start its approval workflow.

    Idempotent: planId is derived from the triggering event, the PLAN# put is
    conditional and the Step Functions execution name is the planId. If an earlier
    attempt stored the plan but failed before its workflow started, a retry finishes
    the job (see _finish_plan) instead of leaving the plan PENDING forever.
    Returns the plan only when this call created it.
    """
    existing = get_plan(session_id, plan_id)
    if existing:
        _finish_plan(session_id, existing)
        return None
    state = get_state(session_id)
    if state is None:
        return None
    graph = load_default_graph()
    assignments, idle, metrics = plan_for_state(graph, state)
    _supersede_open_plans(session_id, except_plan=plan_id)
    status = "PENDING" if assignments else "NOTHING_TO_DO"
    plan = {
        "PK": pk(session_id),
        "SK": f"PLAN#{plan_id}",
        "planId": plan_id,
        "trigger": trigger,
        "engine": "A",
        "status": status,
        "assignments": assignments,
        "idleMachines": idle,
        "metrics": metrics,
        "plannedAtMs": now_ms(),
        "approvalTimeoutSeconds": clamp_timeout(state.get("approvalTimeoutSeconds")),
        "expiresAt": expires_at(),
    }
    if trigger_event_id:
        plan["triggerEventId"] = trigger_event_id
    try:
        table().put_item(Item=to_ddb(plan), ConditionExpression="attribute_not_exists(SK)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        _finish_plan(session_id, get_plan(session_id, plan_id) or plan)  # lost a race: finish theirs
        return None
    _finish_plan(session_id, plan)
    return from_ddb(to_ddb(plan))


def _execution_arn(plan_id: str) -> str:
    sm = env("STATE_MACHINE_ARN")
    return sm.replace(":stateMachine:", ":execution:", 1) + ":" + plan_id


def _finish_plan(session_id: str, plan: dict) -> None:
    """Steps after the PLAN# put. Safe to repeat; a retry picks up where a crash stopped.

    Only plans still PENDING (or NOTHING_TO_DO) are touched: a SUPERSEDED or decided
    plan must not become current again.
    """
    plan_id = plan["planId"]
    if plan.get("status") not in ("PENDING", "NOTHING_TO_DO"):
        return
    table().update_item(
        Key={"PK": pk(session_id), "SK": "STATE"},
        UpdateExpression="SET currentPlanId = :p REMOVE replanPendingSince",
        ExpressionAttributeValues={":p": plan_id},
    )
    if plan["status"] != "PENDING" or plan.get("executionArn"):
        return
    try:
        # Same name + same input is idempotent for STANDARD workflows: a repeat call
        # returns the running execution instead of starting a second one.
        arn = sfn().start_execution(
            stateMachineArn=env("STATE_MACHINE_ARN"),
            name=plan_id,
            input=json.dumps(
                {
                    "sessionId": session_id,
                    "planId": plan_id,
                    "approvalTimeoutSeconds": int(plan["approvalTimeoutSeconds"]),
                }
            ),
        )["executionArn"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise
        arn = _execution_arn(plan_id)
    table().update_item(
        Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"},
        UpdateExpression="SET executionArn = :e",
        ExpressionAttributeValues={":e": arn},
    )


def store_task_token(session_id: str, plan_id: str, token: str, execution_arn: str) -> bool:
    try:
        table().update_item(
            Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"},
            UpdateExpression="SET taskToken = :t, executionArn = :e",
            ConditionExpression="#s = :p",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":t": token, ":e": execution_arn, ":p": "PENDING"},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def decide(session_id: str, plan_id: str, decision: str) -> tuple:
    """POST /plans/{id}/decision. Returns (http status, body)."""
    if decision not in ("APPROVE", "REJECT"):
        return 400, {"error": "decision must be APPROVE or REJECT"}
    plan = get_plan(session_id, plan_id)
    if plan is None:
        return 404, {"error": "plan not found"}
    if not plan.get("taskToken"):
        return 409, {"error": "plan is not waiting for a decision", "status": plan.get("status")}
    interim = "APPROVING" if decision == "APPROVE" else "REJECTING"
    try:
        table().update_item(
            Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"},
            UpdateExpression="SET #s = :i, decidedAt = :d",
            ConditionExpression="#s = :p",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":i": interim, ":p": "PENDING", ":d": now_ms()},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            current = get_plan(session_id, plan_id) or {}
            return 409, {"error": "plan already decided or superseded", "status": current.get("status")}
        raise
    try:
        sfn().send_task_success(taskToken=plan["taskToken"], output=json.dumps({"decision": decision}))
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code in ("TaskTimedOut", "InvalidToken", "TaskDoesNotExist"):
            if code != "TaskTimedOut":
                # The workflow is gone (stopped by a newer plan or a reset), so no Step Functions
                # state will ever move this plan on. Close it here instead of leaving it APPROVING
                # or REJECTING for good. A timed-out task is left alone: its Escalate state runs.
                try:
                    table().update_item(
                        Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"},
                        UpdateExpression="SET #s = :sup REMOVE taskToken",
                        ConditionExpression="#s = :i",
                        ExpressionAttributeNames={"#s": "status"},
                        ExpressionAttributeValues={":i": interim, ":sup": "SUPERSEDED"},
                    )
                except ClientError as inner:
                    if inner.response["Error"]["Code"] != "ConditionalCheckFailedException":
                        raise
            return 409, {"error": "approval window closed", "code": code}
        # Transient: put the plan back so the engineer can retry.
        table().update_item(
            Key={"PK": pk(session_id), "SK": f"PLAN#{plan_id}"},
            UpdateExpression="SET #s = :p",
            ConditionExpression="#s = :i",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":i": interim, ":p": "PENDING"},
        )
        return 503, {"error": "could not reach the workflow, try again"}
    return 202, {"planId": plan_id, "status": interim}


def plan_outcome(session_id: str, plan_id: str, action: str) -> str:
    """Step Functions Apply / Reject / Escalate. Returns the resulting status or SKIPPED."""
    from .state import apply_plan  # local import keeps module import light

    plan = get_plan(session_id, plan_id)
    if plan is None:
        return "SKIPPED"
    key = {"PK": pk(session_id), "SK": f"PLAN#{plan_id}"}
    if action == "APPLY":
        ser = TypeSerializer()
        # Optimistic lock on STATE.updatedAt: a crew update (say JCB-03 broke down) written
        # between our read and our write must not be overwritten by machines computed from
        # the older state, or the broken machine would come back ASSIGNED. On a lost race,
        # read again and recompute; apply_plan skips machines no longer FREE.
        for _attempt in range(4):
            state = get_state(session_id)
            if state is None:
                return "SKIPPED"
            if state.get("currentPlanId") != plan_id:
                break  # superseded or reset while approving
            new_state = apply_plan(state, plan.get("assignments", []))
            try:
                ddb_client().transact_write_items(
                    TransactItems=[
                        {
                            "Update": {
                                "TableName": env("TABLE_NAME"),
                                "Key": {k: ser.serialize(v) for k, v in key.items()},
                                "UpdateExpression": "SET #s = :applied REMOVE taskToken",
                                "ConditionExpression": "#s = :approving",
                                "ExpressionAttributeNames": {"#s": "status"},
                                "ExpressionAttributeValues": {
                                    ":applied": ser.serialize("APPROVED"),
                                    ":approving": ser.serialize("APPROVING"),
                                },
                            }
                        },
                        {
                            "Update": {
                                "TableName": env("TABLE_NAME"),
                                "Key": {"PK": ser.serialize(pk(session_id)), "SK": ser.serialize("STATE")},
                                "UpdateExpression": "SET machines = :m, updatedAt = :u",
                                "ConditionExpression": "currentPlanId = :p AND updatedAt = :old",
                                "ExpressionAttributeValues": {
                                    ":m": ser.serialize(to_ddb(new_state["machines"])),
                                    ":u": ser.serialize(max(now_ms(), int(state["updatedAt"]) + 1)),
                                    ":p": ser.serialize(plan_id),
                                    ":old": ser.serialize(to_ddb(state["updatedAt"])),
                                },
                            }
                        },
                    ]
                )
            except ClientError as exc:
                if exc.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                reasons = [r.get("Code") for r in exc.response.get("CancellationReasons", [])]
                if reasons and reasons[0] == "ConditionalCheckFailed":
                    return "SKIPPED"  # the plan is no longer APPROVING; someone else finished it
                continue  # STATE changed under us (or the plan stopped being current): re-read
            return "APPROVED"
        # No longer the current plan (superseded or reset while approving), or STATE kept
        # changing. Apply nothing, and never leave the plan stuck in APPROVING.
        try:
            table().update_item(
                Key=key,
                UpdateExpression="SET #s = :sup REMOVE taskToken",
                ConditionExpression="#s = :approving",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":sup": "SUPERSEDED", ":approving": "APPROVING"},
            )
        except ClientError as inner:
            if inner.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
        return "SUPERSEDED"

    target = {"REJECT": "REJECTED", "ESCALATE": "ESCALATED"}.get(action)
    if target is None:
        raise ValueError(f"unknown action {action!r}")
    allowed = ("REJECTING",) if action == "REJECT" else OPEN_PLAN_STATUSES
    names = {f":s{i}": s for i, s in enumerate(allowed)}
    try:
        table().update_item(
            Key=key,
            UpdateExpression="SET #s = :t REMOVE taskToken",
            ConditionExpression=f"#s IN ({', '.join(names)})",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":t": target, **names},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return "SKIPPED"
        raise
    if action == "ESCALATE":
        text = "A clearing plan was not approved in time. Escalated to the senior engineer."
        put_note(session_id, "ESCALATED", text, planId=plan_id)
        topic = os.environ.get("ESCALATION_TOPIC_ARN")
        if topic and not take_escalation_email_quota():
            # The NOTE above still shows the escalation on the dashboard; only the mail is skipped.
            log.warning("escalation email for %s skipped: today's email limit is used up", plan_id)
            topic = None
        if topic:
            try:
                sns().publish(TopicArn=topic, Subject="Snowbound plan escalated", Message=f"{text}\nPlan {plan_id}, session {session_id}.")
            except (ClientError, BotoCoreError):
                # The NOTE is already written and the plan is ESCALATED; a failed mail must not
                # make Step Functions retry a step that can no longer change anything.
                log.exception("escalation alert for %s not sent", plan_id)
    return target


def reset_session(session_id: str) -> dict:
    for plan in latest_items(session_id, "PLAN#", limit=50):
        if plan.get("status") in OPEN_PLAN_STATUSES and plan.get("executionArn"):
            try:
                sfn().stop_execution(executionArn=plan["executionArn"], cause="session reset")
            except ClientError:
                pass
    resp = table().query(KeyConditionExpression=Key("PK").eq(pk(session_id)), ProjectionExpression="PK, SK")
    with table().batch_writer() as batch:
        for item in resp.get("Items", []):
            batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
    return create_state(session_id)


# ---------------------------------------------------------------- audio


def vocabulary_ready() -> Optional[str]:
    name = os.environ.get("VOCABULARY_NAME", "")
    if not name:
        return None
    try:
        resp = transcribe().get_vocabulary(VocabularyName=name)
    except ClientError:
        return None
    return name if resp.get("VocabularyState") == "READY" else None


def upload_key(session_id: str, event_id: str, ext: str) -> str:
    return f"uploads/{session_id}/{event_id}.{ext}"


def presigned_upload(session_id: str, event_id: str, content_type: str) -> dict:
    ext = MEDIA_FORMATS[content_type]
    key = upload_key(session_id, event_id, ext)
    post = s3().generate_presigned_post(
        Bucket=env("BUCKET_NAME"),
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, MAX_UPLOAD_BYTES]],
        ExpiresIn=120,
    )
    return {"eventId": event_id, "key": key, "url": post["url"], "fields": post["fields"]}


def upload_size(key: str) -> Optional[int]:
    try:
        return s3().head_object(Bucket=env("BUCKET_NAME"), Key=key)["ContentLength"]
    except ClientError:
        return None


def copy_sample(sample_key: str, dest_key: str) -> None:
    s3().copy_object(Bucket=env("BUCKET_NAME"), Key=dest_key, CopySource={"Bucket": env("BUCKET_NAME"), "Key": sample_key})


def start_transcription(session_id: str, event_id: str, key: str) -> None:
    ext = key.rsplit(".", 1)[-1]
    params = {
        "TranscriptionJobName": ids.job_name(session_id, event_id),
        "LanguageCode": "hi-IN",
        "Media": {"MediaFileUri": f"s3://{env('BUCKET_NAME')}/{key}"},
        "MediaFormat": ext,
        "OutputBucketName": env("BUCKET_NAME"),
        "OutputKey": f"transcripts/{session_id}/{event_id}.json",
    }
    vocab = vocabulary_ready()
    if vocab:
        params["Settings"] = {"VocabularyName": vocab}
    transcribe().start_transcription_job(**params)


def read_transcript(session_id: str, event_id: str) -> str:
    obj = s3().get_object(Bucket=env("BUCKET_NAME"), Key=f"transcripts/{session_id}/{event_id}.json")
    data = json.loads(obj["Body"].read())
    return " ".join(t.get("transcript", "") for t in data.get("results", {}).get("transcripts", [])).strip()


def extract_update(transcript: str) -> Optional[dict]:
    """Rule matcher by default; Bedrock only when the stack sets EXTRACTOR=bedrock."""
    graph = load_default_graph()
    if os.environ.get("EXTRACTOR", "rules") != "bedrock":
        return match_update(graph, transcript)
    resp = bedrock().converse(
        modelId=env("BEDROCK_MODEL_ID"),
        messages=[{"role": "user", "content": [{"text": build_prompt(graph, transcript)}]}],
        inferenceConfig={"maxTokens": 200, "temperature": 0},
    )
    parts = resp["output"]["message"]["content"]
    text = "".join(p.get("text", "") for p in parts)
    return parse_extraction(text, graph)


# Public shapes live in views.py (pure, tested against contracts/).
