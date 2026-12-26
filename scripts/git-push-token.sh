#!/usr/bin/env bash
# Push HEAD to a GitHub branch using a short-lived token in an HTTP
# extraheader (never embedded in the URL, and base64-masked in CI logs).
#
# Usage: GH_TOKEN=... scripts/git-push-token.sh <owner/repo> <branch> [--force]
set -euo pipefail

if (( $# < 2 || $# > 3 )); then
  echo "Usage: GH_TOKEN=... $0 <owner/repo> <branch> [--force]" >&2
  exit 2
fi

REPOSITORY="$1"
BRANCH="$2"
FORCE_FLAG=()
if (( $# == 3 )); then
  if [[ "$3" != "--force" ]]; then
    echo "ERROR: unexpected third argument '$3' (expected --force)" >&2
    exit 2
  fi
  FORCE_FLAG=(--force)
fi

if [[ -z "${GH_TOKEN:-}" ]]; then
  echo "ERROR: GH_TOKEN must be set" >&2
  exit 2
fi

# `base64 -w0` keeps GNU base64's 76-column wrap from splitting the header,
# and `::add-mask::` registers the base64 blob (GitHub masks the raw token,
# not its encoding) in case git ever prints resolved config.
BASIC="$(printf 'x-access-token:%s' "${GH_TOKEN}" | base64 -w0)"
echo "::add-mask::${BASIC}"
git -c http.https://github.com/.extraheader="AUTHORIZATION: basic ${BASIC}" \
  push ${FORCE_FLAG[@]+"${FORCE_FLAG[@]}"} "https://github.com/${REPOSITORY}.git" "HEAD:refs/heads/${BRANCH}"
