"""Actual production OneC adapter against independent synthetic OData/native UI."""
import asyncio
from uuid import UUID

import httpx
import pytest

from app.domain import BackendFailure, WorkflowFailure
from app.firstbit import FirstBitSessionCleanupUnavailable, FirstBitSettings
from app.firstbit_production import FirstBitProduction, full_execution_schema
from app.firstbit_ui import FirstBitUI
from app.http import bounded_request
from app.operations import OperationJournal
from app.service import InvoiceService
from scripts.firstbit_fixture import ref
from test_firstbit_tax import TaxFixture, tax_record
from test_firstbit_write import prepare


class SyntheticNativeUI:
    def __init__(self,fixture,*,auto_posted=True):
        self.fixture=fixture;self.prepared=None;self.auto_posted=auto_posted
        self.posts=self.generates=self.tax_posts=self.prints=0
        self.fault=None;self.warms=[]
    async def aclose(self):pass
    async def warm_document(self,kind,reference,number):
        self.warms.append((kind,reference))
        if self.fault=='warm':
            self.fault=None
            raise TimeoutError('Synthetic pre-action login failure')
    async def post_document(self,kind,reference,number,before_action,*,before_send,on_rejected=None):
        await before_action()
        if self.fault==('tax_post_navigation' if kind=='TaxInvoice' else 'post_navigation'):
            self.fault=None
            raise BackendFailure('firstbit_ui_login_rejected')
        await before_send()
        if kind=='InventoryExpense':
            self.posts+=1;document=self.fixture.created[0]
        else:
            self.tax_posts+=1;document=self.fixture.tax[0]
        if self.fault==('tax_post_before_commit' if kind=='TaxInvoice' else 'post_before_commit'):raise TimeoutError('Synthetic timeout before native commit')
        document['Posted']=True
        document['DataVersion']='posted-v2'
        if self.fault==('tax_post_after_commit' if kind=='TaxInvoice' else 'post_after_commit'):raise TimeoutError('Synthetic native response lost')
    async def generate_tax_invoice(self,reference,number,before_action,*,before_send,on_rejected=None):
        await before_action()
        if self.fault=='generate_preflight':raise BackendFailure('firstbit_ui_session_unavailable')
        await before_send();self.generates+=1
        if self.fault=='generate_session_rejected':
            if on_rejected is not None:await on_rejected()
            raise BackendFailure('firstbit_ui_session_unavailable')
        if self.fault=='generate_before_commit':raise TimeoutError('Synthetic generation result unknown')
        record=tax_record(self.fixture,self.prepared);record['Posted']=self.auto_posted
        self.fixture.tax.append(record)
        if self.fault=='generate_after_commit':raise TimeoutError('Synthetic response lost after generation')
    async def print_tax_invoice(self,reference,number,before_action):
        await before_action();self.prints+=1
        import pymupdf
        document=pymupdf.open();page=document.new_page(width=842,height=595)
        page.insert_text((30,30),'SYNTHETIC TEST ONLY - Tax Invoice '+number)
        result=document.tobytes();document.close();return result


def backend(fixture,path,ui):
    settings=FirstBitSettings(base_url=fixture.env()['FIRSTBIT_BASE_URL'],username='synthetic_writer',
        password='SYNTHETIC-ONLY',readonly_account=False,write_account=True,bookkeeping_item_id=UUID(ref(5)))
    return FirstBitProduction(settings,journal=OperationJournal(path,namespace='synthetic-production',create=True),
        schema_sha256=full_execution_schema(fixture.metadata).sha256,ui=ui,transport=httpx.MockTransport(fixture.respond))


@pytest.mark.parametrize('title,number,treatment,landscape', [
    ('Tax Invoice','SYN-001','Out of Scope',False),
    ('Invoice','SYN-001','Out of Scope',False),
    ('Commercial Invoice','SYN-002','Out of Scope',False),
    ('Commercial Invoice','SYN-001','Export',False),
    ('Commercial Invoice','SYN-001','Out of Scope',True),
])
def test_ordinary_invoice_pdf_verification_rejects_wrong_provenance(title,number,treatment,landscape):
    from app.domain import PdfDocument
    from types import SimpleNamespace
    import pymupdf
    with pymupdf.open() as document:
        page=document.new_page(width=842 if landscape else 595,height=595 if landscape else 842)
        page.insert_text((30,30),title+'\n'+number+'\n'+treatment)
        pdf=PdfDocument(content=document.tobytes())
    with pytest.raises(BackendFailure,match='firstbit_native_pdf_provenance_mismatch'):
        FirstBitProduction._verify_source_pdf(pdf,SimpleNamespace(number='SYN-001'))


