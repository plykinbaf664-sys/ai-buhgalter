# Catalogue search and frequent services

## Goal / scope
Find a service among 300+ entries by text, small spelling errors or Russian
synonyms; show up to eight frequently invoiced services for the selected company.
Keep full paginated catalogue, explicit selection, price/quantity and confirmation.

## Design and security
Existing InvoiceCatalog gains optional frequent IDs. FirstBit uses its existing
bounded Document_InventoryExpense GET (last 30 posted customer/contract invoices,
existing consumed fields/schema) to count document occurrences. Missing history or
unavailable optional popularity data falls back to ordinary catalogue choices.
This never supplies prices/quantities/tax or gates service eligibility.
Search is local over the already fetched catalogue, with deterministic ranking;
no provider data enters AI and fuzzy results never choose identities automatically.
Existing dedicated ENV account/TLS, metadata gate and redacted logs remain.
No new external endpoints, credentials, financial mutations or permissions.

## Modules and verification
app/invoice_builder.py: search ranking and menu state; app/firstbit.py: optional
frequent choices; app/bot.py: home/all/search menus and scoped callbacks.
Test synonyms/typos/ranking, pagination, empty results, stale/out-of-view buttons,
price/quantity transitions and unchanged financial flow. Stage and run relevant
tests plus full suite; GET-only production catalogue check. No human Telegram or
real financial E2E claim without actual evidence.

## Deployment / recovery
Use isolated release and atomic current symlink, restart only invoice service.
Source root-owned/readable by service; preserve ENV and journal. Rollback to old
release if health fails. Unconfirmed process-local menus expire on restart;
confirmed operations retain existing journal reconciliation without blind retries.

## Progress
- [x] Implementation and regression tests (25 focused passes).
- [x] Staged full suite: 875 passed, four unchanged baseline failures. Real probe:
  311 catalogue entries, five frequent choices, substring/Russian/typo matching;
  seven GETs, no mutations or messages.
- [x] Deployed `20261111-catalog-search`; local health OK, deep public check READY,
  webhook matches, pending updates zero, writes=false. Evidence in VERIFICATION.

## Result
Fast company-specific choices and local search now lead into the existing
price/quantity/preview workflow. Full catalogue remains available. No new financial
actions; deployment preserves ENV and confirmed-operation journal. Commit contains
only the implementation, tests and owned documentation for this change.
