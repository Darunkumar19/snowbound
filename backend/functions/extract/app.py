"""EventBridge (Transcribe job COMPLETED/FAILED) -> extraction (rules, or Bedrock) -> EVENT# or NOTE#."""

from __future__ import annotations

import logging

from botocore.exceptions import BotoCoreError, ClientError

from snowbound_core import aws, ids

log = logging.getLogger()
log.setLevel(logging.INFO)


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
        aws.put_note(sid, "FAILED", aws.NOTE_TEXT["FAILED"], event_id=event_id)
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
        aws.put_note(sid, "FAILED", aws.NOTE_TEXT["AI_FAILED"], event_id=event_id)
        aws.remove_pending_job(sid, event_id)
        return {"note": "FAILED"}
    return aws.apply_crew_note(sid, event_id, state, transcript, update)  # a RuntimeError makes EventBridge retry
