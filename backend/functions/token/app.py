"""Step Functions WaitForDecision task: store the task token on the PENDING plan."""

from __future__ import annotations

from snowbound_core import aws, ids


def handler(event, context):
    sid = event["sessionId"]
    plan_id = event["planId"]
    if not ids.valid_session(sid) or not ids.valid_plan_id(plan_id):
        raise ValueError("bad ids")
    stored = aws.store_task_token(sid, plan_id, event["taskToken"], event["executionArn"])
    # If the plan is no longer PENDING (superseded or reset) the execution is being
    # stopped by whoever changed it; nothing else to do here.
    return {"stored": stored}
