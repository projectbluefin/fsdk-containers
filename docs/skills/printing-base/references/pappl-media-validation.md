# PAPPL media validation backport

`patches/printing/pappl/security-4-job-attribute-groups.patch` fixes
GHSA-p26g-8x48-74jq: a print request with an unknown paper size name crashes the
printer application, because `_papplMediaColImport()` dereferences the NULL that
`pwgMediaForPWG()` returns.

It carries upstream `48463f7` and `bcec0cf`, with these changes in
`pappl/printer-ipp.c`:

- A valid paper size no longer clears an earlier failure, such as a bad
  document format.
- An unsupported or unknown paper size is ignored, not refused, unless the
  client sent `ipp-attribute-fidelity=true`. v1.4.13 behaves this way.
- Ignoring deletes every `media` or `media-col` in the request. Deleting only
  the first would let an unchecked duplicate reach the job.
- `media-size-name` is checked before `media-size`, because the importer prefers
  the name. Upstream checks only `media-size` when both are present, so a valid
  size with an unknown name still crashes it.

## When moving the pin

A release that contains `48463f7` is not enough to drop the patch. Check
`valid_media_size()` and `valid_media_col()` in the new tag for each point above,
and keep a reduced patch for whatever is still missing.

Test with a running `testsuite/testpappl`, not only a compile: send a Print-Job
with a small PWG raster page, since the crash happens when the job starts. It
builds with only CUPS, Avahi and GnuTLS (`--disable-libjpeg --disable-libpng
--disable-libusb`).
