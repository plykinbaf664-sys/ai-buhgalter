# Recognize the native controller posting transport

## Evidence / objective
Live non-mutating dispatch probes found form::forceLockProperties followed by
root.prm.name=controller::write, param[0].Property WriteMode=Posting on /logForm.
The old recognizer watched root.name=FormPost on forms/modules/cmi only, missing
this actual posting transport and its response/dispatch claim. Probes blocked
the financial request before transmission. No PDF test is authorized this turn.

## Change / security
Decode only complete JSON root-member prefixes; never eval the 1C wire format
(later members can contain bare undefined). Recognize controller::write as posting
only for one exact WriteMode=Posting property. All other controller writes remain
unrecognized and blocked. Include logForm in the pre-dispatch guard, allow only
the observed form::forceLockProperties read preparation. Existing claim, rejected
session proof, schema, readback, operation snapshot and trusted-origin rules stay.
No new OData entity/field or AI data. Existing ENV account/TLS; private wire
evidence stays ignored. Existing source state must be reconciled before retry.

## Validation / deployment
Synthetic parser/dispatch tests for both native transport forms, Save/ambiguous
mode and nested spoof rejection. Live before_send guard abort proves claim
recognition without posting. No PDF generation/delivery tests. Deploy with startup
recovery suppressed for this restart so the user can test the existing operation;
retain journal/ENV. Roll back code only, never journal/financial state.

## Progress
- [x] Production request discovery with financial requests blocked.
- [x] Implementation; 10 focused Linux tests passed. Real current form reached
  before_send exactly once; the diagnostic aborted before financial dispatch.
- [x] Deployed `20261111-controller-post`, public/local health OK, service active.
  Startup recovery suppressed for this process with a temporary runtime override,
  then override removed without restart. No PDF or actual posting test executed.

## Result
Both posting wire formats now share the durable dispatch guard and response
handling. The previously unrecognized logForm controller request is demonstrated
against the real form with transmission blocked. User can continue the existing
confirmed operation via /retry; financial completion is not claimed from this
non-mutating proof. Details and deployment flag: VERIFICATION/SERVER_DEPLOYMENT.
