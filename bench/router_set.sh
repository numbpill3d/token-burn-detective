#!/usr/bin/env bash
# All 20 router questions in one process group, one at a time. Refuses to start if another run is active.
set -eu
cd "$(dirname "$0")/.."
exec 9>logs/bench.lock; flock -n 9 || { echo "another benchmark is running"; exit 1; }
ARMS=routed QUESTIONS="q1 q2 q3 q4 q5 q6 q7 q8 q9 q10 q11 q12 f1 f2 f3 f4 f5 f6 f7 f8" bench/batch.sh 1 --timeout 400 --log results/router2.jsonl
