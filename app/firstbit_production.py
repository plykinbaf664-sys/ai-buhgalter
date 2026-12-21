"""Existing FirstBit writer plus native UI finalization/printing and OData authority."""
import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime,time
from pathlib import Path
from uuid import UUID

import httpx

from app.domain import BackendFailure, InvoiceConflict, PdfDocument, TaxInvoiceReference, TaxInvoicePdf, TaxPdfProvenance, WritesDisabled, AccountingReference, InvoicePreview
from app.firstbit import FirstBitSessionCleanupUnavailable
from app.firstbit_write import FirstBitWrite, execution_schema, _canonical
from app.firstbit_write_schema import WriteSchema
from app.firstbit_tax import find_tax_record, inspect_tax_schema, read_tax_operation, registration_schema, supplier_registration


def legacy_execution_schema(raw):
    source=execution_schema(raw)
    tax_sha256,tax_vat_field=inspect_tax_schema(raw)
    if tax_vat_field!=source.vat_price_field:raise BackendFailure('firstbit_tax_schema_mismatch')
    combined=hashlib.sha256((source.sha256+':'+tax_sha256).encode()).hexdigest()
    return source.model_copy(update={'sha256':combined})


def full_execution_schema(raw):
    legacy=legacy_execution_schema(raw)
    combined=hashlib.sha256((legacy.sha256+':'+registration_schema(raw)).encode()).hexdigest()
    return legacy.model_copy(update={'sha256':combined,'legacy_sha256':legacy.sha256})


