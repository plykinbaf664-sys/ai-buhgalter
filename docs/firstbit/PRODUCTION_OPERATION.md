# Production operation: preparation and admission

## Actual status

A controlled production operation completed through the real Telegram request/confirmation and recovery path: one Invoice, one linked TaxInvoice, verified posted states, native landscape PDF and acknowledged Telegram delivery. This was a recovered operation, not an uninterrupted first attempt. Dated verification and limits are owned by [VERIFICATION](../VERIFICATION.md) and the [ExecPlan](../../.agent/plans/production-headless-e2e.md).

Firstbit_readonly remains GET-only. Firstbit_write defaults to controlled-draft FirstBitWrite; explicit FIRSTBIT_NATIVE_UI_ENABLED=true selects FirstBitProduction and the full native flow. The same OneC/service/journal/Bot layers are reused.


Write admission still requires an explicitly confirmed reviewed snapshot, dedicated writer attestation, preprovisioned durable journal and approved full schema pin. Preview/discovery never invokes native financial actions.

## Controlled-create admission

Native posting recognizes both root.name FormPost/FormPostAndClose and the current
controller::write WriteMode=Posting transport on logForm. Both use the same durable
dispatch claim, response/session rejection checks and OData readback. A posting
request is never inferred from a Save/UndoPosting controller operation. The native
preparation forceLockProperties operation does not authorize financial dispatch.
The exact platform lost-form envelope (reason -5 on logForm, data/core Exception,
Custom object is lost on server) is handled through the same pre-application
rejection path as a lost session: preserve intent/rejection marker, reopen the
form, refresh schema/supplier/document and claim only at actual dispatch. Arbitrary
error text, HTTP 200 business validation and unknown responses never release a
mutation claim. Private response receipts bind document reference/status/body hash.

Catalogue wizard requests use either `current_catalog_services_v2` for an issuer with verified integration defaults, or the existing `catalog_services_v1` for an unconfigured issuer: user price/quantity and a
verified default 5% VAT profile create new source-less service rows. No matching
historical service is required. Explicit subsequent line tax edits are supported.
Current Catalog_Items supplies UOM/business activity; ItemsGLAccounts supplies GL
accounts using unambiguous entity/item specificity. SaleToCustomer service rows
require the active non-folder predefined IncomeItems.SalesRevenue and
ExpenseItems.CostSales entries; these are resolved by PredefinedDataName, schema
checked and bound into review/evidence before creation. Missing or ambiguous
analytics block creation. Connection references start empty; BaseUnit follows
the validated header context.
The historical catalogue policy uses a validated prior company document for
customer/contract/issuer/bank/payment/header configuration, independently of which services it contained. New rows
are net-priced and PriceDate is the invoice date. Catalogue schema/configuration
evidence is bound to review and reread before create; the existing approved writer
schema pin is unchanged. Historical-price requests retain their existing path.

The separately versioned `current_catalog_services_v2` policy derives header accounting from the current active customer, default/unique contract, issuer bank/currency, company and item GL registers and live term/catalog references. It requires an entry for the issuer in the private JSON array `FIRSTBIT_STANDALONE_DEFAULTS` (entity_id, payment_terms_id, base_unit_id, department_id, price_kind_id, emirate, offset_prepayments: Yes or No). Each entry must come from verified native Fill evidence. Contract terms and price kind take precedence over the configured fallback. The unpublished global term and other pinned native defaults must be maintained by the integration operator. Current admission supports AED with unit exchange rates, the observed single 100% payment-on-delivery schedule and neutral prepayment settings. Changes in live configuration or pinned defaults invalidate the reviewed create evidence.

One authorized unposted standalone draft on 2026-12-20 demonstrated automatic allocation of an active payment-terms version when the POST omits PaymentTermsVersion_Key. The new policy verifies unique ownership of that version and its seven stage fields on readback. The real pure Out of Scope draft normalized TaxInvoiceIsRequired to false; this observed change is accepted for an entirely Out of Scope source while linked TaxInvoice financial and relation checks remain strict. Real generation and PDF for pure Out of Scope and Export remain unverified. The existing native action admission stays in effect. Prior frozen payloads and digests remain on their original policies. See [standalone accounting ExecPlan](../../.agent/plans/standalone-invoice-current-accounting.md).

