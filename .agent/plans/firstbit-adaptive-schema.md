# FirstBit schema compatibility during invoice issuance

## Goal

Use fresh metadata to select the wire fields for historical preview, confirmed Invoice creation, linked TaxInvoice reconciliation and native PDF. Keep the existing approval pin and recover confirmed operations after a compatible FirstBit update.

## Repository and provider evidence

The reader, writer and TaxInvoice validators live in `app/firstbit.py`, `app/firstbit_write.py` and `app/firstbit_tax.py`. `app/firstbit_production.py` combines structural approval with native actions. The preview digest and journal already freeze the operation identity, accounting proposal and request claims.

Production GET evidence on 2026-12-08 showed the current fields listed below in the same consumed entity and collection types. Normalizing the reviewed names produced the existing approved full fingerprint. Three previously posted Invoice and TaxInvoice pairs confirmed the VAT and supplier registration values. Differences in buyer tax number or payment date on older records still fail exact read-back. Three recent historical examples for the affected client had one zero-day payment-on-delivery stage and neutral new prepayment fields. Native actions on the updated publication still need a separately authorized controlled run.

## Schema and financial invariants

| Entity and scope | Reviewed name | Current wire name | OData type |
|---|---|---|---|
| Invoice header | `AmountVATIn` | `PricesIncludeVAT` | `Edm.Boolean` |
| Invoice header | `OffsetAdvancesDebtsAutomatically` | `OffsetPrepaymentsAutomatically` | `Edm.String` |
| Invoice payment stage | `BlockSupplying` | `BlockProcessing` | `Edm.Boolean` |
| Invoice payment stage | `PayDate` | `DueDate` | `Edm.DateTime` |
| TaxInvoice header | `CompanyTRN` | `Delete_CompanyTRN` | `Edm.String` |
| TaxInvoice header | `EntityTRN` | `Delete_EntityTRN` | `Edm.String` |
| TaxInvoice inventory | `AmountVATIn` | `PricesIncludeVAT` | `Edm.Boolean` |

The reader selects the one recognized Boolean from fresh metadata and passes it explicitly within the request. The writer and native adapter validate the matching layout and normalize only reviewed property names when comparing the approved fingerprint. Checks on other consumed attributes, entity bindings, the Post signature, supplier registration, accounting values and exact read-back still apply. Both spellings on one field, a mixed native layout or an unrecognized consumed change block admission. The current layout requires both `AllowOffsettingPrepaymentsWithNoOrderAgainstAnyOrders` and `AllowOffsettingPrepaymentsWithNoProjectAgainstAnyProjects` as Boolean properties and the `Prepayment` collection with its declared row type. The complete capability is validated on any layout that publishes one or more of those fields. Historical source and created Invoice read-back require `false`, `false` and an empty collection, respectively.

Current Inventory rows must have `DELETERetentionPeriod` equal to the Int64 wire string `0`. `ItemDescription` is compared with `Catalog_Items.Description`. `UOMInternationalAbbreviation` is compared with `InternationalAbbreviation` on the exact unit reference in `Catalog_UOMClassifier` or `Catalog_UOM`. The three Double fields `TotalDueOnInvoiceDate`, `VATAmountPayableOnInvoiceDate` and `VATCalculationBaseOnInvoiceDate` must equal the row total, row VAT and row total less VAT, respectively. The current provider's posted rows established these mappings by GET. Verified display and derived fields stay outside the canonical source hash and the allowlisted POST. Other nonneutral unknown row fields still block.

The accounting proposal, canonical payload hash, operation marker, preview digest and stored journal format retain their original representation. Reconciliation selects wire names from fresh schema and checks the same operation's marker, identities, accounting values and tax arithmetic. Older full approvals remain valid for equivalent layouts. Registration-era legacy approvals retain their existing read-only recovery boundary.

## Security, rollout and recovery

- Use the existing dedicated writer account over verified TLS. Its permissions cover the bounded source and reference reads, Invoice creation and explicitly enabled native post, generation and print actions. Read-only deployments use a separate GET-only account. Credentials and approved fingerprint stay in protected ENV and are rotated through the existing deployment procedure.
- The table lists changed accessed fields. Other accessed entity sets and fields stay within the reader model, execution manifest, TaxInvoice relation and registration models. The catalog and provider records stay outside LLM context.
- Allow the existing single Invoice POST and guarded native actions only after explicit confirmation and durable operation claims. A missing result after an uncertain send remains in reconciliation with the same marker and claims. Incompatible metadata, an unsupported prepayment state or a failed exact financial check stops processing. Retain the journal across rollout or rollback.
- Logs report safe schema error codes and keep the production metadata, identifiers, credentials and business records out of Git. Disable writer or native provider admission through the existing protected configuration and restart procedure if structural or financial verification fails.

## Verification and rollout status

- [x] Offline synthetic coverage exercises switching publication layouts after preview, both layouts under one approved pin, concurrent request-local selection, malformed metadata, nonneutral prepayment state, confirmed create/post/tax/print and restart without duplicate writes.
- [x] Production structural and posted-document evidence was gathered using GET. The implementation used synthetic transports for mutation checks.
- [x] The repaired candidate passed live schema approval and returned an execution review for the affected request using 41 FirstBit GET requests. This isolated in-memory probe left the active service and financial journal untouched.
- [ ] Separately authorized production issuance through native posting, TaxInvoice, PDF and Telegram delivery on the current layout.

The Windows full suite `\.venv\Scripts\python.exe -m pytest -q --tb=no` recorded 906 passed, 3 skipped and 8 failures. All eight failing nodes also failed when run separately from a clean archive of baseline `3c63c87`. No production mutation or Telegram delivery was performed during implementation verification.

The follow-up Inventory and prepayment repair passed 223 focused adapter checks. A final run of `\.venv\Scripts\python.exe -m pytest -q tests/test_firstbit_adaptive_schema.py --tb=short` passed 22 checks, including duplicate row-type rejection and no repost or replacement after a bad current Inventory read-back.

`\.venv\Scripts\python.exe -m pytest tests/test_webhook.py tests/test_failures.py -q` passed 67 checks, including first delivery and duplicate acknowledgement of schema failures during preparation and confirmation.

Independent verification passed on the final change. The focused FirstBit and Telegram runs returned 296 passing checks and two failures reproduced at the same assertions on `3c63c87`. The schema, pin and prepayment selection passed all 28 checks. An independent fingerprint-drift reproduction kept the operation identity, returned an explicit schema status and sent no Invoice POST.

The final Windows `\.venv\Scripts\python.exe -m pytest -q --tb=no` run recorded 923 passed, 3 skipped and the same eight baseline failures. Production rollout requires separate authorization.
