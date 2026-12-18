#!/usr/bin/env bash
# Copy the graph into the frontend and write config.js from the stack outputs.
# Then zip frontend/ and drag it into Amplify Hosting (manual deploy), or connect the repo.
set -euo pipefail
STACK="${1:-snowbound}"
REGION="${AWS_REGION:-ap-south-1}"
cd "$(dirname "$0")/.."
cp snowbound_core/data/kullu_valley_graph.json frontend/graph.json
API=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
printf 'window.SNOWBOUND_CONFIG = { apiUrl: "%s" };\n' "$API" > frontend/config.js
echo "frontend ready: API $API"