class _FirstBitSessionClient(httpx.AsyncClient):
    """Keep the production OData streams outside exclusive native windows."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.session_lock = asyncio.Lock()
        self._check_context = ContextVar('firstbit_native_preflight', default=None)
        self._active_check = None
        self.ui = None

    def require_safe_session(self):
        if getattr(self.ui, 'session_cleanup_blocked', False):
            raise FirstBitSessionCleanupUnavailable()

    async def run_preflight(self, check):
        # bounded_request runs stream() in a child task via wait_for. Use an
        # expiring capability so only this trusted callback can reenter.
        permission = object()
        self._active_check = permission
        token = self._check_context.set(permission)
        try:
            await check()
        finally:
            self._active_check = None
            self._check_context.reset(token)

    @asynccontextmanager
    async def stream(self, *args, **kwargs):
        permission = self._check_context.get()
        guard = (
            nullcontext() if permission is not None and permission is self._active_check
            else self.session_lock
        )
        async with guard:
            self.require_safe_session()
            async with super().stream(*args, **kwargs) as response:
                yield response


class FirstBitProduction(FirstBitWrite):
    _client_type = _FirstBitSessionClient
    posting_enabled=True
    native_pdf_available=True
    requires_tax_invoice=True
    generation_send_claimed_at_dispatch=True
    posting_send_claimed_at_dispatch=True

    def __init__(self,settings,*,journal,schema_sha256,ui,transport=None):
        if ui is None:raise WritesDisabled()
        if transport is None:
            transport=httpx.AsyncHTTPTransport(retries=0,trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=0))
        super().__init__(settings,journal=journal,schema_sha256=schema_sha256,transport=transport)
        self.ui=ui
        self._client.ui = ui

    async def aclose(self):
        async with self._client.session_lock:
            try:await self.ui.aclose()
            finally:await super().aclose()

    async def _native_action(self, action, before_action, *args, **kwargs):
        async def check():
            await self._client.run_preflight(before_action)

        async with self._client.session_lock:
            self._client.require_safe_session()
            return await action(*args, check, **kwargs)

    async def _schema(self) -> WriteSchema:
        raw=await self._get('$metadata',metadata=True)
        return full_execution_schema(raw).require_approved(self.schema_sha256)

    def _require_current_review(self,basis):
        if basis.preview.execution_review is None or basis.preview.execution_review.schema_sha256!=self.schema_sha256:raise WritesDisabled()

    def _frozen_readback_payload(self,basis,schema):
        review=basis.preview.execution_review
        if review is None:raise WritesDisabled()
        if review.schema_sha256==self.schema_sha256:return self._frozen_payload(basis)
        # A compatible older confirmed snapshot can reconcile already-created
        # documents without rewriting its digest. It cannot authorize a mutation.
        if basis.preview.write_blocker or review.schema_sha256!=schema.legacy_sha256:
            raise WritesDisabled()
        payload=self._payload(basis.preview,review,basis.client_id)
        if hashlib.sha256(_canonical(payload)).hexdigest()!=review.payload_sha256:raise InvoiceConflict()
        return payload

    async def _registration(self,preview):
        return await supplier_registration(self,UUID(preview.historical_proposal.entity_id),
            datetime.combine(preview.invoice_date,time()))

    async def _prepare_preview(self,preview):
        _,registration=await self._registration(preview)
        issuer=preview.issuer.model_copy(update={'tax_number':registration.TRNVAT})
        return InvoicePreview(**{**preview.model_dump(),'issuer':issuer})

    async def _plan(self,preview,client_id,*,schema=None,explicit_tax_lines=()):
        review=await super()._plan(preview,client_id,schema=schema,explicit_tax_lines=explicit_tax_lines)
        link,registration=await self._registration(preview)
        if preview.issuer.tax_number!=registration.TRNVAT:raise InvoiceConflict()
        refs=(AccountingReference(role='issuer:vat_registration',reference_id=str(registration.Ref_Key),
                label='VAT registration'),
            AccountingReference(role='issuer:vat_period',reference_id=str(registration.Ref_Key),
                label='VAT effective period'))
        return review.model_copy(update={'references':(*review.references,*refs),
            'evidence_sha256':hashlib.sha256((review.evidence_sha256+link.model_dump_json()+registration.model_dump_json()).encode()).hexdigest()})

    async def ensure_posted(self,basis,invoice,operation_id):
        self._require_current_review(basis)
        stored=self.journal.get(operation_id)
        if stored is None or stored.prepared.basis!=basis:raise WritesDisabled()
        current=await self._remote(basis,operation_id)
        if current is None or current.document_id!=invoice.document_id:raise InvoiceConflict()
        if current.posted:return current
        if current!=invoice:raise InvoiceConflict()
        async def before_action():
            schema=await self._schema()
            _,registration=await self._registration(basis.preview)
            if registration.TRNVAT!=basis.preview.issuer.tax_number:raise InvoiceConflict()
            if await self._remote(basis,operation_id,schema=schema)!=current:raise InvoiceConflict()
        async def before_send():
            self.journal.claim_provider_request(operation_id,'post')
        async def on_rejected():
            self.journal.reject_native_post_before_application(operation_id,'post')
        for attempt in range(2):
            try:
                await self._native_action(self.ui.post_document,before_action,'InventoryExpense',
                                          UUID(current.document_id),current.number,
                                          before_send=before_send,on_rejected=on_rejected)
                break
            except BackendFailure as error:
                if attempt or str(error)!='firstbit_ui_session_unavailable':
                    raise
        posted=None
        schema=await self._schema()
        for attempt in range(12):
            posted=await self._remote(basis,operation_id,schema=schema)
            if posted is not None and posted.posted:break
            await asyncio.sleep(.5)
        if posted is None or not posted.posted or posted.document_id!=current.document_id:
            raise BackendFailure('firstbit_post_uncertain')
        return posted

    async def read_tax_operation(self,basis,source,operation_id):
        schema=await self._schema()
        return await read_tax_operation(self,basis,source,operation_id,vat_field=schema.vat_price_field)

    async def ensure_tax_invoice(self,basis,source,operation_id):
        self._require_current_review(basis)
        schema=await self._schema()
        current=await self._remote(basis,operation_id,schema=schema)
        if current!=source or not current.posted:raise InvoiceConflict()
        existing=await find_tax_record(self,basis,source,schema.vat_price_field)
        if existing is not None:
            return TaxInvoiceReference(document_id=str(existing.Ref_Key),source_document_id=source.document_id)
        async def before_action():
            fresh=await self._schema()
            _,registration=await self._registration(basis.preview)
            if registration.TRNVAT!=basis.preview.issuer.tax_number:raise InvoiceConflict()
            if await self._remote(basis,operation_id,schema=fresh)!=source:raise InvoiceConflict()
            if await find_tax_record(self,basis,source,fresh.vat_price_field) is not None:raise InvoiceConflict()
        async def before_send():
            self.journal.claim_provider_request(operation_id,'generate_tax')
        async def on_rejected():
            self.journal.reject_tax_generation_before_application(operation_id)
        await self._native_action(self.ui.generate_tax_invoice,before_action,
                                  UUID(source.document_id),source.number,
                                  before_send=before_send,on_rejected=on_rejected)
        created=None
        schema=await self._schema()
        for attempt in range(12):
            created=await find_tax_record(self,basis,source,schema.vat_price_field)
            if created is not None:break
            await asyncio.sleep(.5)
        if created is None:raise BackendFailure('firstbit_tax_generate_uncertain')
        return TaxInvoiceReference(document_id=str(created.Ref_Key),source_document_id=source.document_id)

    async def ensure_tax_posted(self,basis,invoice,operation_id):
        self._require_current_review(basis)
        stored=self.journal.get(operation_id)
        if stored is None or stored.invoice is None:raise WritesDisabled()
        schema=await self._schema()
        source=await self._remote(basis,operation_id,schema=schema)
        if source is None or not source.posted:raise InvoiceConflict()
        current=await find_tax_record(self,basis,source,schema.vat_price_field)
        if current is None or str(current.Ref_Key)!=invoice.document_id:raise InvoiceConflict()
        if current.Posted:return TaxInvoiceReference(document_id=invoice.document_id,source_document_id=source.document_id)
        if current.DataVersion!=invoice.revision:raise InvoiceConflict()
        async def before_action():
            schema=await self._schema()
            fresh=await find_tax_record(self,basis,source,schema.vat_price_field)
            if fresh!=current:raise InvoiceConflict()
        async def before_send():
            self.journal.claim_provider_request(operation_id,'post_tax')
        async def on_rejected():
            self.journal.reject_native_post_before_application(operation_id,'post_tax')
        for attempt in range(2):
            try:
                await self._native_action(self.ui.post_document,before_action,'TaxInvoice',
                                          UUID(invoice.document_id),invoice.number,
                                          before_send=before_send,on_rejected=on_rejected)
                break
            except BackendFailure as error:
                if attempt or str(error)!='firstbit_ui_session_unavailable':
                    raise
        posted=None
        schema=await self._schema()
        for attempt in range(12):
            posted=await find_tax_record(self,basis,source,schema.vat_price_field)
            if posted is not None and posted.Posted:break
            await asyncio.sleep(.5)
        if posted is None or not posted.Posted or str(posted.Ref_Key)!=invoice.document_id:
            raise BackendFailure('firstbit_tax_post_uncertain')
        return TaxInvoiceReference(document_id=invoice.document_id,source_document_id=source.document_id)

    async def get_tax_invoice_pdf(self,invoice):
        # A business basis can have several independent confirmed operations.
        # The verified Tax Invoice reference uniquely identifies its operation.
        stored=self.journal.get_by_tax_document(invoice.document_id)
        if stored is None or stored.tax is None or stored.tax.invoice!=invoice:raise InvoiceConflict()
        operation_id=stored.prepared.operation_id
        basis=stored.prepared.basis
        source=await self._remote(basis,operation_id)
        if source is None or not source.posted or source.document_id!=invoice.source_document_id:raise InvoiceConflict()
        uses_registration_trns = False
        async def before_action():
            nonlocal uses_registration_trns
            schema=await self._schema()
            current=await find_tax_record(self,basis,source,schema.vat_price_field)
            if current is None or not current.Posted or str(current.Ref_Key)!=invoice.document_id or current.DataVersion!=invoice.revision:
                raise InvoiceConflict()
            uses_registration_trns = uses_registration_trns or current.uses_registration_trns(schema.vat_price_field)
        content=await self._native_action(self.ui.print_tax_invoice,before_action,
                                          UUID(invoice.document_id),invoice.number)
        pdf=TaxInvoicePdf(content=content,provenance=TaxPdfProvenance(document_id=invoice.document_id,
            source_document_id=source.document_id,document_revision=invoice.revision,
            print_manager='Document.TaxInvoice',template='TaxInvoiceLandscapeEN'))
        await before_action()  # Bind the downloaded artifact to the still-current document.
        expected_trns = (basis.preview.issuer.tax_number, basis.preview.recipient.tax_number) if uses_registration_trns else None
        self._verify_native_pdf(pdf, invoice, expected_trns=expected_trns)
        self._archive_native_pdf(operation_id, pdf, {'invoice_ref':source.document_id,
            'tax_invoice_ref':invoice.document_id,'tax_revision':invoice.revision})
        return pdf

    async def get_source_invoice_pdf(self,basis,source,operation_id):
        stored=self.journal.get(operation_id)
        if (stored is None or stored.prepared.basis!=basis or stored.invoice!=source or not source.posted
                or stored.tax is None or stored.tax.phase!='not_required'
                or not all(line.tax.treatment=='outside_scope' for line in basis.preview.lines)):
            raise InvoiceConflict()
        async def before_action():
            fresh=await self._schema()
            _,registration=await self._registration(basis.preview)
            if registration.TRNVAT!=basis.preview.issuer.tax_number:raise InvoiceConflict()
            if await self._remote(basis,operation_id,schema=fresh)!=source:raise InvoiceConflict()
            if await find_tax_record(self,basis,source,fresh.vat_price_field) is not None:raise InvoiceConflict()
        content=await self._native_action(self.ui.print_invoice,before_action,
                                          UUID(source.document_id),source.number)
        pdf=PdfDocument(content=content)
        await before_action()
        self._verify_source_pdf(pdf,source)
        self._archive_native_pdf(operation_id,pdf,{'invoice_ref':source.document_id,
            'invoice_revision':source.revision,'print_manager':'Document.InventoryExpense','template':'InvoiceEN'})
        return pdf

    def _archive_native_pdf(self,operation_id,pdf,provenance):
        archive=self.journal.path.parent/'native-pdf'
        if archive.is_symlink():raise BackendFailure('firstbit_pdf_private_path')
        archive.mkdir(mode=0o700,exist_ok=True)
        artifact=archive/(operation_id+'.pdf')
        if artifact.is_symlink():raise BackendFailure('firstbit_pdf_private_path')
        temporary=archive/(operation_id+'.tmp')
        if temporary.is_symlink():raise BackendFailure('firstbit_pdf_private_path')
        temporary.write_bytes(pdf.content);temporary.chmod(0o600);temporary.replace(artifact)
        manifest=archive/(operation_id+'.json')
        if manifest.is_symlink():raise BackendFailure('firstbit_pdf_private_path')
        manifest.write_text(json.dumps({'operation_id':operation_id,**provenance,
            'sha256':hashlib.sha256(pdf.content).hexdigest(),'path':str(artifact)}))
        manifest.chmod(0o600)

    @staticmethod
    def _verify_source_pdf(pdf,invoice):
        import pymupdf
        try:
            with pymupdf.open(stream=pdf.content,filetype='pdf') as document:
                if not 1<=len(document)<=20 or document.is_encrypted:raise ValueError()
                if any(page.rect.height<=page.rect.width for page in document):raise ValueError()
                text=' '.join(' '.join(page.get_text().split()) for page in document).casefold()
                title_lines=[' '.join(line.split()).casefold() for line in document[0].get_text().splitlines()]
                if (not invoice.number or not re.search(r'(?<!\w)'+re.escape(invoice.number.casefold())+r'(?!\w)',text)
                        or 'commercial invoice' not in title_lines or 'tax invoice' in text or 'out of scope' not in text):
                    raise ValueError()
        except Exception:
            raise BackendFailure('firstbit_native_pdf_provenance_mismatch') from None

    @staticmethod
    def _verify_native_pdf(pdf, invoice, *, expected_trns: tuple[str | None, str | None] | None = None):
        import pymupdf
        try:
            with pymupdf.open(stream=pdf.content,filetype='pdf') as document:
                if not 1<=len(document)<=20 or document.is_encrypted:
                    raise ValueError()
                if any(page.rect.width<=page.rect.height for page in document):raise ValueError()
                text=' '.join(' '.join(page.get_text().split()) for page in document)
                if not invoice.number or invoice.number not in text or 'tax invoice' not in text.casefold():
                    raise ValueError()
                if expected_trns is not None:
                    # The first page prints the supplier and buyer TRNs in left and
                    # right cells on the same row. Text extraction omits an empty cell.
                    page = document[0]
                    words = page.get_text('words')
                    labels = [word for word in words if word[4] == 'TRN:']
                    row_tolerance = 1.5
                    if len(labels) != 2 or abs(labels[0][1] - labels[1][1]) > row_tolerance:
                        raise ValueError()
                    row_y = min(label[1] for label in labels)
                    row = sorted((word for word in words if abs(word[1] - row_y) <= row_tolerance),
                                 key=lambda word: word[0])
                    supplier_trn, buyer_trn = expected_trns
                    expected = ['TRN:', supplier_trn, 'TRN:']
                    if buyer_trn is not None:
                        expected.append(buyer_trn)
                    column_split = page.rect.x0 + page.rect.width * 0.4
                    if ([word[4] for word in row] != expected
                        or any(left[2] > right[0] for left, right in zip(row, row[1:]))
                        or row[1][2] > column_split or row[2][0] < column_split):
                        raise ValueError()
        except Exception:
            raise BackendFailure('firstbit_native_pdf_provenance_mismatch') from None
