# Verification guide

## 2026-12-22 wholly Out of Scope native PDF

Live diagnostic on an existing posted source established that native `CheckBasisBeforeFilling` rejects TaxInvoice creation when every line is Out of Scope or Exempt. The posted source's standard Print -> Invoice (EN) produced a portrait PDF with the exact Invoice number, exact Commercial Invoice title and Out of Scope text. No accounting write or Telegram delivery occurred during the diagnostic. The implemented exception applies only to wholly Out of Scope confirmed sources. Export and other profiles retain the linked TaxInvoice flow.

Offline focused regressions passed 12 tests, covering fresh and unsent-generation recovery, dispatched-generation blocking, cached PDF after reopening the journal, invalid source PDF provenance and Telegram filenames. The wider six-module suite passed 180 tests, skipped three and failed three existing native-UI tests because Playwright was unavailable in the local Python environment.

## 2026-12-21 FirstBit HTTP 408 recovery

Company resolution failed with `firstbit_get_failed_http_408`. A subsequent
GET-only resolution succeeded with six HTTP 200 responses. FirstBit now uses
its existing one-extra-attempt, identical bounded GET recovery for HTTP 408
as well as transport failures. Other HTTP statuses retain immediate failure.

Offline verification: `python -m pytest -q tests/test_firstbit.py tests/test_company_search.py`
passed 178 tests, including recovery after one 408, two-attempt exhaustion,
and immediate failure for other HTTP statuses. No production calls, financial
mutations, or human Telegram replay were performed during implementation.

## 2026-11-13 lost server-side form object during posting

Latest native posting received the structured platform failure: reason -5,
Unrecoverable error on POST /e1cib/logForm, inner data/core Exception with exact
description Custom object is lost on server. Existing SeanceContextException-only
recognition retained the dispatch claim and blocked a definitively rejected form
command. Recognition now admits only this exact additional envelope; business
messages, unknown nested failures, altered reasons and transport loss remain
uncertain. The existing rejection transaction/fresh-source checks handle retry;
no payload, accounting or operation identity changes. Private native post receipts
now bind document type/reference, HTTP status and body hash to response evidence.

Linux UI/production regression: 56 passed, including exact-envelope negatives
and controller dispatch/rejection handling. The existing legacy claim was reconciled
using the persisted rejection body, singleton UI event timeline and unchanged live
draft/frozen payload; a private fsynced evidence receipt records this action. The
existing rejection method was used, with no direct journal SQL or new Invoice.

Real completion 2026-11-13 09:11 UTC: same Invoice posted, linked TaxInvoice posted,
native PDF verified, Telegram API delivery acknowledged. Final journal pdf_ready,
source/tax posted=true, PDF present, delivery=delivered. This proves this operation
through actual delivery; it is not a claim that arbitrary FirstBit outages cannot
occur. No customer/production identifiers or raw response fixtures are in Git.
Release `20261113-form-context` active; local/public health OK, two service tasks.
Post-restart journal audit still confirms delivered completion. Startup replay was
suppressed for rollout, then temporary override removed without another restart.
Environment and financial journal were preserved.

## 2026-11-13 builder retry and native GUID ordering

Real GET-only reproduction: eight valid posted invoices in the correct company,
descending dates, but one same-date GUID pair differs from lexical UUID ordering.
The erroneous string-order assertion caused firstbit_history_scope. Scope/status/
date/uniqueness checks remain; equal-date ties are now sorted deterministically
locally. The reported two-service preview now prepares with execution review and
no blocker: net 5800, VAT 290, total 6090 AED. No financial mutation was performed.

Builder slash commands no longer enter service search. `/retry` repeats failed
preview preparation with the saved rows, while price/quantity prompts retain their
current step. `/help` preserves input; unknown commands give guidance. Private
typed checkpoints restore unconfirmed input after restart with new tokens and
one-hour inactivity expiry; no confirmation is restored. The user's explicitly
quoted two-service composition was checkpointed for this rollout.

