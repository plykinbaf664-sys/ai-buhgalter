# Isolate FirstBit native browser sessions

## Goal and evidence

The production provider must finish an active OData stream before it opens a native browser. Independent OData calls must wait until the native action closes its browser. Existing exact OData guards run inside the exclusive window before the browser opens. The production operation documentation records that OData traffic can invalidate an open native web session. Native print currently returns without closing the browser, exposing the verified form to subsequent OData traffic.

## Scope

- Give the production HTTP client and the four native actions one per-provider asynchronous gate. Authorize only the action's own preflight callback to enter OData while the native window holds the gate.
- Close the bot's own print context on success, failure, and cancellation. Keep the existing context shutdown, Playwright stop, and private temporary-profile cleanup sequence. Keep dispatch routes installed and abort late requests during shutdown.
- Give context close and driver stop five seconds each. Reject both OData and native work while cleanup is pending. If neither shutdown succeeds, preserve the owned browser state and quarantine the provider until the worker restarts. A successful shutdown releases the quarantine and cleans the bot's temporary profile.
- A browser unload may send unverified native commands. Use existing context shutdown and allow the provider to manage server-side session expiration.
- The existing single worker has one production provider. Gate waits use the caller's existing deadlines. A waiting request can time out during a long native action.

## Security and invariants

- Use the existing dedicated writer identity, existing native rights, verified TLS, and the current protected environment secrets and rotation process. No endpoint or grant changes are required.
- The OData EntitySets and accessed fields stay with the existing readers and writers in [Production Operation](../../docs/firstbit/PRODUCTION_OPERATION.md) and [Read-only Pipeline](../../docs/firstbit/READONLY_PIPELINE.md). This plan only changes transport scheduling.
- Keep metadata pin validation, frozen basis and exact document/revision checks, durable dispatch claims, authoritative read-back, and unknown-outcome recovery. No new mutation methods or AI data exposure.
- Keep native and provider logs in their current locations and retain redaction and private storage. Rollback restores only the previous code. Stop operational writes using the existing write-disable control or stop the writer if isolation or cleanup fails in production. Preserve the journal and provider records.

## Verification and progress

- [x] Inspect production native call sites, OData stream boundaries, and browser cleanup.
- [x] Implement the transport gate, trusted preflight scheduling, and print cleanup.
- [x] Run synthetic adapter and cleanup tests for streaming concurrency, cancellation, recovery, and existing lifecycle behavior. The seventeen focused cases pass, including stalled and failed shutdown. Three existing browser tests require Playwright, which is absent from the local environment.
- [ ] Obtain independent verification before considering a separately authorized rollout.
