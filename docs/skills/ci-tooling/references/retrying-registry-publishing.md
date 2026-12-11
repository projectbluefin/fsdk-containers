# Retrying transient registry publishing failures

Detail referenced from [`../SKILL.md`](../SKILL.md). Read the skill first.

For shared printing image publication, wrap registry logins, pushes, digest
copies, multi-architecture index creation, and `cosign sign`/`cosign verify`
calls with `scripts/retry-backoff.sh`. Cosign's built-in HTTP client only
retries once before giving up, which does not survive a brief Sigstore Rekor
500 outage; wrapping keyless signing externally lets each retry mint a fresh
OIDC token and ephemeral keypair. Run each login through `sh -c` so its password
pipeline is retried as one command. Keep the helper directly around each
operation so a retry repeats only that operation. Workflow tests should assert
that each publishing operation uses the helper. Tests that execute workflow
snippets from a temporary directory need a passthrough helper at the expected
relative path, or the command fails before reaching the mocked registry tool.
