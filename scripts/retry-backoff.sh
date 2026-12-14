#!/usr/bin/env bash
# Run a command, retrying with backoff so a short registry or Sigstore outage
# (ghcr.io EOF on login/push, Rekor 5xx on cosign sign) does not fail the build.
# Usage: retry-backoff.sh <command> [args...]
# RETRY_DELAYS overrides the sleeps between attempts (default: 5 attempts).
set -uo pipefail
read -r -a delays <<< "${RETRY_DELAYS:-15 30 60 120}"
attempt=1
total=$(( ${#delays[@]} + 1 ))
until "$@"; do
  rc=$?
  if [ "${attempt}" -ge "${total}" ]; then
    echo "::error::command failed after ${total} attempts: $1" >&2
    exit "${rc}"
  fi
  delay="${delays[$((attempt - 1))]}"
  echo "::warning::attempt ${attempt}/${total} failed (exit ${rc}); retrying in ${delay}s" >&2
  sleep "${delay}"
  attempt=$((attempt + 1))
done