Linux `python -m pytest -q --tb=no`: 895 passed and four unchanged baseline
failures (two AI confirmation cases, old application smoke, inclusive-price case).
New tests cover native-order ties, duplicate/wrong-company/contract/date rejection,
retry after a failed prepare, commands during numeric input, checkpoint owner/
expiry/corruption and restart without confirmation. Local focused catalogue
selection: seven passed. Fixture schema was refreshed for the analytics fields
already consumed by the current adapter. No live create/post/PDF/Telegram E2E is
claimed for this preview correction; production contact was GET-only.
Release `20261113-builder-retry` active. Startup logged builder_restore for the
checkpoint owner; local/public health OK, service active with two tasks. Final
checkpoint/retry regression: three passed. Previous process shutdown reported an
already-closed browser context; new startup and checkpoint restore succeeded.
Startup replay of old confirmed operations was suppressed for the rollout, then
the temporary override was removed without another restart; ENV/journal preserved.

## 2026-11-11 native action timeout separated from reads

Latest fresh operation already had a posted Invoice with required analytics.
Tax generation stopped at 90 seconds before any generate_tax dispatch claim.
Native navigation/reconnect plus preflight/action waits legitimately exceed the
old shared 90-second service budget. Firstbit_write now has a separate 300-second
budget for post/generate/tax-post; API resolve/read/create retain 90 seconds and
PDF retains 300. Inner transport bounds and mutation dispatch claims are unchanged.

Linux production-adapter suite: 18 passed. New regression delays all three native
actions beyond the read timeout, verifies completion with the dedicated native
budget, and confirms that repeat execution creates no duplicate documents.
The real pending operation is resumed by its existing frozen ID and journal;
there is no new Invoice or accounting revision for this correction.
Real continuation posted the linked TaxInvoice and cached its verified native PDF
at 2026-11-11 10:42 UTC. Telegram upload then lost acknowledgement at the separate
10-second client timeout, leaving delivery=sending. No automatic resend occurred;
the user was asked whether it arrived. Document upload now has HTTP timeout 120s
(connect 10s), overall deadline 150s, independently of short text requests.
Two synthetic upload tests verify the per-request timeout and single attempt after
an uncertain response. No financial mutation is needed to resend the cached PDF.
The user explicitly confirmed receipt of this PDF. A private immutable human
acknowledgement was recorded and the existing sending delivery transitioned to
delivered; no resend or financial call was performed for this acknowledgement.
Final state: same Invoice posted, linked TaxInvoice posted, verified PDF cached
(151185 bytes), delivered confirmed by user. This is a human receipt confirmation,
not a recovered Telegram API acknowledgement. Release `20261111-native-budget`
deployed and local/public health OK; startup replay suppressed for rollout, then
runtime override removed without another restart. Original operation preserved.

## 2026-11-11 required service-sale analytics

Native posting returned HTTP 200 with explicit validation messages: Expense Item
and Income Item are required in the Inventory row. Earlier catalogue creation
incorrectly filled both with empty references. Fresh GET metadata/catalogue evidence
identified the predefined SalesRevenue income item and CostSales expense item.
Catalogue rows now resolve these exact predefined names, require active non-folder
records, include consumed metadata in the catalogue schema gate, and bind their
versions/IDs to execution review. Missing analytics block creation instead of
creating an invoice which cannot post. Added private bounded native-post result
capture and precise safe error codes for future refusal diagnosis.

Linux catalogue adapter suite: 13 passed, including native synthetic
Invoice/TaxInvoice/PDF/restart and missing income/expense fail-closed cases.
Native dispatch regression: five passed. Actual repair preserves the old journal
and frozen snapshot; the invalid unposted draft was marked for deletion, a fresh
corrected snapshot has identical customer/services/prices/quantity/VAT/totals.
Deletion cascaded to a shared payment-terms version; its active flag was restored
with unchanged Stages and fresh GET verification. No payment terms were invented.
An intermediate reservation failed before any provider dispatch and remains
unsubmitted; no duplicate Invoice was created from it. Final replacement uses the
normal durable create/post/TaxInvoice/PDF/delivery flow.
Real E2E completed 2026-11-11 10:24 UTC: one corrected Invoice posted, one linked
TaxInvoice posted, native PDF verified and Telegram delivery acknowledged.
Durable journal: pdf_ready, source posted=true, tax posted=true, PDF present,
delivery=delivered. This is actual production/Telegram evidence, not synthetic
audio or a simulated download. The original invalid draft remains deletion-marked,
original snapshot/claims preserved; no ledger posting was performed for that draft.
Release `20261111-sale-analytics` deployed; local/public health OK, service active.
Final journal audit after restart still confirms posted source, posted tax invoice,
cached PDF and delivered status. Startup replay was suppressed for the rollout;
temporary runtime override removed afterwards without a second restart.

