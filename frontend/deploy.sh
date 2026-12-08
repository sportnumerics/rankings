#!/usr/bin/env bash

set -e

environment=${1:-dev}

export DATA_BUCKET="sportnumerics-rankings-bucket-$environment"
export GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo 'unknown')"
export BUILD_TIME="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

# Seed the manifest from existing data before the first frontend build/deploy.
python3 ../backend/lib/sync/season_manifest.py --bootstrap "s3://$DATA_BUCKET/${DATA_BUCKET_PREFIX:-data}"

npm install
npm run build

cp run.sh .next/standalone

terraform -chdir=infra/environments/$environment init -input=false

terraform -chdir=infra/environments/$environment apply -input=false -auto-approve

distribution_id=$(terraform -chdir=infra/environments/$environment output -raw cloudfront_distribution_id)

aws cloudfront create-invalidation \
    --distribution-id $distribution_id \
    --paths "/*"