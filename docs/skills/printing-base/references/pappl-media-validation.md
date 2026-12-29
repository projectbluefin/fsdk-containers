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
- An unsupported tray or type is ignored the same way, so a valid size in that
  `media-col` is lost too and the job prints on the default size. v1.4.13 kept
  the size.
- `media-size-name` is checked before `media-size`, because the importer prefers
  the name. Upstream checks only `media-size` when both are present, so a valid
  size with an unknown name still crashes it.
- `job-impressions` is accepted in the operation group as well as the job group.
  RFC 8011 and CUPS put it in the operation group, which upstream refuses.
- Ignoring an out-of-range `orientation-requested` deletes every copy in the
  request, not only the first. Otherwise an unchecked duplicate reaches
  `pappl/job-process.c`, which indexes its 5-entry `orientations[]` array
  directly with `orientation_requested - IPP_ORIENT_PORTRAIT`.

## When moving the pin

A release that contains `48463f7` is not enough to drop the patch. Check
`valid_job_attributes()`, `valid_media_size()` and `valid_media_col()` in the new
tag for each point above, and keep a reduced patch for whatever is still missing.

Test with a running `testsuite/testpappl`, not only a compile: send a Print-Job
with a small PWG raster page, since the crash happens when the job starts. It
builds with only CUPS, Avahi and GnuTLS (`--disable-libjpeg --disable-libpng
--disable-libusb`).