## 2026-11-11 controller posting transport

Live dispatch probes identified the missing protocol: current Invoice forms send
root.prm.name=controller::write, WriteMode=Posting through /e1cib/logForm, following
form::forceLockProperties. The previous root.name FormPost recognizer missed the
actual command and response. The new parser decodes complete root-member prefixes
without evaluating/replacing later 1C undefined values. Only exact Posting mode
maps to posting; other controller writes are blocked before dispatch. logForm now
participates in command tracking and the existing pre-dispatch guard.

Focused Linux UI tests: 10 passed (legacy/controller dispatch, session rejection,
mode/spoof checks, cancellation cleanup). No PDF tests were run for this change.
Real guarded check reached before_send exactly once on the existing Invoice and
aborted there: LIVE_CONTROLLER_POST_GUARD_OK, financial_dispatch=false, PDF=false.
No journal claim or financial state was changed by that diagnostic.
INVOICE_RESUME_ON_START defaults true; a temporary runtime override disables only
startup recovery for this deployment, respecting the user's manual PDF test.
The failure message now directs /retry to the same operation instead of suggesting
creation of another invoice. Actual financial completion remains a user test.
Release `20261111-controller-post` is active; local/public health OK, two service
tasks and no automatic completion started after restart. Temporary runtime override
was removed without another restart; journal and protected runtime ENV preserved.

## 2026-11-11 native document-opening cleanup

The latest confirmed operation had one matching Invoice draft, a create dispatch
claim, no post dispatch claim, no TaxInvoice and delivery ready. Read-only OData
confirmed draft state. Native opening diagnostics reproduced successful login
followed by platform session loss; the production process retained Chromium after
its final opening timeout. The action-level cleanup started too late, after opening.

`FirstBitUI._open_document` now closes on final errors and cancellation, and startup
detects a failed session before waiting for the outer timeout. Existing bounded
navigation retry, financial dispatch claims and strict readback remain unchanged.
Linux targeted UI/production suite: 43 passed. Full Linux suite: 877 passed, the
same four baseline failures. Local Windows UI tests lack Playwright; the initial
local run was stopped, and Linux is the verification environment for this change.
Private diagnostics contain no Git fixtures or business dumps.

Deployed `20261111-native-open-cleanup`. Initial automatic recovery still hit
provider navigation timeouts and did not dispatch posting. A later read-only native
check opened the current draft and verified its exact reference in 36.6 seconds.
A second check exercised a dropped-session reconnect, then verified the reference
and visible FormPost/FormPostAndClose controls in 45.2 seconds. No financial button
was clicked in these checks. Chromium contexts closed afterwards (service has no
retained browser tasks). FirstBit session availability remains intermittent;
cleanup and bounded navigation recovery do not guarantee provider availability.
Per the user's latest instruction, no further PDF generation/delivery test or
manual financial continuation was run; existing drafts await the user's retry.

## 2026-11-11 catalogue search and frequent services

Staged Linux release `20261111-catalog-search`: full `python -m pytest -q --tb=no`
returned 875 passed, four unchanged baseline failures (the two AI confirmation
cases, application smoke, inclusive-price case). Focused local catalogue/application
selection: 25 passed. Coverage includes Russian synonyms, partial names, typos,
service codes, ranking, document-based frequency, unavailable history fallback,
search pagination, stale/out-of-view callbacks, preserved selected rows and return
to the home menu after quantity. Search tests assert no AI call receives catalogue
content. Financial workflow regression tests remain in the full suite.

