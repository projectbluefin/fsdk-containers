# pappl-retrofit pin and fork hazards

## Moving the pin

`elements/printing/pappl-retrofit.bst` tracks a reviewed master commit rather
than a release when post-release fixes are needed. Review upstream changes,
including configure and install rules, before moving its ref; upstream's PPD
upload and form regression tests exercise the web fixes.

Renovate does not move this ref (it has no `# renovate:` comment), so upstream
fixes arrive only by a manual bump.

## Print jobs that hang at "processing"

Print filters run in `fork()`ed children of the multithreaded printer
application, without `exec()`. A child that takes a lock another thread held at
the fork waits forever, and the job stays at "processing". Two parts of this are
fixed here:

- pappl-retrofit from `76ec6aa` relays child log messages through a pipe instead
  of calling PAPPL.
- `patches/printing/libcupsfilters/avoid-global-option-lock-after-fork.patch`
  avoids the libcups string-pool lock in `cfFilterExternal()`.

Other libcups calls in children can still block; see
OpenPrinting/pappl-retrofit#35.

That pappl-retrofit version also relies on `cfFilterChain()` closing its input
and output descriptors, so recheck that when libcupsfilters moves.
