# Add services to preview and linked Tax Invoice

## Goal
Accept explicit additions to an existing preview and carry every added line through a confirmed Invoice and linked TaxInvoice/PDF on the production code path.

## Current repository evidence
`IntentDraftMutation(add)` and `apply_draft_mutations` already exist. `FirstBit._resolve_selected_lines_basis` resolves added catalog services against live historical rows. `FirstBitWrite._plan` requires matching accounting references and VAT, and `FirstBitProduction` executes the linked TaxInvoice. Focused tests cover preview additions but not the full production adapter with an added line.

## External evidence
Production status and fresh GET checks will be recorded during rollout. No customer data, provider IDs or metadata dump enters Git.

## Scope
Make explicit `Добавь` line requests deterministic when fully specified. Prove added rows reach the frozen Invoice payload and linked TaxInvoice verification. Preserve the existing historical accounting basis requirement; unsupported new catalog items must receive a clear clarification or write blocker.

## Invariants
No LLM supplied provider ID or financial default. New row quantity/price/tax must be literal user values or verified history. Preview edit revokes old confirmation; only a new explicit confirmation authorizes creation. Journal and digest bind all rows. Unknown/ambiguous service, supplier, source, accounting references, tax or arithmetic blocks. Never retry uncertain create/post/generate blindly.

## Proposed changes by module
`app/ai.py`: bounded explicit add parser, with fallback to existing model path for other forms. Existing typed mutation/FirstBit/TaxInvoice ownership stays in place. Tests: bot preview and production adapter full execution with added rows, plus fail-closed cases.

## Domain/schema and provider/API contract
No public schema or endpoint change planned. Current catalog and historical GETs remain authoritative. Writer uses the existing approved schema and unchanged native create/post/generate/PDF methods.

## Side effects and failure/recovery
Offline tests use synthetic transports only. Production validation uses GET/readiness without a financial mutation unless a specifically reviewed customer target is available. Deployment switches only the project release/unit, preserving journal and prior release for rollback. Restart discards process-local previews.

## Verification and rollout
Focused tests, full Linux suite, prior-release comparison for existing failures, staged release, local/public health, then commit. Report actual financial contact and limits.

## Progress
- [x] Inspect current add/write/tax ownership
- [x] Implement and test: focused synthetic suites 163/163 locally
- [x] Stage and verify Linux release: full suite 843 passed, four prior-release failures; deep READY, writes=false
- [x] Activate and verify local/public health
- [x] Commit reviewed source, tests and documentation

## Result
Activated `/srv/ai-buhgalteria/releases/20261110-add-preview-tax` on 2026-11-10. Local/public health returned firstbit_write; only the project unit restarted. Prior release `/srv/ai-buhgalteria/releases/20261110-numbered-preview` remains the rollback target. No production accounting mutation was attempted.
