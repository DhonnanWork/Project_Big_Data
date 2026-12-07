#!/usr/bin/env bash
# Run the pipeline stages by hand, against the warehouse containers exposed on
# host ports. Handy while iterating; the DAG does the same thing on a schedule.
set -euo pipefail
cd "$(dirname "$0")/.."

export RUN_MODE=host
export BRONZE_HOST=localhost BRONZE_PORT=5001
export SILVER_HOST=localhost SILVER_PORT=5002
export GOLD_HOST=localhost   GOLD_PORT=5003
export PYTHONPATH=include
export TVONE_RUN_ID="${TVONE_RUN_ID:-manual_$(date +%Y%m%d_%H%M%S)}"

for stage in crawl bronze silver entities quotes gold validate; do
    echo "== $stage =="
    python3 -m tasks "$stage"
done