The historical candidate offers historical accounting as an explicit proposal. The adapter reads the posted source and live bank/payment/GL references, shows carryover in `ExecutionReview`, and binds exact payload/evidence/schema hashes into the preview digest. Sources must agree on customer, contract, issuer and accounting headers. The currently modeled scope is SaleToCustomer/TaxableByVAT, one common document/accounting/national currency with unit exchange rates, no delivery/custom terms/sets/discount sections and one 100% zero-day PaymentOnDelivery stage. The proposed payment date is explicitly the invoice date; PriceDate retains the source timestamp. Missing/deleted/closed/wrong-owner bank, unsupported schedules/FX or an unverified tax profile leaves a readonly preview with an explicit blocker. An explicit VAT profile change resolves the active Catalog_VATRates reference and recalculates the row; the source VAT ID need not match. The new Invoice uses the supported TaxableByVAT header and requires TaxInvoiceIsRequired for explicit VAT 5%, Out of Scope or Export (0%) choices, including a match with the historical profile. For these explicit historic lines the current entity/item-scoped service GL register and sale analytics are read through the existing typed catalogue accounting path and rebound into the reviewed plan. Known ForExport/NotTaxableByVAT source headers may provide historical context only for explicit supported choices. Default admission still requires TaxableByVAT. Legacy confirmed reviews without the new explicit-line reference preserve their original header flag and accounting plan. The linked Tax Invoice still has to match the frozen row VAT IDs and financial values before the native PDF is returned. See the [explicit VAT profile plan](../../.agent/plans/explicit-vat-profiles.md) for dated GET evidence and limitations. A historical/current-contract issuer mismatch is displayed in the final preview with both organizations; confirmation covers the displayed issuer and both references remain in reviewed evidence. Nonempty unmodeled row dimensions/linkage/deferral/retention fields also block admission and read-back; they must not disappear through extra="ignore". The reviewed metadata detail types `OffsetAdvancesDebtsAutomatically` as `Yes / no` (`Enum.YesNo` in the full index); OData exposes `Edm.String` without enum members. Posted-source GET evidence confirms the wire literals `Yes` and `No`. Only those exact literals are admitted, shown as automatic-offset enabled/disabled in preview, carried into the frozen payload and compared on read-back. Missing or unknown values fail closed with a field-specific blocker; no user value or default is substituted. Repeated service lines remain separate. Price/content changes get a fresh review; manual edits never inherit old confirmation.

Source VAT pricing mode is preserved in the reviewed Invoice header and row payload and verified on read-back, following [READONLY_PIPELINE](READONLY_PIPELINE.md). Different historical modes cannot be silently mixed into one document; financial edits must round-trip exactly. The existing same-currency/unit-FX, discount and accounting-reference guards are unchanged. Inventory.ConnectionKey is a signed Edm.Int64 row-linkage value; zero and negative keys are preserved losslessly within the full signed range, without absolute-value or floating-point conversion. Posted sources confirm repeated zero keys: these are unset links, not row identities; separate source rows remain separate. Duplicate nonzero links still block.

Only an admitted, explicitly confirmed snapshot can reserve/claim creation. The adapter rereads source/reference/schema evidence, then commits a separate provider-request claim before its single POST to Document_InventoryExpense. Payload uses a fixed allowlist; no arbitrary properties, URLs, query text, data-load bypass or Posted=true. Typed values and exact decimal roundtrips form the body. Read-back verifies marker, client/contract/issuer/date, all selected accounting fields, schedule, separate lines and amounts. Unknown results reconcile; absence after a persisted intent never permits another POST.

The user's new Invoice is standalone even when the historical source was linked through `DocumentBasis` or `GoodsOrder`. Those source-document links are history provenance, not requested new-document relations. Fresh metadata confirms both are nullable, and a completed native production chain proves an Invoice with empty links can be posted and can generate a linked TaxInvoice/PDF. A nonempty source link is parsed as a UUID, included in source evidence and disclosed in the execution preview; the reviewed `standalone_invoice_from_historical_v2` policy explicitly omits it from the new payload. Read-back requires both links empty, and a changed source or malformed link blocks. The UI does not infer or silently copy the source's linked object; normal accounting/row/schema/idempotency guards remain. Existing confirmed v1 snapshots are not rewritten.