Real production GET-only probe: catalogue 311 services, five frequent entries for
the checked company; `cert`, `сертификат`, `certficate` all find the reported service.
Seven GETs, all other HTTP methods rejected by the probe. No real financial writes,
native PDF generation, user messages or actual human Telegram E2E were performed.
Release is active; deep server check returned READY with public health, matching
webhook, zero pending updates, unsigned webhook rejection and real metadata/AI
checks passing (writes=false). Only the invoice service restarted; ENV and durable
operation journal were preserved.

## 2026-11-11 catalogue prices independent of service history

Linux candidate `20261110-catalog-prices`: `python -m pytest -q --tb=no`
returned 856 passed and the same four pre-existing failures as the prior release
(two AI confirmation wording/expiry cases, application smoke, inclusive-price case).
Focused Windows adapter/preview/write/production/journal suite: 182 passed.
Final catalogue and wizard regression selection: 16 passed, including user price
changes, adding a repeated service and deleting the first row without history.
New synthetic production tests cover absent-history catalogue services, default
5% VAT, refresh, confirmed Invoice → TaxInvoice → PDF, restart without duplicate,
missing input/accounting, ambiguous defaults, metadata drift and 20 separate rows.

Real production contact: GET-only catalogue/configuration preparation for the
reported service succeeded, with 3500 × 2 net, VAT 350, total 7350 AED;
`catalog_services_v1` execution review and stable refresh were verified. HTTP
request hook rejected every method except GET (85 GETs). No real financial
create/post/PDF or human Telegram E2E was performed for this change. The existing
native write workflow remains confirmation-gated. Header/accounting context still
uses a validated prior company document; service prices/quantities/taxes do not.
Deployed release `20261110-catalog-prices`; local/public health is OK in
firstbit_write mode. Deep server check returned READY: matching webhook, zero
pending updates, unsigned webhook rejected, production metadata GET and real AI
check passed, writes=false. Only the invoice service was restarted; journal and
runtime ENV were preserved. Release directory traversal permission was corrected
after an initial CHDIR startup failure, then startup/readiness succeeded.

## 2026-11-10 catalogue builder

Linux candidate `20261110-catalog-builder`: full suite 845 passed, four known baseline failures (confirmation wording/expiry, old application smoke, inclusive-price wording). New tests exercise company selection, service catalogue paging, explicit price then quantity, invalid numeric input, stale menu buttons, and controlled draft confirmation/restart. Real production GET-only metadata/catalogue check returned 311 services. No real financial mutation or human Telegram E2E was performed; existing native TaxInvoice/PDF workflow is reused. Historical accounting evidence is still required, while builder prices and quantities are entered explicitly.

## 2026-11-10 preview additions and linked Tax Invoice

Focused synthetic suites `test_preview_overrides.py`, `test_preview_editor_ai.py`, `test_firstbit_production.py`, `test_firstbit_tax.py`, and `test_tax_invoice_flow.py` passed 163/163 locally. They cover explicit add syntax and a frozen preview with two added catalog services through one Invoice, linked TaxInvoice row read-back and native-format PDF. On Linux, the full candidate suite had 843 passed and the same four failures reproduced on the prior release. A protected-environment `server_control.py check --deep` returned READY with production metadata GET, real synthetic AI parsing, matching webhook, zero pending updates and `writes=false`. Release `20261110-add-preview-tax` was activated; local/public health report `firstbit_write` and the unit is active. No real FirstBit create/post/TaxInvoice/PDF or human Telegram replay was attempted for this change. Restart invalidated process-local previews. [Rollout plan](../.agent/plans/preview-add-service-tax-production.md).

## 2026-11-10 numbered preview edit repair

Production audit identified `invalid_llm_response` for the reported compound edit and a separate row-target failure for model spans containing only `2`, `3`, `4`. The exact explicit edit and deletion format now has a local typed path; bare numeric, verb-prefixed and grouped numeric targets resolve to displayed row numbers. On Linux the focused preview suites passed 86/86 and `compileall` passed. The full candidate suite before the final target-resolution extension reported 838 passed, 4 failed; all four failures reproduce on the prior release (legacy confirmation/smoke and inclusive price text assertions). The new release `20261110-numbered-preview` was activated for only `ai-buhgalteria`; after the final project-only restart, local and public GET health returned `{"status":"ok","mode":"firstbit_write"}`. No real FirstBit create/post/PDF or human Telegram replay was attempted. Restart cleared process-local previews, so the user must prepare a new preview before retrying the edit. [Rollout record](../.agent/plans/numbered-preview-repair-production.md).

