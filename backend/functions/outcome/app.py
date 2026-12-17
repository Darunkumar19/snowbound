"""Step Functions Apply / Reject / Escalate states."""

from __future__ import annotations

from snowbound_core import aws, ids


def handler(event, context):
    sid = event["sessionId"]
    plan_id = event["planId"]
    action = event["action"]
    if not ids.valid_session(sid) or not ids.valid_plan_id(plan_id):
        raise ValueError("bad ids")
    return {"status": aws.plan_outcome(sid, plan_id, action)}
