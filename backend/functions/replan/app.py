"""DynamoDB Stream (INSERT of EVENT#..., filtered in the template) -> new plan + approval workflow."""

from __future__ import annotations

import logging

from snowbound_core import aws, ids

log = logging.getLogger()
log.setLevel(logging.INFO)


def handler(event, context):
    results = []
    for record in event.get("Records", []):
        keys = record.get("dynamodb", {}).get("Keys", {})
        pk = keys.get("PK", {}).get("S", "")
        sk = keys.get("SK", {}).get("S", "")
        if not pk.startswith("SESSION#") or not sk.startswith("EVENT#"):
            continue
        sid = pk.split("#", 1)[1]
        event_id = sk.split("#", 1)[1]
        if not ids.valid_session(sid) or not ids.valid_event_id(event_id):
            log.warning("bad keys %s %s", pk, sk)
            continue
        plan = aws.plan_and_start(sid, ids.plan_id_for_event(event_id), trigger="EVENT", trigger_event_id=event_id)
        results.append({"planId": ids.plan_id_for_event(event_id), "created": plan is not None})
    return {"results": results}
