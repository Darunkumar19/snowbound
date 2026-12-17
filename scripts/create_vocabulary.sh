#!/usr/bin/env bash
# Optional: create the hi-IN custom vocabulary, wait until READY, then redeploy with
#   sam deploy --parameter-overrides VocabularyName=snowbound-hi
# The app works without it (Transcribe falls back to the base model).
# Day 1 check: confirm hi-IN custom vocabularies are supported in ap-south-1.
set -euo pipefail
NAME="${1:-snowbound-hi}"
REGION="${AWS_REGION:-ap-south-1}"
cd "$(dirname "$0")/.."

mapfile -t PHRASES < <(python scripts/vocab_phrases.py)
if [ "${#PHRASES[@]}" -eq 0 ]; then echo "no Devanagari aliases in the graph"; exit 1; fi
echo "creating vocabulary $NAME with ${#PHRASES[@]} phrases"

aws transcribe create-vocabulary --region "$REGION" --vocabulary-name "$NAME" \
  --language-code hi-IN --phrases "${PHRASES[@]}" >/dev/null \
  || aws transcribe update-vocabulary --region "$REGION" --vocabulary-name "$NAME" \
       --language-code hi-IN --phrases "${PHRASES[@]}" >/dev/null

for _ in $(seq 1 60); do
  STATE=$(aws transcribe get-vocabulary --region "$REGION" --vocabulary-name "$NAME" --query VocabularyState --output text)
  echo "state: $STATE"
  [ "$STATE" = "READY" ] && exit 0
  [ "$STATE" = "FAILED" ] && { aws transcribe get-vocabulary --region "$REGION" --vocabulary-name "$NAME" --query FailureReason --output text; exit 1; }
  sleep 10
done
echo "timed out waiting for READY"; exit 1
