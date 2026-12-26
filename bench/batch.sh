#!/usr/bin/env bash
# Interleaved before/after runs, strictly one at a time: parallel runs would fight for the CPU and ruin latency.
# usage: bench/batch.sh ROUNDS [run.py flags, e.g. --cloud --model openai/gpt-oss-20b]
set -eu
cd "$(dirname "$0")/.."
rounds=$1; shift
grep -q '^SENTRY_DSN=.' ~/.config/sentry/credentials.env 2>/dev/null || { echo "No SENTRY_DSN in ~/.config/sentry/credentials.env"; exit 1; }
for r in $(seq "$rounds"); do for q in ${QUESTIONS:-q1 q2 q3 q4 q5 q6 q7 q8 q9 q10 q11 q12}; do
  arms=${ARMS:-before after}; (( r % 2 )) || arms=$(tac -s" " <<<"$arms " | tr "\n" " ")
  for arm in $arms; do python3 bench/run.py $arm $q "$@" | grep '"kind"' || true; done
done; done