@pytest.mark.parametrize('stage', ['InventoryExpense', 'generate', 'TaxInvoice', 'print'])
def test_native_window_blocks_independent_odata_until_cleanup(tmp_path, stage):
    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()
        closed = asyncio.Event()
        odata_started = asyncio.Event()
        fixture = TaxFixture()
        respond = fixture.respond

        def observed_response(request):
            if request.headers.get('X-Synthetic-Probe'):
                assert closed.is_set()
                odata_started.set()
                return httpx.Response(200, content=b'probe')
            return respond(request)

        fixture.respond = observed_response

        class ObservedUI(SyntheticNativeUI):
            async def observe(self, name, action, check, *args, **kwargs):
                async def checked():
                    await check()
                    if name == stage:
                        entered.set()
                        await release.wait()
                try:
                    return await action(*args, checked, **kwargs)
                finally:
                    if name == stage:
                        closed.set()

            async def post_document(self, kind, reference, number, before_action, **kwargs):
                await self.observe(kind, super().post_document, before_action, kind, reference, number, **kwargs)

            async def generate_tax_invoice(self, reference, number, before_action, **kwargs):
                await self.observe('generate', super().generate_tax_invoice, before_action,
                                   reference, number, **kwargs)

            async def print_tax_invoice(self, reference, number, before_action):
                return await self.observe('print', super().print_tax_invoice, before_action, reference, number)

        ui = ObservedUI(fixture, auto_posted=False)
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)
        try:
            prepared = await prepare(provider)
            ui.prepared = prepared
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            operation = asyncio.create_task(service.execute(prepared, 'native-isolation', 123))
            await asyncio.wait_for(entered.wait(), timeout=3)
            read = asyncio.create_task(bounded_request(provider._client, 'GET',
                provider.settings.base_url + '$metadata', headers={'X-Synthetic-Probe': '1'}))
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert not read.done() and not odata_started.is_set()
            release.set()
            assert await asyncio.wait_for(read, timeout=3) == b'probe'
            assert (await asyncio.wait_for(operation, timeout=3)).pdf
            assert ui.posts == ui.generates == ui.tax_posts == ui.prints == 1
        finally:
            release.set()
            await provider.aclose()
    asyncio.run(scenario())


def test_native_waits_for_stream_body_and_cancellation_releases_session_gate(tmp_path):
    async def scenario():
        reading = asyncio.Event()
        allow_body = asyncio.Event()
        closed = asyncio.Event()
        native_open = asyncio.Event()
        deferred_started = asyncio.Event()
        delayed_read = None
        fixture = TaxFixture()
        respond = fixture.respond

        class SlowBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                reading.set()
                await allow_body.wait()
                yield b'probe'

            async def aclose(self):
                closed.set()

        def observed_response(request):
            probe = request.headers.get('X-Synthetic-Probe')
            if probe == 'held':
                return httpx.Response(200, stream=SlowBody())
            if probe == 'deferred':
                deferred_started.set()
                return httpx.Response(200, content=b'deferred')
            return respond(request)

        fixture.respond = observed_response
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', SyntheticNativeUI(fixture))
        url = provider.settings.base_url + '$metadata'

        async def defer_read():
            await native_open.wait()
            return await bounded_request(provider._client, 'GET', url, headers={'X-Synthetic-Probe': 'deferred'})

        async def check():
            nonlocal delayed_read
            assert await provider._get('$metadata', metadata=True) == fixture.metadata
            # This child inherits the callback's context but starts its request
            # after the callback exits and the native form opens.
            delayed_read = asyncio.create_task(defer_read())

        async def native(before_action):
            assert closed.is_set()
            await before_action()
            native_open.set()
            await asyncio.Event().wait()

        read = action = None
        try:
            read = asyncio.create_task(bounded_request(provider._client, 'GET', url,
                                                       headers={'X-Synthetic-Probe': 'held'}))
            await asyncio.wait_for(reading.wait(), timeout=3)
            action = asyncio.create_task(provider._native_action(native, check))
            await asyncio.sleep(0)
            assert not native_open.is_set()
            read.cancel()
            with pytest.raises(asyncio.CancelledError):
                await read
            await asyncio.wait_for(native_open.wait(), timeout=3)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert not deferred_started.is_set()
            action.cancel()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert await asyncio.wait_for(delayed_read, timeout=3) == b'deferred'
        finally:
            tasks = [task for task in (read, action, delayed_read) if task is not None]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('shutdown_succeeds', [True, False])
