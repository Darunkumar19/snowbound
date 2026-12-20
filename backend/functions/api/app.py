"""HTTP API: one Lambda, routed by routeKey (plan section 8)."""

from __future__ import annotations

import base64
import json
import logging

from snowbound_core import aws, ids
from snowbound_core.benchmark import load_published_results
from snowbound_core.extraction import match_update
from snowbound_core.graph import load_default_graph
from snowbound_core.simulator import simulate
from snowbound_core.state import apply_crew_update, demo_storm, pending_voice_jobs
from snowbound_core.views import public_plan, state_view

log = logging.getLogger()
log.setLevel(logging.INFO)

# Synthetic clips made with Amazon Polly (hi-IN, Kajal) by scripts/make_polly_samples.sh;
# replace them with team recordings when those exist. The extension sets Transcribe's MediaFormat.
SAMPLES = {
    "cleared": "samples/naggar_cleared.mp3",
    "broken": "samples/jcb03_broken.mp3",
    "unclear": "samples/unclear.mp3",
}
# What those clips say (the Hindi in scripts/make_polly_samples.sh). The sample buttons send this
# text to /voice-text, so they work without Transcribe.
SAMPLE_TEXT = {
    "cleared": "नग्गर लिंक रोड खुल गई है, गाड़ियां जा सकती हैं।",
    "broken": "जेसीबी तीन खराब हो गई है, हाइड्रोलिक लीक है।",
    "unclear": "हां भाई, ऊपर वाली रोड पे काम चल रहा है।",
}
TEXT_SOURCES = ("browser", "typed", "sample")
MAX_NOTE_CHARS = 500


def respond(status: int, body: object) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def _header(event: dict, name: str):
    return (event.get("headers") or {}).get(name)


def _body(event: dict) -> dict:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except RecursionError:
        raise ValueError("body is nested too deeply") from None
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    return data


def _state(sid: str, event: dict) -> dict:
    """The session's state; a new session counts against the caller's daily session cap."""
    return aws.get_or_create_state(sid, aws.client_key(_source_ip(event)))


def _save_timeout(event: dict, sid: str) -> None:
    value = _header(event, "x-demo-timeout")
    if value is not None:
        aws.set_approval_timeout(sid, value)


# ------------------------------------------------------------------ routes


def get_state(sid: str, event: dict) -> dict:
    state = _state(sid, event)
    now = aws.now_ms()
    plans = aws.latest_items(sid, "PLAN#", limit=1)
    notes = aws.latest_items(sid, "NOTE#", limit=5)
    events = aws.latest_items(sid, "EVENT#", limit=5)
    current = aws.get_plan(sid, state["currentPlanId"]) if state.get("currentPlanId") else (plans[0] if plans else None)
    body = state_view(load_default_graph(), sid, state, now, current, notes, events, load_published_results())
    return respond(200, body)


def post_reset(sid: str, event: dict) -> dict:
    state = aws.reset_session(sid)
    return respond(200, {"ok": True, "stormSeed": state["stormSeed"]})


def post_replay(sid: str, event: dict) -> dict:
    """Simulated replay of the demo storm, A vs B vs C, on a simulated clock."""
    graph = load_default_graph()
    storm = demo_storm(graph)
    out = {}
    for engine in ("A", "B", "C"):
        r = simulate(graph, storm, engine)
        out[engine] = {
            "personHoursCutOff": None if r.stalled else round(r.person_hours, 1),
            "hoursToAccessRestored": None if r.stalled else round(r.hours_to_restored, 2),
            "stalled": r.stalled,
            "frames": [f.to_dict() for f in r.frames],
        }
    return respond(200, {"stormSeed": storm.seed, "simulated": True, "engines": out})


def post_plans(sid: str, event: dict) -> dict:
    _state(sid, event)
    _save_timeout(event, sid)
    plan = aws.plan_and_start(sid, ids.manual_plan_id(), trigger="MANUAL")
    if plan is None:
        return respond(409, {"error": "could not create plan"})
    return respond(201, public_plan(plan))


def post_upload_url(sid: str, event: dict) -> dict:
    body = _body(event)
    raw_type = body.get("contentType")
    if not isinstance(raw_type, str):
        return respond(400, {"error": "contentType must be a string", "allowed": sorted(aws.MEDIA_FORMATS)})
    content_type = raw_type.split(";")[0].strip().lower()
    if content_type not in aws.MEDIA_FORMATS:
        return respond(400, {"error": "unsupported audio type", "allowed": sorted(aws.MEDIA_FORMATS)})
    _state(sid, event)
    return respond(200, aws.presigned_upload(sid, ids.new_event_id(), content_type))


