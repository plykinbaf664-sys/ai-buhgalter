# Separate native browser action and API time budgets

## Evidence / goal
Latest operation has a posted Invoice, tax generation_started, no generate_tax
dispatch claim. Logs show outer 90-second cancellation of native navigation before
dispatch. Browser navigation has two bounded reconnect attempts plus login/form
validation and action acknowledgement; its legitimate budget exceeds 90 seconds.
Give native post/generate/tax-post a separate 300-second total budget, keeping
read/resolve/create at their existing limits and PDF at its existing 300 seconds.

## Safety / verification / rollout
No retry policy, schema pin, payload, financial default or journal claim changes.
Existing dispatch gates still prohibit resending an uncertain mutation. Confirmed
latest operation resumes after GET reconciliation; no new Invoice. Same account,
ENV/TLS, trusted-origin native endpoints; no new metadata/AI data. Test delayed
native actions with short read budgets, then actual generation/PDF/delivery.
Stage and switch single-worker service, preserve ENV/journal, roll back code only.

## Progress
- [x] Identified real cancellation with no TaxInvoice command dispatched.
- [x] Separate action budget implemented; 18 production-adapter tests passed.
- [x] Same Invoice/operation continued; TaxInvoice posted and PDF cached. Telegram
  send then timed out at the independent 10-second client timeout; delivery state
  is sending/uncertain, not acknowledged. Asked user whether PDF arrived before
  any resend. Added document-specific HTTP timeout 120/deadline 150, keeping text
  budgets unchanged; two upload/uncertain-send tests passed (no automatic resend).
- [x] Same operation completed to posted TaxInvoice and native PDF. User explicitly
  confirmed PDF receipt; private fsynced human acknowledgement recorded, existing
  sending delivery transitioned to delivered without resending or financial calls.
- [x] Deployed `20261111-native-budget`; local/public health OK, service active.
  Temporary no-startup-replay override removed after launch without another restart.
  ENV/journal preserved; original Invoice and operation identity unchanged.

## Result
Two independent premature timeouts fixed: native browser actions (300 seconds)
and Telegram document upload (120 seconds, overall 150). Read/text budgets stay
short, mutation claims and uncertain-delivery protections remain. Actual full
operation completed, user receipt confirmed. Tests: 18 adapter, two delivery.