def test_pending_or_failed_native_shutdown_blocks_odata_and_native_entry(tmp_path, shutdown_succeeds):
    async def scenario():
        fixture = TaxFixture()
        respond = fixture.respond
        requested = []

        def observe(request):
            requested.append(request)
            return respond(request)

        fixture.respond = observe
        ui = FirstBitUI.__new__(FirstBitUI)
        ui._pw = None
        closing = asyncio.Event()
        allow_close = asyncio.Event()

        class Context:
            async def close(self):
                closing.set()
                await allow_close.wait()
                if not shutdown_succeeds:
                    raise RuntimeError('synthetic Playwright failure')

        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)

        async def native(before_action):
            ui._context = Context()
            await ui.aclose()

        async def forbidden(before_action):
            pytest.fail('Native action started alongside possibly live browser')

        async def check():
            pass

        operation = asyncio.create_task(provider._native_action(native, check))
        await asyncio.wait_for(closing.wait(), timeout=1)
        operation.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(operation, timeout=1)

        async def assert_quarantined():
            with pytest.raises(FirstBitSessionCleanupUnavailable):
                await provider._get('$metadata', metadata=True)
            with pytest.raises(FirstBitSessionCleanupUnavailable):
                await provider._native_action(forbidden, check)
            assert requested == []

        await assert_quarantined()
        allow_close.set()
        if shutdown_succeeds:
            await ui.aclose()
            assert await provider._get('$metadata', metadata=True) == fixture.metadata
            await provider.aclose()
        else:
            with pytest.raises(FirstBitSessionCleanupUnavailable):
                await ui.aclose()
            await assert_quarantined()
            with pytest.raises(FirstBitSessionCleanupUnavailable):
                await provider.aclose()
        assert provider._client.is_closed

    asyncio.run(scenario())


def test_native_actions_can_outlast_read_timeout_without_duplicate_mutations(tmp_path):
    class SlowUI(SyntheticNativeUI):
        async def post_document(self,*args,**kwargs):
            await asyncio.sleep(.15)
            await super().post_document(*args,**kwargs)
        async def generate_tax_invoice(self,*args,**kwargs):
            await asyncio.sleep(.15)
            await super().generate_tax_invoice(*args,**kwargs)
    fixture=TaxFixture();ui=SlowUI(fixture,auto_posted=False)
    async def scenario():
        provider=backend(fixture,tmp_path/'private/operations.sqlite',ui)
        prepared=await prepare(provider);ui.prepared=prepared
        workflow=InvoiceService(provider,timeout=.1,native_timeout=1,pdf_timeout=1,
            journal=provider.journal,allow_real_writes=True)
        result=await workflow.execute(prepared,'native-budget',123)
        assert result.invoice.posted and result.tax_invoice.posted and result.pdf
        assert fixture.posts==ui.posts==ui.generates==ui.tax_posts==1
        assert await workflow.execute(prepared,'repeat',123)==result
        assert fixture.posts==ui.posts==ui.generates==ui.tax_posts==1
        await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('auto_posted',[True,False])
def test_complete_production_adapter_contract_and_restart_reuses_both_documents(tmp_path,auto_posted):
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture,auto_posted=auto_posted);path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared
        service=InvoiceService(provider,journal=provider.journal,allow_real_writes=True)
        result=await service.execute(prepared,'confirmed',123)
        assert result.invoice.posted and result.tax_invoice.posted
        assert result.pdf.content.startswith(b'%PDF-')
        assert ui.posts==ui.generates==ui.prints==fixture.posts==1
        assert ui.tax_posts==(0 if auto_posted else 1)
        await provider.aclose()
        provider=backend(fixture,path,ui)
        try:
            repeated=await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'restart',123)
            assert repeated==result and ui.generates==ui.prints==1 and fixture.posts==1
        finally:await provider.aclose()
    asyncio.run(scenario())


