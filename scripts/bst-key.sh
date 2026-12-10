#!/usr/bin/env bash
# Print a BuildStream element's full cache key for the host architecture.
#
# `bst show` loads the project's junctions, so a fresh runner has to fetch them
# from the network, and a git fetch failure is not covered by
# `bst --network-retries`: BuildStream's git plugin raises it without
# temporary=True (docs/skills/printing-base.md). Retry the whole `show` here,
# and pass bst's own output through on failure -- an empty key must fail the
# caller, never look like a resolved one.
#
# stdout and stderr are captured separately: only stdout can carry the key, so
# a warning bst writes to stderr after it cannot hide a resolved key.
#
# Usage: bst-key.sh <element>
# BST_KEY_RETRY_DELAYS overrides the sleeps between attempts (default "15 30",
# i.e. three attempts).
set -euo pipefail

element="${1:?usage: bst-key.sh <element>}"
cd "$(dirname "$0")/.."

read -r -a delays <<< "${BST_KEY_RETRY_DELAYS:-15 30}"
attempts=$(( ${#delays[@]} + 1 ))
stdout_log="$(mktemp)"
stderr_log="$(mktemp)"
trap 'rm -f "${stdout_log}" "${stderr_log}"' EXIT

for (( attempt = 1; attempt <= attempts; attempt++ )); do
    if just bst show --deps none --format '%{full-key}' "${element}" \
        >"${stdout_log}" 2>"${stderr_log}"; then
        key="$(sed 's/\x1b\[[0-9;]*m//g' "${stdout_log}" | tail -n 1)"
        if [[ "${key}" =~ ^[0-9a-f]{64}$ ]]; then
            printf '%s\n' "${key}"
            exit 0
        fi
        echo "WARN: bst show for ${element} printed no full key (attempt ${attempt}/${attempts}):" >&2
    else
        echo "WARN: bst show for ${element} failed (attempt ${attempt}/${attempts}):" >&2
    fi
    sed 's/\x1b\[[0-9;]*m//g; s/^/  /' "${stdout_log}" >&2
    sed 's/\x1b\[[0-9;]*m//g; s/^/  /' "${stderr_log}" >&2
    if [[ "${attempt}" -lt "${attempts}" ]]; then
        sleep "${delays[$((attempt - 1))]}"
    fi
done

echo "ERROR: ${element} has no full key after ${attempts} attempts" >&2
exit 1
