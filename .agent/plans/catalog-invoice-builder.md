# Catalogue invoice builder

## Goal and scope
New production requests without explicit services select the company, then select services from the complete paged catalogue. Each selection requests unit net price then quantity. The user completes composition, reviews the full preview and explicitly confirms the existing Invoice/TaxInvoice/PDF workflow.

## Evidence and invariants
The current provider creates standalone invoices. Historical rows still provide validated accounting references, UOM and VAT; user-entered prices and quantities replace historical values before a visible preview. No guessed accounting defaults, new metadata pin or write endpoint is introduced. Services without supported history fail closed. Full independence from historical accounting evidence is not implemented.

## Ownership and schema
Bot owns process-local typed builder state; FirstBit exposes typed catalogue GET results. Existing service initial overrides, review digest, journal and native production workflow remain authoritative. No durable snapshot schema changes.

## Failure/recovery and side effects
Stale/cross-user callbacks fail; invalid numeric input keeps the current stage. Until composition is complete no preparation or accounting mutation occurs. Until preview confirmation no create/post occurs. Deployment restarts only this service, invalidating process-local previews. Keep the previous release for rollback.

## Security
Existing dedicated integration account, protected ENV, verified TLS and approved schema remain required. Catalogue records are displayed locally, never passed to the AI. Production checks are GET-only; no unspecified customer financial test.

## Verification and rollout
Test full selection/price/quantity/preview sequence, stale callbacks and invalid values, catalogue pagination; run existing related suites and Linux regression checks. Stage source, verify, activate service, check health, commit.

## Progress
Implemented typed builder and live paged catalogue. Synthetic application tests verify company selection, explicit price/quantity, invalid zero quantity, stale buttons, all catalogue pages and controlled confirmation/restart. Linux full suite: 845 passed, four previously reproduced baseline failures. Real GET-only catalogue check returned 311 services; no financial mutation. Activated 20261110-catalog-builder; previous release retained for rollback. Protected deep check returned READY, webhook matched, queue zero, writes=false; local/public health passed after project-only restart. Historical accounting dependency remains explicit.