def post_voice_update(sid: str, event: dict) -> dict:
    body = _body(event)
    state = _state(sid, event)
    _save_timeout(event, sid)
    if len(pending_voice_jobs(state, aws.now_ms())) >= aws.MAX_PENDING_VOICE_JOBS:
        return respond(429, {"error": "wait for the voice notes already being read"})
    sample = None
    if body.get("source") == "sample":
        name = body.get("sample")
        sample = SAMPLES.get(name) if isinstance(name, str) else None
        if sample is None:
            return respond(400, {"error": "unknown sample", "allowed": sorted(SAMPLES)})
        event_id = ids.new_event_id()
        key = aws.upload_key(sid, event_id, sample.rsplit(".", 1)[1])
    else:
        event_id = body.get("eventId")
        key = body.get("key")
        if not ids.valid_event_id(event_id) or not isinstance(key, str):
            return respond(400, {"error": "eventId and key are required"})
        if not key.startswith(f"uploads/{sid}/{event_id}."):
            return respond(400, {"error": "key does not belong to this session and event"})
        size = aws.upload_size(key)
        if size is None:
            return respond(404, {"error": "upload not found"})
        if size > aws.MAX_UPLOAD_BYTES:
            return respond(413, {"error": "audio too large"})
    if ids.event_epoch_ms(event_id) < int(state.get("lastResetAt", 0)):
        return respond(409, {"error": "upload is older than the last reset"})
    client = aws.client_key(_source_ip(event))
    if client and not aws.take_client_quota(client):
        return respond(429, {"error": "this network has sent today's voice notes for the demo; please try again tomorrow"})
    if not aws.take_voice_quota():
        if client:
            aws.refund_client_quota(client)
        return respond(429, {"error": "today's voice-note limit for this demo is used up; try again tomorrow"})

    def refund() -> None:  # no job started, so it does not count against today's limits
        aws.refund_voice_quota()
        if client:
            aws.refund_client_quota(client)

    if sample is not None:
        # Copied only after the quota checks, so a refused request leaves no object in the bucket.
        try:
            aws.copy_sample(sample, key)
        except aws.ClientError as exc:
            refund()
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                log.warning("sample clip %s not uploaded; run scripts/upload_samples.sh", sample)
                return respond(503, {"error": "This sample clip is not uploaded yet. Record or upload a voice note instead."})
            raise
    try:
        aws.start_transcription(sid, event_id, key)
    except aws.ClientError as exc:
        refund()
        if exc.response["Error"]["Code"] == "ConflictException":
            return respond(409, {"error": "this voice note is already being processed"})
        if exc.response["Error"]["Code"] == "SubscriptionRequiredException":
            # The AWS account is not on a plan that can use Transcribe (see docs/DEPLOY.md).
            log.warning("Transcribe needs a subscription on this account; voice notes are unavailable")
            return respond(503, {"error": "Voice notes are unavailable on this account right now. Use the crew-report buttons instead."})
        raise
    aws.add_pending_job(sid, event_id)
    return respond(202, {"eventId": event_id, "status": "TRANSCRIBING"})


def _source_ip(event: dict):
    return ((event.get("requestContext") or {}).get("http") or {}).get("sourceIp")


def post_voice_text(sid: str, event: dict) -> dict:
    """A crew note that is already text: read by the browser's own speech recognition, typed, or a sample.

    No audio upload and no Transcribe, so it works on any AWS plan. The same rule matcher as
    the Transcribe path reads it (never Bedrock here), and the same EVENT# or NOTE# is written,
    so the DynamoDB stream re-plans exactly as after a transcribed voice note.
    """
    body = _body(event)
    source = body.get("source")
    if source not in TEXT_SOURCES:
        return respond(400, {"error": "source must be one of " + ", ".join(TEXT_SOURCES)})
    if source == "sample":
        name = body.get("sample")
        text = SAMPLE_TEXT.get(name) if isinstance(name, str) else None
        if text is None:
            return respond(400, {"error": "unknown sample", "allowed": sorted(SAMPLE_TEXT)})
    else:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return respond(400, {"error": "text is required"})
        if len(text) > MAX_NOTE_CHARS:
            return respond(400, {"error": f"note is longer than {MAX_NOTE_CHARS} characters"})
        text = text.strip()
    state = _state(sid, event)
    _save_timeout(event, sid)
    client = aws.client_key(_source_ip(event))
    if client and not aws.take_client_quota(client):
        return respond(429, {"error": "this network has sent today's notes for the demo; please try again tomorrow"})
    event_id = ids.new_event_id()
    update = match_update(load_default_graph(), text)
    result = aws.apply_crew_note(sid, event_id, state, text, update, source=source)
    if "skipped" in result:
        if client:
            aws.refund_client_quota(client)  # nothing was recorded, so it does not count
        return respond(409, {"error": "session expired; reload the page"})
    return respond(202 if "event" in result else 200, {
        "eventId": event_id,
        "transcript": text,
        "update": update,
        "result": "EVENT" if "event" in result else result["note"],
    })