## Linked TaxInvoice milestone verification

`python -m pytest tests/test_tax_invoice_flow.py -q` checks the existing service/journal/Bot chain with an explicitly synthetic TaxInvoice-capable provider: generation as posted/draft, no duplicate posting, lost generation/post responses before/after commit, returned-reference persistence before read-back, repeat confirm/redelivery/restart, atomic generation claims, native-PDF provenance/version drift, corrupt tax journal and lost Telegram delivery acknowledgement. The source Invoice PDF path is forbidden in these tests. This proves orchestration, not a real FirstBit native adapter or provider-side transaction/financial validation.

The latest server candidate full suite passed **831 tests**. Additional adapter suites cover analytical carryover/read-back, actual FirstBitProduction with synthetic OData/native UI, duplicate/restart/lost responses, conditional TaxInvoice posting, exact native reference boundaries, TaxInvoice dates and 12-hour schema monitoring. Run tests/test_firstbit_write.py, tests/test_firstbit_tax.py, tests/test_firstbit_production.py, tests/test_firstbit_ui.py and tests/test_schema_monitor.py for focused verification.

Production evidence includes fresh metadata/analytical-reference GETs and genuine native landscape PDF download for an existing TaxInvoice, both directly and under the production service sandbox with fresh OData guards. These browser print operations use native nonfinancial POSTs/temp storage; they are not new Invoice/TaxInvoice create/post proof. One controlled Telegram-confirmed operation completed with recovery: one real Invoice plus one linked TaxInvoice, both Posted=true, exact financial/analytical/registration read-back, native TaxInvoiceLandscapeEN PDF and acknowledged Telegram delivery. After actual service restart, two independent GET-only replays reused the same document references and PDF hash, retained delivered state, made 24 GETs and zero UI actions. A further live prepare-only check admitted a new date with verified supplier TRN, 35 references and zero mutations. Current rollout/evidence: [active plan](../.agent/plans/production-headless-e2e.md). Raw evidence remains private; no customer fixture or captured session is needed for tests.

A later already-confirmed operation was recovered from posted Invoice and linked posted TaxInvoice to native PDF and Telegram acknowledgement on the active release. Two subsequent production replays used GET/read-back and the cached PDF, with unchanged provider-request and delivery records and no native UI launch. A separate old confirmed operation could not be continued because live GET showed its source Invoice marked for deletion; the system made no replacement or financial mutation. This is a real accounting-state blocker, not a local `result unknown` latch.


## Scope and evidence rules

Run from repository root. Local code/tests are implementation truth. Offline success does not prove live API availability, real human voice, production permissions or create/post/PDF. Dated observations below are not a current uptime guarantee. Offline tests do not contact those providers. Live checks and deployment changes must be stated separately in the active milestone evidence.

## Reproducible checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/smoke.py
.\.venv\Scripts\python.exe scripts/demo.py
.\.venv\Scripts\python.exe scripts/firstbit_readonly_smoke.py
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

Linux equivalent: `.venv/bin/python`; install runtime/dev dependencies from `requirements*.txt` as appropriate. Tests do not need production credentials, bundle or external accounts.

