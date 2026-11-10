# Catalogue services with explicit user prices

## Goal and evidence
The catalogue wizard currently calls the historical line resolver before applying
user amounts. Services absent from the last 30 invoices fail despite complete input.
Live GET on 2026-11-10 confirms Catalog_Items UnitOfMeasure_Key,
BusinessActivity_Key, VATRate_Key and InformationRegister_ItemsGLAccounts.
UnitOfMeasure navigation targets Catalog_UOMClassifier. No private values in Git.

## Scope and design
Carry an explicit catalogue pricing mode through command/draft/resolved command.
Build source-less lines from user price/quantity and verified 5% VAT profile.
Keep existing validated customer/header context; never match historical service
rows or use their financials. Resolve line GL accounts from the register, with
unambiguous specificity selection. Item provides UOM and business activity.
Empty optional expense/income analytics and linkage are explicit new-row values.
Bind fresh configuration/schema evidence into execution review and recheck before
creation. Preserve preview edits, confirmation, journal and native TaxInvoice/PDF.

## Security and API contract
Existing dedicated production account/ENV secrets/verified TLS remain required.
New GETs: Catalog_Items (identity/status/version/type/UOM/activity/VAT),
InformationRegister_ItemsGLAccounts (entity/item/type and four consumed GL keys).
Existing reference/catalog/header/registration GETs remain unchanged. New metadata
guard validates exact consumed field types/entity bindings/UOM navigation; drift
stops catalogue execution without relaxing the approved existing writer pin.
No provider records enter AI. Logs contain no raw business records or credentials.
Mutations remain existing confirmed Invoice POST and native post/TaxInvoice/PDF;
no production financial mutation is part of this diagnostic rollout.

## Failure/recovery and rollout
Missing user amounts: request them, never fill from history. Ambiguous/missing
configuration: preview/write blocker. Changed configuration: invalidate confirmation.
Uncertain mutation: journal reconciliation, never blind retry. Existing snapshots
retain their serialized defaults. Stage release, test, atomic symlink cutover and
service restart; rollback symlink/service, preserve operation journal and ENV.
Stop/disable via systemctl stop ai-buhgalteria or existing write flags.

## Verification / progress
- [x] Read-only metadata and configuration discovery.
- [x] Regression: absent-history service, edits, refresh, default VAT, configuration drift.
- [x] Synthetic confirmed Invoice → TaxInvoice → PDF and duplicate/recovery checks.
- [x] Relevant and full suites; production GET-only preparation (85 GETs, no writes).
- [x] Deployed `20261110-catalog-prices`; service and local/public health verified.
- [x] Verification documented in docs/VERIFICATION.md; no real financial mutation.

## Result
Catalogue prices no longer enter historical service matching. Eleven new adapter
tests and wizard edit/add/delete coverage passed. Full Linux suite: 856 passed,
four unchanged baseline failures. Final focused Linux selection: 16 passed.
Real GET-only preparation and refresh passed twice with execution review and
exact payload values. Source ownership was set to root; the release directory
needed its traversal permission corrected before successful service restart.
