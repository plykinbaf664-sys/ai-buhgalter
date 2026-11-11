# Native session cleanup and confirmed-operation recovery

## Evidence and goal
Latest confirmed production operation created exactly one Invoice draft; no post
dispatch claim or TaxInvoice exists. Native traces show dropped sessions. After
the final opening timeout, the service retained Chromium processes. Code opens
the document before action-level try/finally; final errors/cancellation leak that
context. Close on every failed/cancelled navigation and recognize session loss
during startup promptly, using the existing bounded navigation-only retry.

## Security / API / side effects
Existing ENV integration identity, TLS, schema pin, supplier/financial checks and
operation digest remain unchanged. No new entity/field/AI context. Native login
and opening read navigation use the existing trusted FirstBit origin. Financial
mutation remains only the already-confirmed frozen operation, through current
dispatch claims and readback: post existing Invoice, generate/post its TaxInvoice,
native PDF and previously requested Telegram delivery. No second Invoice or new
confirmation is manufactured. No journal claim is deleted/reset manually.
Unknown outcomes still reconcile; only proved session-layer rejection releases a
dispatch claim through the existing mechanism. Private diagnostics stay ignored.

## Verification / rollout
Synthetic final-open failure and cancellation cleanup; session failure versus
invalid login classification; existing native dispatch and production recovery
tests. Stage Linux release, full suite, switch/restart invoice service only with
unchanged ENV/journal. Existing startup recovery may continue the confirmed
operation. Observe actual post/TaxInvoice/PDF/delivery states, do not infer them.
Rollback release if startup fails; never roll back financial state or journal.

## Progress
- [x] Read-only journal/OData/isolated native navigation diagnosis.
- [x] Implementation; Linux targeted 43 passed, full 877 passed/four baseline failures.
- [x] Deployed `20261111-native-open-cleanup`; service active. Startup recovery
  attempted the original confirmed draft, with no post dispatch. Later native
  navigation/reference/control checks passed, including a session reconnect.
- [x] User requested no further PDF tests. Financial continuation and delivery
  remain unverified and are left for the user's existing-operation `/retry`.

## Result
Failed/cancelled navigation no longer retains Chromium. Session loss is detected
during startup and the existing navigation-only retry reconnects successfully.
Provider sessions still fail intermittently; no financial success is inferred
from navigation. The original operation remains recoverable, without a second
Invoice or manually changed journal claims. Detailed evidence: VERIFICATION.