| Check | What it proves / does not prove |
|---|---|
| `pytest -q` | Behavior/security regressions with synthetic providers and transports |
| `scripts/smoke.py` | Real loopback HTTP startup, health, secret rejection and malformed-body rejection; no external requests |
| `scripts/demo.py` | Loopback webhook + synthetic voice/STT/LLM -> preview/confirmation -> fake document/PDF; duplicate handling. One fake document, one PDF delivery, one STT/LLM call |
| `scripts/firstbit_readonly_smoke.py` | Offline real-adapter application flow with synthetic FirstBit/Telegram/AI: text/voice, edits, verify/cancel/dedupe. No production contact or PDF |
| `scripts/preview_invoices.py` | Creates mock PDF visual artifacts under ignored `artifacts/`; never a real invoice |
| `scripts/live_ai_check.py` | Paid real OpenAI on fictitious inputs + FakeOneC; no real FirstBit/Telegram write. Requires configured ENV; do not assume its semantic expectations cannot need review |
| `scripts/firstbit_readonly_smoke.py --live` | Actual FirstBit service prepare/refresh, GET only; no OpenAI/Telegram. Requires private smoke client/date and runtime ENV |
| `--live --save-preview` | Same check plus private review text under ignored `.local/firstbit/` |
| `scripts/server_control.py check --deep --public-url <HTTPS-project-base>` | Server health/admission, Telegram webhook info/queue, fresh FirstBit metadata GET and real grounded AI date patch; paid AI, not STT or full invoice E2E |
| `scripts/check_demo_ready.py --deep` | Equivalent readiness for the local tunnel runtime; not the active Linux server checker |

Live smoke does not auto-load `.env.local`; use the explicit loader in [READONLY_PIPELINE](firstbit/READONLY_PIPELINE.md). Server checks require protected EnvironmentFile and working directory: [SERVER_DEPLOYMENT](SERVER_DEPLOYMENT.md). A server `check` can return READY with `webhook_matches=false` or queued updates: inspect these fields, not only `result`. `register`/`restore` mutate Telegram configuration and are separate authorized operational actions. `register --deep` runs its deep checks after registration in current code; use **check --deep first, then register** for safe cutover.

## Flow regression matrix

| Flow | Test modules |
|---|---|
| Domain/basis/revision/execute/reconcile | `test_core.py`, `test_onec_contract.py`, `test_boundaries.py` |
| Language/typed intent/financial grounding/model selection | `test_ai.py`, `test_language.py`, `test_intent.py`, `test_model_selection.py` |
| FirstBit transport/schema/history/arithmetic/isolation | `test_firstbit.py`, `test_firstbit_application.py` |
| VAT-inclusive/exclusive source prices, net edits, exact rounding, legacy digest compatibility and linked Tax Invoice recovery | `test_vat_inclusive.py` |
| Company normalization/partial/fuzzy/paging and expiring selection | `test_company_search.py`, `test_client_choice.py` |
| Initial net amounts, service choice, repeated/multi-source history, quantity approval | `test_initial_lines.py` |
| Existing-preview amount/price/VAT/description edits and source drift | `test_preview_overrides.py` |
| Bot confirmation/recovery/receipt/delivery | `test_invoice_workflow.py`, `test_webhook.py` |
| Voice confidence/download/retry and external failure bounds | `test_voice.py`, `test_failures.py` |
| Windows process/tunnel ownership and Linux control/config guards | `test_demo_runtime.py`, `test_server_runtime.py` |
| Optional confirmed-operation durability, multi-process claims and prospective write-schema pin | `test_operations.py`, `test_firstbit_write_schema.py`; admission/proof limits in [PRODUCTION_OPERATION](firstbit/PRODUCTION_OPERATION.md) |
| Mock renderer/embedded fonts | `test_mock_pdf.py` |

For a focused change run the relevant subset, then the full suite and relevant offline scripts. Expand to live checks only when needed and authorized. Never fuzz production or test a reader's permissions by attempting mutations. Test coverage does not prove FirstBit transactional semantics.

## Dated latest verification

Production-milestone preparation, **2026-10-31**, after the documentation audit: full local suite **609 passed in 67.48s**. Focused Linux core durability/schema/OneC checks: **36 passed**, isolated/no credentials, live runtime unchanged. These are synthetic proofs. Fresh FirstBit GET discovery passed; no production create/post/native PDF/Telegram document E2E occurred. Current checkpoint/remaining contracts: [production plan](../.agent/plans/production-invoice-operation.md).

Documentation audit, **2026-10-31**, local working tree including pre-existing uncommitted server deployment files:

