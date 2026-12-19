"""EventBridge (Transcribe job COMPLETED/FAILED) -> extraction (rules, or Bedrock) -> EVENT# or NOTE#."""

from __future__ import annotations

import logging

from botocore.exceptions import BotoCoreError, ClientError

from snowbound_core import aws, ids
from snowbound_core.graph import load_default_graph
from snowbound_core.state import apply_crew_update

log = logging.getLogger()
log.setLevel(logging.INFO)

NOTE_TEXT = {
    "NO_CHANGE": "Crew note understood, but it does not change the road state.",
    "UNCLEAR": "Could not tell which road or machine the crew meant. Please call the crew.",
    "FAILED": "Transcription failed. Please call the crew.",
    "AI_FAILED": "Could not read the voice note right now (service busy or timed out). Please call the crew or send it again.",
}


def handler(event, context):
    detail = event.get("detail") or {}
    job = detail.get("TranscriptionJobName", "")
    status = detail.get("TranscriptionJobStatus")
    try:
        sid, event_id = ids.parse_job_name(job)
    except ValueError:
        log.warning("ignoring job %s", job)
        return {"skipped": "not ours"}

    if aws.already_processed(sid, event_id):
        return {"skipped": "duplicate"}
    state = aws.get_state(sid)
    if state is None:
        return {"skipped": "session expired"}
    if ids.event_epoch_ms(event_id) < int(state.get("lastResetAt", 0)):
        aws.remove_pending_job(sid, event_id)
        return {"skipped": "older than reset"}

    if status != "COMPLETED":
        aws.put_note(sid, "FAILED", NOTE_TEXT["FAILED"], event_id=event_id)
        aws.remove_pending_job(sid, event_id)
        return {"note": "FAILED"}

    try:
        transcript = aws.read_transcript(sid, event_id)
        update = aws.extract_update(transcript) if transcript else None
    except (ClientError, BotoCoreError):
        # S3 or Bedrock throttle/timeout, or a missing transcript: tell the UI now instead of
        # leaving "transcribing" on screen until the pending job ages out. The NOTE
        # also marks the event as processed, so EventBridge retries stop here.
        log.exception("could not read or extract %s", job)
        aws.put_note(sid, "FAILED", NOTE_TEXT["AI_FAILED"], event_id=event_id)
        aws.remove_pending_job(sid, event_id)
        return {"note": "FAILED"}
    if update is None:
        aws.put_note(sid, "UNCLEAR", NOTE_TEXT["UNCLEAR"], event_id=event_id, transcriptHi=transcript[:500])
        aws.remove_pending_job(sid, event_id)
        return {"note": "UNCLEAR"}

    graph = load_default_graph()
    for _attempt in range(3):  # optimistic lock on STATE.updatedAt
        new_state, note_kind = apply_crew_update(graph, state, update)
        if new_state is None:
            aws.put_note(sid, note_kind, NOTE_TEXT[note_kind], event_id=event_id, transcriptHi=transcript[:500])
            aws.remove_pending_job(sid, event_id)
            return {"note": note_kind}
        result = aws.record_crew_event(sid, event_id, state, new_state, {**update, "transcript": transcript[:500]})
        if result in ("OK", "DUPLICATE"):
            return {"event": result}
        state = aws.get_state(sid)
        if state is None:
            return {"skipped": "session expired"}
    raise RuntimeError("state kept changing; EventBridge will retry")
