#!/usr/bin/env bash
# Upload the three recorded sample clips to s3://<bucket>/samples/ (see samples/README.md).
set -euo pipefail
STACK="${1:-snowbound}"
REGION="${AWS_REGION:-ap-south-1}"
cd "$(dirname "$0")/.."
BUCKET=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
for f in naggar_cleared.webm jcb03_broken.webm unclear.webm; do
  [ -f "samples/$f" ] || { echo "missing samples/$f"; exit 1; }
  aws s3 cp --region "$REGION" "samples/$f" "s3://$BUCKET/samples/$f" --content-type audio/webm
done
echo "uploaded to s3://$BUCKET/samples/"