def test_added_preview_service_reaches_invoice_and_linked_tax_pdf(tmp_path):
    from decimal import Decimal
    from app.domain import InvoiceCommand, PreviewLineOrigin, ServiceSelection
    from app.intent import IntentDraftMutation, apply_draft_mutations
    fixture = TaxFixture()
    for number, name in ((15, 'Payroll services'), (16, 'AML consulting')):
        fixture.records['Catalog_Items'].append({**fixture.records['Catalog_Items'][0],
            'Ref_Key': ref(number), 'Description': name, 'Code': f'SYN-{number:03}'})
    source = fixture.records['Document_InventoryExpense'][0]
    row = {**source['Inventory'][0], 'LineNumber': 3, 'Item_Key': ref(15),
        'Content': 'Payroll services', 'ConnectionKey': '3', 'Quantity': '1',
        'Price': '250.00', 'Amount': '250.00', 'AmountTotal': '262.50', 'VATAmount': '12.50'}
    source['Inventory'].append(row)
    source['Inventory'].append({**row, 'LineNumber': 4, 'Item_Key': ref(16),
        'Content': 'AML consulting', 'ConnectionKey': '4'})
    source['DocumentAmount'] = '3675.00'
    source['PaymentTermsStages'][0]['Amount'] = '3675.00'
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', ui)
        try:
            initial = await prepare(provider)
            assert len(initial.preview.lines) == 2
            command = InvoiceCommand(client='ООО Синтетика', invoice_date=initial.preview.invoice_date,
                services=tuple(ServiceSelection(query=line.description, quantity=line.quantity)
                    for line in initial.preview.lines))
            line_ids = tuple(f'original:{index}' for index in range(1, 3))
            origins = {line_id: PreviewLineOrigin(service_id=line.service_id,
                source_id=line.source_id, source_line_number=line.source_line_number)
                for line_id, line in zip(line_ids, initial.preview.lines)}
            edited, ids, new_origins, selected, issues = apply_draft_mutations(
                initial, command, line_ids, origins,
                (IntentDraftMutation(kind='add', service='Payroll services', quantity=Decimal(2), price=Decimal(150),
                    currency='AED'), IntentDraftMutation(kind='add', service='AML consulting',
                    quantity=Decimal(1), price=Decimal(3500), currency='AED')))
            assert not issues and len(ids) == 4
            prepared = await InvoiceService(provider, journal=provider.journal,
                allow_real_writes=True).prepare(edited, 'add-preview', 123,
                existing=initial, old_command=command, selected_service_ids=selected,
                selected_line_origins={index + 1: new_origins[key] for index, key in enumerate(ids)
                    if key in new_origins})
            assert prepared.preview.write_blocker is None
            assert [line.service_id for line in prepared.preview.lines] == [ref(5), ref(5), ref(15), ref(16)]
            assert prepared.preview.lines[-2].price == 150
            assert prepared.preview.lines[-2].total == 315
            assert prepared.preview.lines[-1].price == 3500
            assert prepared.preview.lines[-1].total == 3675
            assert all(call.method == 'GET' for call in fixture.calls)
            ui.prepared = prepared
            result = await InvoiceService(provider, journal=provider.journal,
                allow_real_writes=True).execute(prepared, 'confirmed', 123)
            assert result.invoice.posted and result.tax_invoice.posted and result.pdf
            assert len(fixture.created[0]['Inventory']) == len(fixture.tax[0]['Inventory']) == 4
            assert [row['Item_Key'] for row in fixture.created[0]['Inventory'][-2:]] == [ref(15), ref(16)]
            assert [row['Item'] for row in fixture.tax[0]['Inventory'][-2:]] == [ref(15), ref(16)]
            assert [row['AmountTotal'] for row in fixture.tax[0]['Inventory'][-2:]] == [315, 3675]
            assert fixture.posts == ui.posts == ui.generates == ui.prints == 1
        finally:
            await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('fault',['post_before_commit','post_after_commit','generate_before_commit','generate_after_commit','tax_post_before_commit','tax_post_after_commit'])
