#!/usr/bin/env bash
# Make the three sample crew notes with Amazon Polly (Hindi, voice Kajal) and upload them to
# s3://<bucket>/samples/. These are SYNTHETIC voices, not crew recordings: the dashboard and
# README say so. Replace them with team recordings when those exist (samples/README.md).
set -euo pipefail
STACK="${1:-snowbound}"
REGION="${AWS_REGION:-ap-south-1}"
cd "$(dirname "$0")/.."
BUCKET=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)

say() {  # file, Hindi text
  aws polly synthesize-speech --region "$REGION" --engine neural --voice-id Kajal \
    --language-code hi-IN --output-format mp3 --text "$2" "samples/$1" >/dev/null
  aws s3 cp --region "$REGION" "samples/$1" "s3://$BUCKET/samples/$1" --content-type audio/mpeg
}

say naggar_cleared.mp3 "नग्गर लिंक रोड खुल गई है, गाड़ियां जा सकती हैं।"
say jcb03_broken.mp3 "जेसीबी तीन खराब हो गई है, हाइड्रोलिक लीक है।"
say unclear.mp3 "हां भाई, ऊपर वाली रोड पे काम चल रहा है।"
echo "uploaded synthetic clips to s3://$BUCKET/samples/"
