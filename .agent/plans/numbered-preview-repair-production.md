# Numbered preview edit repair and production rollout

## Goal
Make explicit numbered preview edits work for the reported messages on the Linux bot.

## Current repository evidence
`app/intent.py` treated bare digit targets as service names. `app/ai.py` used the model for the reported explicit multi-line edit; production audit recorded `invalid_llm_response` on that update. Current server source hashes matched this checkout before changes.

## External evidence
Production journal on 2026-11-10: update 301036430 at 14:58:52 +04 failed during interpretation with `invalid_llm_response`; update 301036431 at 15:00:08 +04 parsed. No accounting mutation was logged for these updates. No raw messages, provider values or secrets are copied into Git.

## Scope and invariants
Only preview interpretation, row target resolution, tests and this release. The new literal grammar accepts a complete explicit edit plus numbered deletion list, or a numbered deletion list alone. Anything else follows existing interpretation. Confirmation remains separate; the service still refreshes history and tax and fails closed on inconsistency. The update changes display description, unit net price and explicit VAT rate while preserving the selected service ID.

## Domain/schema, provider/API, side effects
No public domain or provider contract change. No FirstBit write during verification. Production rollout copies reviewed source to a new release, runs offline checks, switches the project symlink and restarts only `ai-buhgalteria`; process-local previews then expire.

## Failure/recovery and verification
If tests or readiness fail, do not switch. If startup fails, restore the prior symlink and restart only this service. Existing confirmed-operation journal remains untouched. Focused offline tests cover the exact input, bare numeric model targets, and numbered deletions. Run the complete suite on Linux and GET-only health after restart. No real draft/post/PDF is attempted.

## Progress
- [x] Production audit and matching source hashes
- [x] Local focused tests
- [x] Linux release tests: focused 86/86 after final target extension; full candidate before that extension 838 passed, 4 baseline failures reproduced on prior release
- [x] Project-only cutover and local/public health

## Result
Activated `/srv/ai-buhgalteria/releases/20261110-numbered-preview` on 2026-11-10. The project service is active; local and public health report firstbit_write. No FirstBit financial mutation or Telegram replay occurred during verification. Restart invalidated process-local previews. Rollback target is `/srv/ai-buhgalteria/releases/51c042b-draft-flow`.