def test_real_adapter_lost_native_response_never_repeats_a_mutation(tmp_path,fault):
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture,auto_posted=not fault.startswith('tax_post'));ui.fault=fault;path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared
        with pytest.raises(WorkflowFailure):
            await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'confirm',123)
        await provider.aclose()
        ui.fault=None;provider=backend(fixture,path,ui)
        try:
            service=InvoiceService(provider,journal=provider.journal,allow_real_writes=True)
            if fault.endswith('after_commit'):
                result=await service.execute(prepared,'restart-reconcile',123)
                assert result.tax_invoice.posted
            else:
                with pytest.raises(WorkflowFailure):await service.execute(prepared,'unknown-reconcile',123)
            assert fixture.posts==1 and ui.posts==1 and ui.generates<=1 and ui.tax_posts<=1
        finally:await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('fault,auto_posted,stage', [
    ('post_navigation', True, 'post'),
    ('tax_post_navigation', False, 'post_tax'),
])
def test_unsent_native_post_survives_restart_and_completes_same_documents(tmp_path,fault,auto_posted,stage):
    import sqlite3
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture,auto_posted=auto_posted)
    path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared
        ui.fault=fault
        with pytest.raises(WorkflowFailure):
            await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'confirm',123)
        with sqlite3.connect(path) as db:
            assert db.execute('SELECT COUNT(*) FROM provider_requests WHERE operation_id=? AND stage=?',
                              (prepared.operation_id,stage)).fetchone()[0]==0
        assert provider.journal.get(prepared.operation_id).invoice is not None
        await provider.aclose()
        provider=backend(fixture,path,ui)
        try:
            result=await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'retry',123)
            assert result.invoice.posted and result.tax_invoice.posted and result.pdf
            assert fixture.posts==1 and ui.posts==1 and ui.generates==1
            assert ui.tax_posts==(0 if auto_posted else 1)
        finally:
            await provider.aclose()
    asyncio.run(scenario())


def test_historical_sample_ui_warmup_is_not_required_for_new_operation(tmp_path):
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture);path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared;ui.fault='warm'
        service=InvoiceService(provider,journal=provider.journal,allow_real_writes=True)
        result=await service.execute(prepared,'fresh-operation',123)
        assert result.tax_invoice.posted and fixture.posts==1 and ui.warms==[]
        await provider.aclose()
    asyncio.run(scenario())

def test_application_factory_selects_native_production_adapter_only_with_explicit_flag(tmp_path,monkeypatch):
    import hashlib
    from app.config import Settings
    from app.main import create_app
    import app.firstbit_production as module
    import app.firstbit_ui as ui_module
    fixture=TaxFixture()
    for key,value in fixture.env().items():monkeypatch.setenv(key,value)
    monkeypatch.setenv('FIRSTBIT_INTEGRATION_ACCOUNT','true')
    path=(tmp_path/'private/operations.sqlite').resolve()
    OperationJournal(path,namespace='invoice:v1:firstbit_write:'+hashlib.sha256(fixture.env()['FIRSTBIT_BASE_URL'].encode()).hexdigest(),create=True)
    observed=[]
    original=module.FirstBitProduction
    class ObservedProduction(original):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs);observed.append(self)
    monkeypatch.setattr(module,'FirstBitProduction',ObservedProduction)
    monkeypatch.setattr(ui_module,'FirstBitUI',lambda *args,**kwargs:SyntheticNativeUI(fixture))
    settings=Settings(token='123:'+'x'*30,webhook_secret='x'*32,allowed_users=frozenset({123}),
        mode='firstbit_write',onec_write_enabled=True,firstbit_native_ui_enabled=True,
        operation_db=path,firstbit_write_schema_sha256=full_execution_schema(fixture.metadata).sha256)
    app=create_app(settings,firstbit_transport=httpx.MockTransport(fixture.respond))
    assert app is not None and len(observed)==1
    assert observed[0].requires_tax_invoice and observed[0].native_pdf_available and observed[0].posting_enabled
    assert observed[0].journal.path==path
    asyncio.run(observed[0].aclose())

def test_native_path_accepts_server_lifecycle_flag_without_relaxing_financial_readback(tmp_path):
    class LifecycleFixture(TaxFixture):
        def respond(self,request):
            response=super().respond(request)
            if request.method=='POST' and request.url.path.endswith('/Document_InventoryExpense'):
                self.created[0]['TaxInvoiceIsRequired']=not self.created[0]['TaxInvoiceIsRequired']
            return response
    fixture=LifecycleFixture();ui=SyntheticNativeUI(fixture)
    async def scenario():
        provider=backend(fixture,tmp_path/'private/operations.sqlite',ui)
        prepared=await prepare(provider);ui.prepared=prepared
        result=await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'confirmed',123)
        assert result.invoice.posted and result.tax_invoice.posted and fixture.posts==1 and ui.generates==1
        assert result.pdf.content.startswith(b'%PDF-')
        await provider.aclose()
    asyncio.run(scenario())