- Full `python -m pytest -q`: **579 passed in 58.28s**.
- Offline smoke/demo/dependency and documentation integrity results are recorded in [audit report](context-audits/_REPO_AUDIT.md).
- No production contact, paid AI or Telegram/SSH side effects during this audit. Source/config/test hashes are checked unchanged from task start; existing dirty changes belong to earlier work.

Last recorded deployment verification, **2026-10-30**, from private deployment evidence and completed deployment plan:

- Linux Python 3.12, dedicated non-root user: 579 tests passed; offline readonly smoke passed with 96 synthetic GETs/four mocked AI calls; pip check passed.
- Actual FirstBit GET-only prepare/refresh reached InvoicePreview, no mutation/PDF.
- Two-service owner-input rehearsal: real AI + FirstBit reached real preview; Telegram/choices were simulated in isolation. It is not an actual human click sequence.
- Synthetic OGG/Opus -> real STT/LLM -> FirstBit -> preview passed on server; not human voice. Complex audio/formulations can still require clarification; financial confidence guards were retained.
- Actual public HTTPS operator requests delivered Telegram responses, including company-choice buttons; this proves real transport/provider progress, not automatic invoice completion for every wording.
- Service enabled, one loopback worker, private ENV/code permissions, own log namespace, other service lifecycles unchanged. Synthetic upstream failure confirmed Telegram-secret redaction. Server readiness matched the webhook and queue was zero then.

Historical execution plans hold earlier scoped results with superseded counts. They must not override this current verification guide or be used as commands to repeat paid/production work. Private raw artifacts remain local; no customer identifiers or full response dumps belong here.

## Before any later real write

Read-only verification is only the first layer. Remaining milestones are owned by [PROJECT_CONTEXT](PROJECT_CONTEXT.md); exact transactional/recovery guarantees by [onec-contract](onec-contract.md); admission checklist by [SECURITY](SECURITY.md). They require fresh evidence and a separate approved plan/target, not changing the current write flag.


Native adapter regressions also cover supplier registration ownership/effective period/schema drift, legacy frozen read-back without new write permission, global linked-record pagination/wrong-party conflicts, dedicated Generate action/one-shot acknowledgement, lifecycle flag normalization and conditional TaxInvoice posting. Recovery tests intentionally leave uncommitted unknown outcomes blocked; no blind retry is a success criterion.

**2026-12-18 — explicit VAT profiles.** Targeted offline checks: Developer 240 passed and final 23 passed (including mocked Telegram voice); independent Supervisor 25 passed, covering the three distinct profiles, current accounting mapping, initial/edited previews, legacy confirmed draft replay and duplicate protection. Fresh FirstBit metadata/catalog/Invoice/Tax Invoice GETs and current accounting register verified 21/21 sampled actual service/entity groups. Matching posted linked Out of Scope examples were observed; the exact Export linked Tax Invoice generation remains unverified in production. No real create/post/PDF action or human Telegram end-to-end run was performed. Details: [ExecPlan](../.agent/plans/explicit-vat-profiles.md).

**2026-12-19 - per-service VAT in the Telegram catalogue builder.** Offline affected-suite run passed 184 tests (`test_preview_overrides.py`, `test_firstbit_write.py`, `test_builder_store.py`, `test_tax_profiles.py`, `test_firstbit_production.py`). Subsequent targeted tests cover the stale button's recovery guidance, explicit prior tax requests, typed checkpoint compatibility and mixed tax rows. Independent Supervisor verified 9 builder/checkpoint tests and 1 synthetic webhook-to-PDF test. The synthetic webhook uses the actual Telegram handlers, including a restart before tax selection, stale and repeated callbacks, one create/post/linked Tax Invoice/PDF and exact per-row VAT references. Preview edits preserve other row data. Provider transport and native finance/PDF are simulated. Human Telegram validation and real mixed Export tax-document generation remain production verification. [ExecPlan](../.agent/plans/builder-tax-selection.md).

**2026-12-20 — builder VAT release.** Commit `853d864` deployed after 185 local affected-suite tests passed and independent Supervisor `/root/review` passed 210 targeted tests. Deployment verified all application hashes, compatibility of 27 saved operations and zero existing builder checkpoints, and public and local health in `firstbit_write` mode. The service restarted with confirmed-operation startup replay disabled. No real FirstBit create/post/PDF or human Telegram scenario was run during this release.

