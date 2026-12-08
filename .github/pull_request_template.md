## What does this change?

<!-- One sentence. Name the image, element or catalog entry it touches. -->

## Why?

<!-- Link the issue: "Closes #NNN" or "Refs #NNN". -->
Closes #

## Verification

<!-- Tick only what you ran. If you could not run something, say so. -->
- [ ] `just validate` passes (the element graph resolves)
- [ ] `just build` and `just verify` pass for the affected image: <name>
- [ ] `just catalog-check` passes (generated elements and unit tests)
- [ ] `just skill-catalog-check` passes (if `docs/skills/` changed)
- [ ] Docs, CI or tests only, so no image rebuild is needed (say why)

## Checklist

- [ ] PR title follows Conventional Commits (`fix:`, `feat:`, `chore:`, `docs:`, `ci:`)
- [ ] A `docs/skills/` file is updated if this PR taught something a future contributor needs
