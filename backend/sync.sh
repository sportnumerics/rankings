#!/usr/bin/env bash

set -e

if [ -z "$1" ]; then
    echo "Usage: $0 <year> [<source>] [<target>]"
    exit 1
fi

year=${1}
source=${2:-prod}
target=${3:-dev}

target_url="s3://sportnumerics-rankings-bucket-$target/data"
aws s3 sync "s3://sportnumerics-rankings-bucket-$source/data/$year" "$target_url/$year"
python3 "$(dirname "$0")/lib/sync/season_manifest.py" "$target_url"