def post_hospital(sid: str, event: dict) -> dict:
    """The dispatcher marks a hospital closed (or open again). Villages that reach only closed
    hospitals count as cut off, and the stream re-plans as after a crew report."""
    body = _body(event)
    graph = load_default_graph()
    node = body.get("nodeId")
    closed = body.get("closed")
    if not isinstance(node, str) or node not in graph.nodes or not graph.nodes[node].is_hospital:
        return respond(400, {"error": "unknown hospital nodeId"})
    if not isinstance(closed, bool):
        return respond(400, {"error": "closed must be true or false"})
    update = {"status": "HOSPITAL_CLOSED" if closed else "HOSPITAL_OPEN", "node_id": node, "source": "dashboard"}
    event_id = ids.new_event_id()
    state = _state(sid, event)
    for _attempt in range(3):  # optimistic lock on STATE.updatedAt, as in post_crew_report
        new_state, _note = apply_crew_update(graph, state, update)
        if new_state is None:
            if closed and node not in state.get("closedHospitals", []):
                return respond(409, {"error": "this is the last open hospital; keep at least one open"})
            return respond(409, {"error": f"hospital is already {'closed' if closed else 'open'}"})
        result = aws.record_crew_event(sid, event_id, state, new_state, update)
        if result in ("OK", "DUPLICATE"):
            return respond(202, {"eventId": event_id, "nodeId": node, "closed": closed})
        state = _state(sid, event)
    return respond(409, {"error": "the state kept changing; please try again"})


def post_crew_report(sid: str, event: dict) -> dict:
    """A crew reports an assigned road cleared, from the dashboard instead of a voice note.

    Goes through the same EVENT# write as a voice note, so the DynamoDB stream starts a
    re-plan exactly as it does after Transcribe. Only a road with a machine ASSIGNED to it
    can be reported, so this cannot open a road nobody was sent to.
    """
    body = _body(event)
    road = body.get("roadId")
    if not isinstance(road, str) or road not in load_default_graph().edges:
        return respond(400, {"error": "unknown roadId"})
    graph = load_default_graph()
    event_id = ids.new_event_id()
    state = _state(sid, event)
    for _attempt in range(3):  # optimistic lock on STATE.updatedAt, as in the extract Lambda
        machine = next((m for m in state.get("machines", []) if m["status"] == "ASSIGNED" and m.get("edgeId") == road), None)
        if machine is None or road not in state.get("blockedEdges", []):
            return respond(409, {"error": "no machine is clearing this road right now"})
        update = {"status": "CLEARED", "road_id": road, "machine_id": machine["id"], "source": "dashboard"}
        new_state, _note = apply_crew_update(graph, state, update)
        result = aws.record_crew_event(sid, event_id, state, new_state, update)
        if result in ("OK", "DUPLICATE"):
            return respond(202, {"eventId": event_id, "roadId": road, "machineId": machine["id"]})
        state = _state(sid, event)
    return respond(409, {"error": "the road state kept changing; please try again"})


def post_decision(sid: str, event: dict) -> dict:
    plan_id = (event.get("pathParameters") or {}).get("id")
    if not ids.valid_plan_id(plan_id):
        return respond(400, {"error": "bad plan id"})
    body = _body(event)
    status, payload = aws.decide(sid, plan_id, str(body.get("decision", "")).upper())
    return respond(status, payload)


ROUTES = {
    "GET /state": get_state,
    "POST /session/reset": post_reset,
    "POST /replay/run": post_replay,
    "POST /plans": post_plans,
    "POST /upload-url": post_upload_url,
    "POST /voice-update": post_voice_update,
    "POST /plans/{id}/decision": post_decision,
    "POST /crew-report": post_crew_report,
    "POST /voice-text": post_voice_text,
    "POST /hospital": post_hospital,
}


# Routes that start a re-plan and a Step Functions execution, so each costs money on the live
# stack. They share one daily cap per caller (WRITES_PER_IP_PER_DAY). Voice routes have their own.
CAPPED_WRITES = {"POST /plans", "POST /hospital", "POST /crew-report"}


def handler(event, context):
    route = ROUTES.get(event.get("routeKey", ""))
    if route is None:
        return respond(404, {"error": "not found"})
    sid = _header(event, "x-session-id")
    if not ids.valid_session(sid):
        return respond(400, {"error": "x-session-id must be a lowercase UUID v4"})
    charged = None  # caller whose daily write cap this request used
    try:
        if event.get("routeKey") in CAPPED_WRITES:
            client = aws.client_key(_source_ip(event))
            if client and not aws.take_client_quota(client, "write"):
                return respond(429, {"error": "this network has used today's demo limit; please try again tomorrow"})
            charged = client
        resp = route(sid, event)
    except (ValueError, json.JSONDecodeError) as exc:
        resp = respond(400, {"error": str(exc)[:200]})
    except aws.SessionQuotaExceeded:
        resp = respond(429, {"error": "this network has opened today's demo sessions; please try again tomorrow"})
    except Exception:  # noqa: BLE001 - never leak internals to the browser
        log.exception("unhandled error on %s", event.get("routeKey"))
        return respond(500, {"error": "internal error"})
    if charged and 400 <= resp["statusCode"] < 500:
        # A refused request (bad input, nothing to clear, hospital already closed) started no
        # re-plan, so it must not use up the caller's daily cap.
        try:
            aws.refund_client_quota(charged, "write")
        except Exception:  # noqa: BLE001 - the answer is already decided; a lost refund only costs one slot
            log.exception("could not refund the write quota")
    return resp