**2026-12-20 — current-accounting standalone Invoice investigation and local implementation.** A user-authorized native Fill rollback confirmed current issuer/contract defaults and an empty payment version before save. Exactly one explicitly approved unposted OData draft was saved with the version omitted. Independent GET confirmed a newly allocated, uniquely referenced active version with the exact payment schedule, matching financial fields, and no linked TaxInvoice. The provider normalized `TaxInvoiceIsRequired` to false for the pure Out of Scope draft. No posting, TaxInvoice generation or PDF was performed. The local current-accounting policy was independently reviewed; focused checks passed after duplicate-guard and issuer-routing repairs (65 and 21 tests in the independent runs). The broader affected run reported 205 passed before the final narrow repairs. Full offline run reported 1055 passed, 3 skipped and 7 failed; three text failures reproduced on unchanged HEAD, three UI tests lacked Playwright, one POSIX-mode assertion failed on Windows. A reviewed issuer-default map is required for activation. Pure Out of Scope/Export native linked TaxInvoice generation remains unverified. [Current-accounting plan](../.agent/plans/standalone-invoice-current-accounting.md), [one-draft evidence](../.agent/plans/standalone-one-draft-probe.md).

**2026-12-20 - issuer defaults follow-up.** The user supplied native Fill rollback evidence for all 21 issuer scopes; 11 returned an empty Emirate, which is preserved as a valid configured value. Seven returned NotTaxableByVAT and one had no default bank; the new taxable standalone policy is limited to verified taxable issuer settings with a valid bank. Focused offline `tests/test_firstbit_standalone.py` passed 7 tests, including empty Emirate in review, exact frozen payload and synthetic draft readback/restart. No new financial operation was performed in this follow-up.

**2026-12-20 — current-accounting standalone rollout.** Commit `32a748e` activated 13 independently reviewed taxable issuer defaults (301 active AED default-contract companies in the dated census). Seven non-taxable issuer scopes and one missing-bank scope were excluded from the new policy; existing routing is preserved for unconfigured issuers. Foreign-currency conversion remains outside the supported current-accounting policy. Rollout verified exact app hashes, local/public health, unchanged snapshots of 27 journal operations and zero builder checkpoints, with startup replay disabled. A real deployed GET-only smoke using an HTTP transport that rejects mutation passed VAT 5%, Out of Scope and Export previews with exact totals, identical refresh and the existing one-shot draft duplicate block (353 GETs, zero POSTs, exit 0). The previously approved draft remains unposted; no further creation, TaxInvoice generation or PDF action was performed. Pure Out of Scope/Export linked native TaxInvoice behavior remains unverified.

**2026-12-20 — Export readback correction.** GET-only reconciliation of a confirmed current-accounting Export operation found exactly one unposted marker-matched draft with a provider-normalized TaxInvoiceIsRequired value of false. The payment version and inventory display checks passed. Current-accounting reconciliation now shares the established native production lifecycle-flag comparison. Offline `tests/test_firstbit_standalone.py tests/test_firstbit_production.py` passed 33 tests, including synthetic resumption from the create-started journal phase, a financial mismatch block, and a single Invoice/TaxInvoice/PDF chain across restart and replay. Native generation for pure Export remains unverified in live operation at the time of this correction.

**2026-12-21 — live confirmed Export recovery.** Commit `3969a7c` passed independent Supervisor review (33 targeted tests, `git diff --check`) and was pushed and activated with exact hashes for all 34 application modules, healthy public endpoint and unchanged frozen payload/digest snapshots for 28 operations. The existing user-confirmed pure Export Invoice was reconciled and posted through the normal native pipeline, its linked TaxInvoice was generated and verified posted, and the standard PDF was delivered to the confirming Telegram user. The durable journal reached `pdf_ready / posted / delivered`; there was one create claim, one post claim and one tax-generation claim. No second Invoice was created. The earlier separately approved Out of Scope draft was outside this recovery. Pure Out of Scope live posting and the unverified issuer/currency scopes remain separate coverage limitations.
