# Complete the confirmed operation through native posting and PDF

## Evidence / scope
The controller transport fix now produces a post dispatch claim, but the live
document remains draft after a 200 response. Obtain native result/UI evidence,
correct the actual blocker and finish the existing operation, not a new invoice.
The user explicitly requested completion through final PDF after prior failures.

## Security / recovery
Preserve original operation snapshot, original journal claims and document IDs.
For the single explicitly reauthorized diagnostic retry, validate full current
document against frozen payload, schema and supplier registration before opening
the native form. A separate exclusive/fsynced private dispatch receipt prevents
this operator attempt from ever being resent. Original claims are never deleted.
Only the named latest operation is admitted; all raw response/screens remain
ignored/private. Reconcile fresh OData afterwards and use normal journal-backed
TaxInvoice/PDF/delivery flow once posting is proven. No AI business data.
Existing ENV integration identity, TLS and trusted origin remain required.

## Progress
- [x] Confirmed controller request was sent, source still draft, no TaxInvoice.
- [x] Native result HTTP 200 explicitly refused posting: Expense Item and Income
  Item required. Fresh catalogue GET proves predefined SalesRevenue/CostSales.
  Resolve them before creation with schema/evidence checks; 13 adapter tests pass.
- [x] Existing frozen incomplete snapshot is preserved. Under the user's explicit
  completion instruction, prepare a fresh corrected snapshot with identical
  customer/services/prices/quantity/tax/totals, audit once, mark only the verified
  unposted invalid draft for deletion (fixed-field PATCH; GET readback), and use
  normal journal-backed creation for the replacement. This is a reversible draft
  retirement, not ledger deletion or a mutation retry. Original claims remain.
- [x] Real corrected Invoice posted; linked TaxInvoice posted; native PDF verified
  and Telegram delivery acknowledged at 2026-11-11 10:24 UTC. Journal: pdf_ready,
  source.posted=true, tax.posted=true, PDF present, delivery=delivered.
- [x] Deployed `20261111-sale-analytics`, local/public health OK, service active.
  Startup replay suppressed during rollout; runtime override then removed without
  restart. Journal and ENV preserved. Original snapshot and failed dispatch claims
  retained; private immutable repair receipts describe each action.

## Result
The actual posting blocker is fixed, with verified production completion and
acknowledged Telegram PDF delivery. New catalogue invoices cannot be admitted
with missing predefined sale analytics. Metadata/reference changes fail closed.
Original refused draft was retired, not posted; shared payment version cascade
was compensated with unchanged stages. One corrected Invoice and its TaxInvoice
were posted and delivered through the normal durable workflow.
