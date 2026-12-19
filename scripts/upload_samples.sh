#!/usr/bin/env bash
# Upload the three sample clips to s3://<bucket>/samples/ (see samples/README.md).
set -euo pipefail
STACK="${1:-snowbound}"
REGION="${AWS_REGION:-ap-south-1}"
cd "$(dirname "$0")/.."
BUCKET=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
for f in naggar_cleared.mp3 jcb03_broken.mp3 unclear.mp3; do
  [ -f "samples/$f" ] || { echo "missing samples/$f"; exit 1; }
  aws s3 cp --region "$REGION" "samples/$f" "s3://$BUCKET/samples/$f" --content-type audio/mpeg
done
echo "uploaded to s3://$BUCKET/samples/"