Reconciliation scopes GET by typed client UUID and invoice day, pages minimal document headers in fixed Ref_Key order (200/page, cap 1000), compares the operation marker locally, verifies its frozen contract/issuer, then fetches the matching document by UUID. The previously authorized standalone probe marker is keyed by company/day and blocks another creation even if the default contract or issuer has changed. Duplicate markers/IDs, incomplete pages, foreign scope, limit or read-back mismatch fail closed. It never filters by arbitrary user/LLM text or executes nextLink. The schema/current business records are live; metadata snapshots are not runtime catalogs.

`InvoiceResult.pdf=None` explicitly represents a verified draft stopped before posting, or verified posted state without native PDF. The bot reports the actual state and document number/ID; it sends no mock PDF. An unresolved operation stays in recovery and `/retry` rereads that same operation. A linked TaxInvoice can therefore be completed later for the same verified posted source. A source found by its operation marker with `DeletionMark=true` remains an existing document: reconciliation reports its deletion mark and stops TaxInvoice generation, reposting and replacement. If an operator restores and posts that same source, `/retry` can recheck and continue it. A new accounting document under that same frozen operation requires a separate controlled replacement workflow, never journal reset or blind retry. Interaction rules for other invoice bases are owned by [SYSTEM_MAP](../SYSTEM_MAP.md#7-retry-and-cancellation). Posting remains disabled in the base controlled-draft provider. The native production subclass admits the full linked-document flow only with all native capabilities and the durable journal.

### Configuration and provisioning

`APP_MODE=firstbit_write`, `ONEC_WRITE_ENABLED=true`, `FIRSTBIT_INTEGRATION_ACCOUNT=true`, `FIRSTBIT_READONLY_ACCOUNT=false`, absolute `INVOICE_OPERATION_DB`, and `FIRSTBIT_WRITE_SCHEMA_SHA256` are required alongside existing secrets. These attest a dedicated least-privilege integration identity, never admin. Readonly and mock modes still reject the write flag. With reviewed ENV explicitly loaded, provision a missing new store once using `python scripts/init_operation_journal.py`; existing stores are refused, never reset. Server private writable path is `/srv/ai-buhgalteria/operations/` (owner service user, directory 0700/file 0600), exposed only to this service by systemd ReadWritePaths. Secrets remain in the protected EnvironmentFile; no webhook or other-project changes are needed.

Full native operation also requires FIRSTBIT_NATIVE_UI_ENABLED=true, pinned Playwright/Chromium and PDF-validation dependencies, and project-private browser storage. Security and hosting are owned by [SECURITY](../SECURITY.md) / [SERVER_DEPLOYMENT](../SERVER_DEPLOYMENT.md). Use full_execution_schema from app/firstbit_production.py for the approved pin, not the narrower controlled-create pin. Never auto-approve a new fingerprint at startup.


## Frozen confirmed-operation journal

For new FirstBit write previews, the business basis key and operation identity are separate. Each preparation gets a random operation nonce; its confirmed `operation_id` and 1C Comment marker are v2 and unique to that attempt. Refresh preserves the nonce, while a new request with the same client/date and historical source gets another. The journal's unique reservation slot includes the nonce, so existing v1 rows require no destructive migration. The unique created-Invoice and linked-TaxInvoice references remain bound to one operation. PDF lookup resolves by the verified TaxInvoice reference, not by hashing a shared business key. `/retry` reuses only its frozen operation; a deleted document in one operation cannot block a separate new preview/confirmation.

`read_operation(not_started)` uses schema and OData reconciliation only. It does not open the historical sample in the web client: a browser login failure for that unrelated document cannot be treated as evidence about a new operation. Native UI is entered only for the created Invoice's posting, linked TaxInvoice action or PDF print, each with its own verified reference.

`INVOICE_OPERATION_DB` is optional in existing mock/readonly modes and mandatory in controlled-create mode. Namespace binds the store to app mode/provider scope. Unknown versions, corrupt snapshots, conflicting identities or PDF hashes fail closed. Linux requires parent 0700/file 0600. Snapshots/PDF bytes are private accounting data, never Git/AI/log content. Journal schema v3 adds linked TaxInvoice identities/intents/PDF provenance after v2 provider-send claims, using append-only migration from v1/v2; it does not reset operation intents or silently rewrite changed domain snapshot digests.

Initialization is explicit (`OperationJournal(..., create=True)`); normal open defaults to create=False. Existing empty/unknown databases are not reset. The mock factory may initialize a test store; non-mock requires prior provisioning. Never replace a missing production store to get a passing run. Backup/restore requires external reconciliation; idempotency records must not be pruned casually.

Execution freezes the exact confirmed PreparedInvoice. SQLite FULL synchronous transactions commit an atomic mutation intent **before** external create/post. Another process cannot claim that same mutation. Conflicting snapshots cannot inherit confirmation; operation_id remains independent of revision.

Phases: reserved -> create_started -> verified draft -> post_started -> verified posted -> cached PDF. Only provider read-back is accounting authority. An absent remote result after a persisted intent never resets it: the request may still be in flight. A draft observation cannot clear uncertain posting. A lost committed response can reconcile to the same document; an uncertain noncommitted attempt stays blocked for stronger evidence/operator resolution.

PDF bytes/hash bind to the verified invoice. Per-user delivery phases ready/sending/delivered are durable; sending is committed before sendDocument, delivered only after acknowledgement. Lost acknowledgement stays unknown after restart and prevents automatic resend; delivery may require manual reconciliation. `finalized` separately denotes verified posted operation completion without PDF, never a PDF-delivered claim.

Bot restores already-confirmed recoveries. Unconfirmed drafts/tokens and webhook receipts remain process-local; old tokens do not become write permission. FakeOneC documents themselves remain ephemeral. Cross-process claims are tested, but deployment stays single-worker until other conversation/receipt concurrency concerns are addressed.

## Write-schema safety

Fresh GET metadata proves the InventoryExpense entity and a bound side-effecting Post action with posting-mode parameter. A semantic fingerprint covers critical header/line attributes, Inventory collection and Post signature. Missing/wrong schema or changed approved pin blocks. Extra unused fields are not automatically critical. Observed FactorAccCur is Int64, not an assumed financial Double.

`FirstBit.verify_write_schema(expected_sha256)` remains a prospective core check and does not unlock the reader. `FirstBitWrite.execution_schema` additionally pins every consumed reference property and payment-stage/header field, including entity-set bindings. The controlled writer refetches this full contract while building/rechecking admission before mutation. Missing/changed pin blocks. Schema matching is not proof of native filling or financial success. The native fingerprint additionally covers consumed TaxInvoice dates, headers, basis/row schemas, entity binding and supplier VAT-registration interfaces. A 12-hour background check writes private health and emits a safe operator event on failure; every financial action independently checks fresh schema.

Fresh metadata selects the reviewed legacy or current wire layout for each operation. Confirmed snapshots retain the same normalized structural pin, accounting payload hash and journal identity across the supported field renames. A mixed layout or any change outside the reviewed contract blocks admission. A publication with the additional prepayment capability must declare both Boolean flags and the collection row type. The flags must read back as false and the collection must be empty on the source and created Invoice. The current layout also verifies zero retention, catalog display values and the three derived invoice-date amounts on every selected Inventory row. The full alias table and verification boundary are in the [schema compatibility ExecPlan](../../.agent/plans/firstbit-adaptive-schema.md).

GET-only discovery, with private ENV explicitly loaded:

```text
python scripts/firstbit_write_preflight.py --save-private
python scripts/firstbit_write_preflight.py --expected-schema-sha256 <reviewed-private-pin>
python scripts/firstbit_write_preflight.py --execution-schema --save-private
```

DISCOVERY_ONLY/SCHEMA_PIN_MATCH both report write_admitted=false. Private evidence stays under `.local/firstbit/production-operation/`. Never auto-approve a newly observed hash immediately before mutation. [Platform OData reference](https://1cfresh.com/articles/data_odata) is supporting documentation, not proof of FirstBit-specific defaults/printing.

## Native production interfaces and admission

Invoice creation uses one allowlisted Standard OData POST and exact typed read-back. Posting uses the native document UI command, not an unproved conditional OData Post request. Posting checks fresh schema, registration and exact OData document/version **before** opening a new native browser session; OData traffic can invalidate an open native session. The browser verifies the exact document link and commits the durable provider-send claim only when the native FormPost request is dispatched. A failed login/navigation or pre-dispatch interruption leaves the original post intent recoverable on `/retry` for the same read-back-verified draft. An exact 1C pre-application session rejection releases only that send claim and can retry once in a new session. A dispatched request with uncertain outcome remains subject to read-back; no new Invoice is created. The same rule covers TaxInvoice posting. Printing may retry because it cannot create/post accounting documents.

App/firstbit_tax.py reads Document_TaxInvoice. It pages only minimal global relation keys, checks DocumentBasis and its actual polymorphic type, refuses duplicate/deleted/ambiguous links, then verifies separate rows, parties/TRNs, currency, net/VAT/gross, dates and UOM against the confirmed source. Absence after generation intent remains unknown. Actual Posted is authoritative; generation is not assumed to post universally.

App/firstbit_ui.py uses the dedicated Generate Tax Invoice action and Print -> Tax Invoice (EN, landscape) -> Save Printable Document -> local PDF download. Only PDF is selected; archive, document attachment and Chrome/HTML/Python replacement are excluded. Standard navigation links derive from runtime object references, never captured session/module/temp identifiers. Provider facts: [INTEGRATION_EVIDENCE](FIRSTBIT_INTEGRATION_EVIDENCE.md).

The native browser opens the exact document with the platform `DisableHomePageForms` launch option: a restored home report can otherwise take over and drop the session before the document form appears. A login/navigation timeout permits one fresh-session retry before any financial dispatch; reference mismatch, login rejection and all actual mutation requests do not use that retry. Native PDF export has its own 300-second service limit because FirstBit print initialization can exceed the ordinary 90-second provider-call limit. The PDF remains tied to the verified TaxInvoice identity/version and its durable delivery state.

Generation finishes all OData guards before opening a fresh native session. Read-only CheckBasisBeforeFilling may reconnect after a proved platform session rejection. The browser intercepts the actual GenerateTaxInvoice request and commits the unique provider-send claim immediately before allowing that request out; duplicate requests are aborted. The context is closed with its gate still installed before recovery/read-back. A generation intent without any send claim may resume only for this dispatch-gated provider, without resetting journal state. Any existing send claim keeps an absent result unknown. Printing also performs live validation before opening its native session. Each launch uses a new project-private temporary browser profile, cleaned after the context closes; saved session identifiers are never reused across stages. Native session loss is a provider condition, not evidence that an accounting mutation failed.

Native PDF checks cover signature/size, landscape layout and exact TaxInvoice number. Fresh schema/version/posted-state checks run again before caching. A private manifest binds operation/source/tax/version/path/hash; the durable journal caches PDF and governs Telegram acknowledgement uncertainty.

Production E2E requires one specifically confirmed target completing every stage and real Telegram delivery. Unknown state reconciles rather than retries or deletes. No automatic accounting cleanup is implemented.

## Minimal native-print discovery

The existing MetadataBridge source enumerates business metadata kinds and has a separate OData publication command; it does not export HTTPServices/CommonModules. The standalone [readonly discovery package](../../tools/onec-print-discovery/README.md) reuses its managed-form/XML approach without copying publication or business access. It exports declared HTTP routes/methods/handlers when available, a names-only CommonModule/CommonCommand index, and both InventoryExpense/TaxInvoice command/template names. Missing/unsupported metadata is an explicit gap, not evidence of absence.

`scripts/firstbit_print_discovery.py` validates bounded private exports and suggests source-inspection candidates. It never invokes a route, and cannot establish API publication, handler safety, direct PDF support or the absence of an existing mechanism. Runtime metadata cannot supply module bodies. If an additional native handler becomes necessary, targeted evidence can be a Designer/EDT export of the document's print entry points, candidate HTTP handler and directly called common-module routines, plus sanitized publication status. Package instructions own exact operational steps and export scope.

Native UI generation and PDF are now proved by HAR; facts are owned by [INTEGRATION_EVIDENCE](FIRSTBIT_INTEGRATION_EVIDENCE.md#native-tax-invoice-generation-and-pdf-captured-flow). Supported external invocation and the need for a new HTTP endpoint remain **unknown**. An existing native print command can be callable internally without a supported external API. Do not decide a new endpoint is necessary merely because OData declares no printing. The native UI adapter avoids depending on a separate published handler; the discovery package is an optional research tool, not a production prerequisite.

## Linked-operation implementation boundary

The existing service/domain/journal now support an optional `TaxInvoiceOneC` capability: source create/read-back/final state -> reconcile/generate one linked TaxInvoice -> read its actual state -> post only if needed -> fetch the fixed native TaxInvoice PDF -> check both documents again -> cache/deliver using the existing Bot. The native production subclass implements this capability with the interfaces above. Readonly and base controlled-draft providers do not advertise it. Implementation and production financial proof are separate.

Generation/posting intent and provider-send claims are committed before their respective calls. A returned TaxInvoice reference is persisted as an unverified hint before authoritative read-back. Source relationship, client, confirmed digest and document identity must agree; changed identities or ambiguous/unknown states stop. A lost committed result can reconcile the same document; absence after intent cannot unlock generation again. The journal uniquely binds source and tax identities. A native-PDF result binds source ID, tax ID, tax revision, print manager and fixed template. A changed document version invalidates cached provenance. Source-invoice PDF cannot stand in for the TaxInvoice form. Synthetic contract/provider tests prove orchestration and durable recovery only; actual native adapter validation must additionally verify financial content and relevant schema.

The TaxInvoice path requires a durable journal and complete generation/read-back/post/PDF capabilities before source creation. Native API admission must preserve fresh reviewed schema checks, expected-revision finalization and authoritative relation/content reconciliation. The current real accounting proposal still blocks unsupported dimensions. Captured historical references are not authorization to regenerate TaxInvoice or perform a new financial test.

## Verification boundary

`tests/test_operations.py`: persistent identity, multi-process claims, lost committed responses, absent/unknown outcomes, journal/new-app recovery, PDF delivery uncertainty, corruption/namespace/private permissions and unconfirmed tokens. `tests/test_firstbit_write_schema.py`: independent synthetic schema drift/pin/freshness and continued readonly guard. `tests/test_onec_contract.py`: mandatory journal for a writable non-fake test adapter and provider PDF pass-through without mock rendering.

`tests/test_firstbit_write.py`: independent synthetic write schema/server, admitted create/read-back/restart/redelivery, lost committed/uncommitted response, accounting/schema/evidence drift, source-row preservation, price revision, application button/accurate draft status, bounded multi-page correlation and duplicate-marker blocking. No production records are fixtures.

All are synthetic proofs, not production mutations. Dated outcomes: [ExecPlan](../../.agent/plans/production-invoice-operation.md). Broader milestones/admission: [PROJECT_CONTEXT](../PROJECT_CONTEXT.md), [SECURITY](../SECURITY.md), [onec-contract](../onec-contract.md).

Linked TaxInvoice milestone verification and current blockers: [ExecPlan](../../.agent/plans/production-tax-invoice-pdf.md), `tests/test_tax_invoice_flow.py`.


## Supplier VAT registration and compatible read-back

Native preparation fills the supplier TRN from the effective live registration and binds its catalog/version/period evidence into the existing ExecutionReview. No new domain snapshot fields were added. An absent supplier number in an old historical preview means unresolved, not an authoritative empty TRN. TaxInvoice read-back independently checks its TRN against the registration owned by the approved supplier as of issuing time; buyer TRN and all other financial/identity checks remain strict. Exact provider facts and fields belong to [INTEGRATION_EVIDENCE](FIRSTBIT_INTEGRATION_EVIDENCE.md).

An expanded approved schema can reconcile already-created documents from a compatible older frozen snapshot only when the fresh older consumed contract still matches and its payload hash is intact. The snapshot/digest is never rewritten. Legacy reviews cannot authorize create/post/generate; current review/schema approval is mandatory for those methods. This allows read-back/cached PDF recovery without weakening the new write guard.
