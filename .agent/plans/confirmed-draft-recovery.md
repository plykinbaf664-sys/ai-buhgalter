# Automatic recovery of confirmed FirstBit drafts

## Goal

A verified draft can finish after the native editing lock clears, using the original human confirmation and document reference. A repeated request can identify the pending draft without offering a duplicate confirmation.

## Evidence and scope

The existing SQLite journal owns the frozen request, provider-send claims and delivery state. The supplied production evidence identifies a same-publication `/logForm` preflight message with exact `Title` and `ErrorMessage` for another session editing the data, with no posting or generation send claim. This change recognizes the lock locally, aborts that native request, closes the browser and schedules reconciliation. Unknown preflights keep the existing blocked behavior. No browser action accepts an editing takeover.

## Safety and recovery

- Use the existing dedicated reader/writer account, protected environment secrets and verified TLS. No account, permission, credential rotation or transport changes are needed.
- Preserve the existing InventoryExpense and TaxInvoice reconciliation fields, source relationship, content digest, supplier and metadata pin described in [production operation](../../docs/firstbit/PRODUCTION_OPERATION.md). The change adds no OData entities, fields or mutation methods and sends no provider data to AI. Confirmed snapshots remain immutable.
- Check journal ownership, delivery state and the frozen snapshot. Reconcile through authoritative reads on every attempt. Deleted, unknown or mismatched remote documents stop automatic recovery. Existing durable provider-send claims survive process interruption and prevent an uncertain operation from sending again. An exact pre-send lock leaves those claims untouched.
- Repeated equivalent requests use the same pending confirmation from reservation through posting and PDF, including a create intent with no locally observed Invoice. A distinct explicit invoice keeps its own confirmation and journal identity.
- Poll an exact lock or explicitly identified pre-dispatch native navigation/session/readiness failures with backoff from 30 seconds to a five-minute ceiling, while the confirmation remains eligible. The existing provider claim checks must remain clear to enter native preparation. Serialize provider attempts among pending operations and release the lock before each delay. Existing startup recovery and its opt-out remain in effect. Abort on process shutdown, completed delivery or permanent failure. Status logs use safe codes and exclude lock payloads, document presentation and URL.
- Production stop controls remain service shutdown, the startup replay opt-out and the existing admission switches. Reverting this change preserves the same journal schema, frozen identities and dispatch claims.

## Verification

Synthetic native protocol tests exercise exact lock classification and confirm that even a delayed financial callback cannot claim a send after a blocked preflight. Synthetic bot/journal tests cover extended backoff, restart, serialized provider calls, duplicate catalogue requests, ready reservations, unresolved create sends, and delivery uncertainty. Unknown, deleted and mismatched read-back leave the original operation without a repeat provider dispatch. No production traffic or external Telegram delivery is part of this change.

Live rollout b0369e996a29 is healthy. On 2026-12-08, the bot recognized the actual nested 1C edit-lock response on the selected confirmed Invoice and automatically resumed posting 33 seconds later on the same frozen operation. The next attempt reported a temporary native-form failure before any financial dispatch. The journal still showed only the original create claim. The final compatibility checks passed 32 focused native UI tests and independent review. No lock takeover was performed.

The subsequent production retry began automatically after approximately 63 seconds and again received the exact 1C editing lock. This attempt left the existing Invoice as a draft, with no Tax Invoice and no additional financial dispatch claim. The bot remains responsible for later retries.