def test_new_schema_can_reconcile_legacy_posted_snapshot_but_never_write_it(tmp_path):
    from app.domain import PreparedInvoice,BillingBasis,InvoicePreview,WritesDisabled
    from app.firstbit_production import legacy_execution_schema
    from app.firstbit_write import _canonical
    from app.firstbit_tax import read_tax_operation
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture)
    async def scenario():
        provider=backend(fixture,tmp_path/'private/operations.sqlite',ui)
        current=await prepare(provider)
        review=current.preview.execution_review.model_copy(update={
            'schema_sha256':legacy_execution_schema(fixture.metadata).sha256,
            'references':tuple(r for r in current.preview.execution_review.references if not r.role.startswith('issuer:vat_'))})
        preview=InvoicePreview(**{**current.preview.model_dump(),
            'issuer':current.preview.issuer.model_copy(update={'tax_number':None}),'execution_review':review})
        old=PreparedInvoice(**{**current.model_dump(),'basis':BillingBasis(**{**current.basis.model_dump(),'preview':preview})})
        ui.prepared=old
        provider.journal.reserve(old,123)
        payload=provider._payload(old.preview,review,old.basis.client_id)
        fixture.respond(httpx.Request('POST',fixture.env()['FIRSTBIT_BASE_URL']+'Document_InventoryExpense',
            content=_canonical({**payload,'Comment':provider._marker(old.basis,old.operation_id)})))
        fixture.created[0]['Posted']=True
        await provider._schema()
        source=await provider._remote(old.basis,old.operation_id)
        provider.journal.observe(old.operation_id,source)
        fixture.tax=[tax_record(fixture,old)]
        provider.journal.claim_tax_generation(old.operation_id)
        state=await read_tax_operation(provider,old.basis,source,old.operation_id)
        provider.journal.observe_tax(old.operation_id,state.invoice)
        result=await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(old,'legacy-recovery',123)
        assert result.tax_invoice.posted and result.pdf and fixture.posts==1
        assert ui.posts==ui.generates==ui.tax_posts==0
        with pytest.raises(WritesDisabled):await provider.ensure_draft(old.basis,old.operation_id)
        with pytest.raises(WritesDisabled):await provider.ensure_posted(old.basis,source,old.operation_id)
        await provider.aclose()
    asyncio.run(scenario())


def test_restart_after_confirmed_generation_session_rejection_can_retry_safely(tmp_path):
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture)
    ui.fault='generate_session_rejected';path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared
        try:
            with pytest.raises(WorkflowFailure):
                await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'confirm',123)
            assert provider.journal.tax_generation_unsubmitted(prepared.operation_id)
            assert fixture.tax==[]
        finally:await provider.aclose()
        ui.fault=None
        provider=backend(fixture,path,ui);ui.prepared=prepared
        try:
            result=await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'retry',123)
            assert result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
            assert fixture.posts==1 and ui.generates==2
        finally:await provider.aclose()
    asyncio.run(scenario())


def test_restart_after_unsent_generation_preflight_continues_same_confirmed_operation(tmp_path):
    fixture=TaxFixture();ui=SyntheticNativeUI(fixture)
    ui.fault='generate_preflight';path=tmp_path/'private/operations.sqlite'
    async def scenario():
        provider=backend(fixture,path,ui);prepared=await prepare(provider);ui.prepared=prepared
        try:
            with pytest.raises(WorkflowFailure):
                await InvoiceService(provider,journal=provider.journal,allow_real_writes=True).execute(prepared,'confirm',123)
            assert fixture.posts==1 and ui.posts==1 and ui.generates==0
            assert provider.journal.tax_generation_unsubmitted(prepared.operation_id)
        finally:await provider.aclose()
        ui.fault=None
        provider=backend(fixture,path,ui)
        try:
            service=InvoiceService(provider,journal=provider.journal,allow_real_writes=True)
            result=await service.execute(prepared,'restart',123)
            assert result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
            assert fixture.posts==ui.posts==ui.generates==ui.prints==1
            assert await service.execute(prepared,'repeat',123)==result
            assert fixture.posts==ui.generates==1
            assert not provider.journal.tax_generation_unsubmitted(prepared.operation_id)
        finally:await provider.aclose()
    asyncio.run(scenario())
