# Reliable catalogue preview retry and bounded draft recovery

## Evidence / goal
Live GET: eight valid posted company invoices, descending dates, one same-date
GUID pair not lexically descending. _history_rows incorrectly assumes native GUID
order equals Python string order. Also builder input captures /retry as search.
Validate scope/status/date/unique IDs, then sort equal-date rows locally. Dispatch
slash commands before catalogue search and retry the preserved composition.

## State / security / deployment
Persist unconfirmed builders only, as typed private atomic checkpoints beside the
operation journal (0700 directory/0600 files, one worker, bounded size, one-hour
wall-clock TTL). Restore selections and input step with fresh menu token and no
confirmation. Successful preview/cancel deletes checkpoint. Existing financial
journal/snapshots/claims are unchanged. Data never enters AI or Git; no financial
write from /retry in the builder. Existing ENV/TLS/account and metadata gates.
GET-only validate actual reported two-service preview; no Invoice/PDF creation.
Seed the user's exact quoted composition before restart, preserving company/date/
amounts. Roll back code only; retain checkpoints/journal. No new provider field.

## Verification
History ties/native ordering, duplicate/wrong-company/date/status guards; /retry
after preparation failure and during price/quantity; unknown commands never search;
checkpoint isolation/expiry/restart/no confirmation. Focused/full Linux tests,
real GET-only preparation, atomic release cutover and public health. New menus
invalidate old callbacks. No confirmation or financial mutation is inferred.

## Progress
- [x] Reproduced actual failure using GET-only probe.
- [x] Full Linux suite: 895 passed/four unchanged baseline failures. Final focused
  checkpoint/retry run: three passed. Real GET-only two-service preview succeeds
  with review and net 5800/VAT 290/total 6090 AED; no financial writes.
- [x] Deployed `20261113-builder-retry`, private checkpoint restored for owner
  with fresh token (startup builder_restore event), service/local/public health OK.
  Automatic confirmed-operation replay suppressed during rollout; temporary
  override removed without a second restart. Financial journal/ENV preserved.

## Result
Native GUID ties no longer trigger false history-scope errors; scope, date order,
status and duplicate protections remain. Commands never become catalogue search.
Failed composition retries use the original explicit rows/amounts, including after
restart; restored input cannot authorize writes. User's quoted composition was
preserved for /retry. External 1C unavailability is still possible; retry now has
a real, tested path rather than searching the command or discarding input.
