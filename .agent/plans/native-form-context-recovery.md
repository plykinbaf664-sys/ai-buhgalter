# Recover the platform's lost form context before posting

## Evidence / scope
Latest confirmed Invoice draft is unchanged; native posting response HTTP failure
contains platform reason -5, outer Unrecoverable error on POST /e1cib/logForm and
inner data/core Exception with exact text "Custom object is lost on server.".
This is not a business validation message or an unacknowledged transport timeout.
Existing recognizer only handles SeanceContextException and therefore retained
the post claim, blocking recovery of a definitively unexecuted form command.

## Security / implementation
Recognize only the observed structured platform envelope/exact reason/inner type/
exact message, never arbitrary text, HTTP 200 business refusals or transport loss.
Use the existing reject_native_post_before_application path and fresh context /
schema / supplier / exact source revalidation. Keep uncertain mutations blocked.
Record bound private post-response receipts (document kind/ref/status/body hash)
for future diagnosis; they do not themselves grant mutation permission.
No schema, financial defaults, payload or customer identity changes. Same ENV
dedicated account, TLS, trusted origin and journal. No business records enter AI/Git.

## Recovery / rollout
For the existing legacy claim, validate exact unchanged live draft plus original
frozen payload and persisted platform rejection evidence; audit evidence hash and
invoke existing rejection method, without manual SQL or new Invoice. Run normal
journal-backed completion through posted Invoice, linked TaxInvoice, native PDF,
delivery acknowledgement. Deploy atomically with automatic startup replay paused
for this rollout; preserve journal/ENV. Roll back code only, never financial state.

## Progress
- [x] Inspected real response and durable state.
- [x] 56 Linux UI/production tests passed. Legacy claim reconciled through existing
  proof-based rejection transaction after exact unchanged source validation.
  Same Invoice posted, linked TaxInvoice posted, native PDF and Telegram delivery
  acknowledged at 2026-11-13 09:11 UTC. No replacement Invoice or accounting change.
- [x] Deployed `20261113-form-context`; service and local/public health OK.
  Final journal audit after restart confirms posted source, posted tax, cached PDF,
  delivery=delivered. Temporary no-replay override removed without another restart;
  financial journal/ENV preserved. Evidence is in VERIFICATION.

## Result
The platform's exact lost-object refusal is now recovered in the shared native
mutation path, with unchanged-source checks before a fresh dispatch. Unknown
outcomes remain blocked. Current operation completed through native PDF and API-
acknowledged Telegram delivery without replacing or editing the confirmed Invoice.
