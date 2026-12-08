# Restore native posting for the confirmed December 8 Invoice

## Goal and evidence

The confirmed operation has one verified Invoice draft. It stopped at native posting before TaxInvoice generation. The production journal has a create claim and a posting intent, with no posting or generation provider-send claim. The two recent private posting artifacts record an unrecognized method. A browser probe with financial dispatch blocked found `UseRetentionOnSales` in `root.name` after the posting control was clicked. A current comparable 62-byte zero-argument settings RPC used empty `#param` and `param` arrays. The historical private HAR corroborates that encoding. A later guarded click produced a separate unrecognized `/logForm` error envelope without a posting mode. It remains blocked.

`app/firstbit_ui.py` gates the browser post request and `app/firstbit_production.py` binds the action to the confirmed source and the durable provider-send claim in `app/operations.py`. Keep posting in that path. `tests/test_firstbit_ui.py` exercises browser routing with synthetic requests.

## Scope and security

- Keep the dedicated writer account, protected environment secrets and existing rotation procedure. Use the trusted publication over verified TLS. This change requires the existing native post right for the verified document.
- No new OData entities or fields. Existing InventoryExpense read-back checks the frozen draft and revision, and Document_TaxInvoice read-back verifies the linked result. The consumed field lists and metadata drift stop conditions are owned by [Production Operation](../../docs/firstbit/PRODUCTION_OPERATION.md).
- No AI data changes. Keep raw native wire and production identities in ignored private evidence only. Use synthetic identities in tests.
- Keep the per-document check and durable claim immediately before dispatch. A blocked preflight can resume through the existing `/retry` flow. An ambiguous dispatched mutation requires read-back. A verified posted document skips posting. Keep the one existing Invoice and the existing operation record throughout recovery.
- No public model, provider endpoint, journal, or mutation method changes. If rollback is required, restore code only. Disable the existing production write capability or stop the writer if the action cannot be safely bounded. Preserve the journal, provider claims and financial records.
- The candidate recognizes only the zero-argument `UseRetentionOnSales` envelope during Invoice posting preparation. It requires the configured publication origin, a native endpoint beneath that publication, and both `#param` and `param` as empty arrays. Missing markers, duplicate members, added action data, arguments and other origins stay blocked. Rejections of this named preflight record only allowlisted member names and parameter types/counts. The exact target envelope and the subsequent live posting command still require verification.

## Verification and rollout

- [x] Reproduce the local focused baseline and identify environment-only failures.
- [ ] Identify the complete preparation envelope and the subsequent posting command with financial dispatch blocked.
- [x] Verify the candidate shape and negative cases with synthetic routing tests.
- [ ] Independently review the diff and run focused checks before any rollout.
- [ ] Reconcile the same operation before any separately authorized production continuation. Confirm posting, linked TaxInvoice and PDF delivery independently.

Production hotfix 43a7644dd442 was activated with a healthy service and startup replay disabled. The guarded native probe confirmed the existing draft's separate editing lock in another 1C session. No Invoice posting, Tax Invoice generation, or PDF delivery was attempted during the rollout.
