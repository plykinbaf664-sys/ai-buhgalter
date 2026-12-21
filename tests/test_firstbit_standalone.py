"""Current-accounting standalone draft lifecycle; all provider data is synthetic."""
import asyncio
import hashlib
import json
from decimal import Decimal
from uuid import UUID
from xml.etree.ElementTree import fromstring, SubElement, tostring

import httpx
import pytest

from app.domain import InvoiceConflict, PreviewLineOverride, PreviewTaxRequest, ServiceSelection, WorkflowFailure, TaxInvoiceReference
from app.operations import MutationUncertain
from app.firstbit import StandaloneDefaults
from scripts.firstbit_fixture import ref
from test_firstbit_adaptive_schema import AdaptiveTaxFixture
from test_firstbit_catalog import command, fixture_without_history, service
from test_firstbit_production import backend, SyntheticNativeUI
from test_firstbit_tax import TaxFixture


class StandaloneFixture(AdaptiveTaxFixture):
    def __init__(self):
        super().__init__()
        self.migrate()
        self.records['Document_InventoryExpense'] = []
        self.records['Catalog_Items'].append({**self.records['Catalog_Items'][0],
            'Ref_Key': ref(55), 'Description': 'Certificate Fee'})
        self.records['Catalog_CompanyContracts'][0].update(DataVersion='contract-current',
            SalesPaymentTerms_Key=ref(0), PriceKind_Key=ref(0))
        self.records['Catalog_Entities'][0].update(DataVersion='issuer-current',
            BankAccountByDefault_Key=ref(21), AccountingCurrency_Key=ref(4), NationalCurrency_Key=ref(4))
        self.records['InformationRegister_CompaniesGLAccounts'] = [dict.fromkeys(
            ('Company_Key', 'Entity_Key', 'Contract_Key'), ref(0)) | {
            'AccountsReceivableGLAccount_Key': ref(24), 'AdvancesReceivedGLAccount_Key': ref(25)}]
        self.records['Catalog_SalesPaymentTerms'][0].update(IsFolder=False, Stages=[{
            'StageType': 'PaymentOnDelivery', 'Days': '0', 'Percent': 100,
            'BlockProcessing': False, 'BlockShipping': False}])
        self.records['Catalog_SalesPaymentTermsVersions'][0]['DeletionMark'] = True
        for name, number in [('Catalog_BaseUnits', 81), ('Catalog_PriceKinds', 82)]:
            self.records[name] = [{'Ref_Key': ref(number), 'DeletionMark': False,
                'Description': 'Synthetic default', 'DataVersion': 'current'}]
        self.records['Catalog_VATRates'].extend([
            {**self.records['Catalog_VATRates'][0], 'Ref_Key': ref(56), 'Rate': '0', 'OutOfScope': True,
             'Description': 'Out of Scope'},
            {**self.records['Catalog_VATRates'][0], 'Ref_Key': ref(57), 'Rate': '0', 'Export': True,
             'Description': 'Export'}])
        root = fromstring(self.metadata)
        for name, keys in {
            'Catalog_CompanyContracts': ('SalesPaymentTerms_Key', 'PriceKind_Key'),
            'Catalog_Entities': ('BankAccountByDefault_Key', 'AccountingCurrency_Key', 'NationalCurrency_Key')
        }.items():
            for key in keys:
                SubElement(root.find(f"EntityType[@Name='{name}']"), 'Property', Name=key, Type='Edm.Guid')
        name = 'InformationRegister_CompaniesGLAccounts'
        node = SubElement(root, 'EntityType', Name=name)
        for key in self.records[name][0]:
            SubElement(node, 'Property', Name=key, Type='Edm.Guid')
        SubElement(root.find('EntityContainer'), 'EntitySet', Name=name, EntityType='StandardODATA.'+name)
        SubElement(root.find("EntityType[@Name='Document_InventoryExpense']"), 'Property',
                   Name='PaymentTermsStagesChanged', Type='Edm.Boolean')
        self.metadata = tostring(root)

    def respond(self, request):
        if request.method == 'POST':
            payload = json.loads(request.content)
            assert 'PaymentTermsVersion_Key' not in payload
            response = TaxFixture.respond(self, request)
            document = self.created[-1]
            document['PaymentTermsVersion_Key'] = ref(83)
            if all(row['VATRate_Key'] in (ref(56), ref(57)) for row in document['Inventory']):
                document['TaxInvoiceIsRequired'] = False
            self.add_current_rows(document)
            stage = document['PaymentTermsStages'][0]
            self.records['Catalog_SalesPaymentTermsVersions'].append({
                'Ref_Key': ref(83), 'DeletionMark': False, 'DataVersion': 'new',
                'Description': 'Synthetic allocated version', 'Stages': [{
                    key: stage[key] for key in ('StageType','Days','DueDate','Percent','BlockProcessing','BlockShipping')
                } | {'AmountCur': stage['Amount']}]})
            return response
        predicate = request.url.params.get('$filter', '')
        if predicate.startswith("PaymentTermsVersion_Key eq guid'"):
            return httpx.Response(200, json={'value': [row for row in self.created
                if row['PaymentTermsVersion_Key'] == predicate.split("'")[1]]})
        return super().respond(request)


def current_backend(fixture, path, ui, *, emirate='Dubai'):
    provider = backend(fixture, path, ui)
    provider.settings = provider.settings.model_copy(update={'standalone_defaults': (StandaloneDefaults(
        entity_id=UUID(ref(3)), payment_terms_id=UUID(ref(22)), base_unit_id=UUID(ref(81)),
        department_id=UUID(ref(81)), price_kind_id=UUID(ref(82)), emirate=emirate, offset_prepayments='Yes'),)})
    return provider


@pytest.mark.parametrize('intent', ['new', 'unsent', 'sent'])
def test_pure_outside_scope_native_source_pdf_and_restart(tmp_path, intent):
    class SourceUI(SyntheticNativeUI):
        async def print_invoice(self, reference, number, before_action):
            await before_action()
            self.prints += 1
            import pymupdf
            with pymupdf.open() as document:
                page = document.new_page(width=595, height=842)
                page.insert_text((30,30), 'Commercial Invoice\n'+number+'\nOut of Scope')
                return document.tobytes()
    fixture = StandaloneFixture()
    path = tmp_path/'private/operations.sqlite'
    ui = SourceUI(fixture)
    async def scenario():
        provider = current_backend(fixture, path, ui)
        tax = PreviewTaxRequest(mode='outside_scope')
        cmd = command().model_copy(update={'initial_overrides': (PreviewLineOverride(line_number=1,
            price=Decimal(100), currency='AED', tax=tax),)})
        prepared = await service(provider).prepare(cmd, 'prepare', 123)
        ui.prepared = prepared
        if intent != 'new':
            journal = provider.journal
            journal.reserve(prepared, 123)
            journal.claim_mutation(prepared.operation_id, 'create')
            source = await provider.ensure_draft(prepared.basis, prepared.operation_id)
            journal.observe(prepared.operation_id, source)
            journal.claim_mutation(prepared.operation_id, 'post')
            source = await provider.ensure_posted(prepared.basis, source, prepared.operation_id)
            journal.observe(prepared.operation_id, source)
            journal.claim_tax_generation(prepared.operation_id)
            if intent == 'sent':
                journal.claim_provider_request(prepared.operation_id, 'generate_tax')
        await provider.aclose()
        provider = current_backend(fixture, path, ui)
        if intent == 'sent':
            with pytest.raises(WorkflowFailure):
                await service(provider).execute(prepared, 'retry', 123)
            assert ui.prints == ui.generates == 0
            assert provider.journal.get(prepared.operation_id).tax.phase == 'generation_started'
        else:
            result = await service(provider).execute(prepared, 'retry', 123)
            assert result.invoice.posted and result.tax_invoice is None and result.pdf is not None
            stored = provider.journal.get(prepared.operation_id)
            assert stored.tax.phase == 'not_required' and stored.phase == 'pdf_ready'
            with pytest.raises(MutationUncertain):
                provider.journal.claim_tax_generation(prepared.operation_id, allow_unsubmitted=True)
            with pytest.raises(MutationUncertain):
                provider.journal.claim_provider_request(prepared.operation_id, 'generate_tax')
            with pytest.raises(InvoiceConflict):
                provider.journal.record_tax_reference(prepared.operation_id, TaxInvoiceReference(
                    document_id=ref(91), source_document_id=result.invoice.document_id))
            await provider.aclose()
            provider = current_backend(fixture, path, ui)
            assert await service(provider).execute(prepared, 'repeat', 123) == result
            assert ui.prints == 1 and ui.generates == 0
        assert fixture.posts == ui.posts == 1
        await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize(('mode', 'emirate'), [
    ('rate', 'Dubai'), ('outside_scope', 'Dubai'), ('export', 'Dubai'), ('rate', '')
])
def test_current_no_history_allocates_version_and_reconciles(tmp_path, mode, emirate):
    fixture = StandaloneFixture()
    path = tmp_path/'private/operations.sqlite'
    ui = SyntheticNativeUI(fixture)
    async def scenario():
        provider = current_backend(fixture, path, ui, emirate=emirate)
        tax = PreviewTaxRequest(mode=mode, rate=Decimal(5) if mode == 'rate' else None)
        cmd = command().model_copy(update={'initial_overrides': (PreviewLineOverride(line_number=1,
            price=Decimal(100), currency='AED', tax=tax),)})
        prepared = await service(provider).prepare(cmd, 'prepare', 123)
        assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
        assert prepared.preview.execution_review.policy == 'current_catalog_services_v2'
        assert prepared.preview.historical_proposal.source_id is None
        assert next(ref.reference_id for ref in prepared.preview.execution_review.references
                    if ref.role == 'header:Emirate') == json.dumps(emirate)
        assert provider._frozen_payload(prepared.basis)['Emirate'] == emirate
        assert (await service(provider).refresh(prepared, 'refresh', 123)).preview == prepared.preview
        provider.journal.reserve(prepared, 123)
        provider.journal.claim_mutation(prepared.operation_id, 'create')
        invoice = await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert not invoice.posted and fixture.posts == 1
        assert fixture.created[0]['Emirate'] == emirate
        if mode == 'export':
            assert provider._frozen_payload(prepared.basis)['TaxInvoiceIsRequired'] is True
            assert fixture.created[0]['TaxInvoiceIsRequired'] is False
        await provider.aclose()
        provider = current_backend(fixture, path, ui, emirate=emirate)
        assert (await provider.read_operation(prepared.basis, prepared.operation_id)).invoice == invoice
        assert await provider.ensure_draft(prepared.basis, prepared.operation_id) == invoice
        version = fixture.records['Catalog_SalesPaymentTermsVersions'][-1]
        version['Stages'][0]['AmountCur'] += 1
        with pytest.raises(InvoiceConflict):
            await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert fixture.posts == 1
        await provider.aclose()
    asyncio.run(scenario())



def test_current_settings_change_revokes_confirmation_and_probe_blocks_duplicate(tmp_path):
    fixture = StandaloneFixture()
    async def scenario():
        provider = current_backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        prepared = await service(provider).prepare(command(), 'prepare', 123)
        fixture.records['Catalog_SalesPaymentTerms'][0]['DataVersion'] = 'changed'
        refreshed = await service(provider).refresh(prepared, 'refresh', 123)
        assert refreshed.preview.digest != prepared.preview.digest
        provider.journal.reserve(prepared, 123)
        provider.journal.claim_mutation(prepared.operation_id, 'create')
        with pytest.raises(InvoiceConflict):
            await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert fixture.posts == 0
        fixture.records['Catalog_SalesPaymentTerms'][0]['DataVersion'] = 'reference-version'
        assert await provider._plan(prepared.preview, prepared.request.client_id) == prepared.preview.execution_review
        scope = {'company': prepared.request.client_id, 'date': str(prepared.preview.invoice_date)}
        marker = 'standalone-probe:' + hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
        fixture.lookup_extra.append({'Ref_Key': ref(99), 'Company_Key': ref(1), 'Contract_Key': ref(98),
            'Entity_Key': ref(97), 'Date': scope['date']+'T00:00:00', 'Comment': marker, 'DeletionMark': False})
        with pytest.raises(InvoiceConflict, match='Existing standalone probe'):
            await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert fixture.posts == 0
        lookup = [call.url.params['$filter'] for call in fixture.calls if '$skip' in call.url.params
                  and call.url.path.endswith('/Document_InventoryExpense')]
        assert lookup and all('Contract_Key' not in query and 'Entity_Key' not in query for query in lookup)
        await provider.aclose()
    asyncio.run(scenario())


def test_current_mixed_vat_native_lifecycle(tmp_path):
    fixture = StandaloneFixture()
    ui = SyntheticNativeUI(fixture)
    async def scenario():
        provider = current_backend(fixture, tmp_path/'private/operations.sqlite', ui)
        cmd = command().model_copy(update={
            'services': (ServiceSelection(query='Certificate Fee', quantity=Decimal(1)),
                         ServiceSelection(query='Certificate Fee', quantity=Decimal(2)),
                         ServiceSelection(query='Certificate Fee', quantity=Decimal(3))),
            'initial_overrides': tuple(PreviewLineOverride(line_number=index, price=Decimal(100),
                tax=PreviewTaxRequest(mode=mode, rate=Decimal(5) if mode == 'rate' else None))
                for index, mode in enumerate(('rate', 'outside_scope', 'export'), 1))})
        prepared = await service(provider).prepare(cmd, 'prepare', 123)
        assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
        assert prepared.preview.tax_amount == 5 and prepared.preview.total == 605
        ui.prepared = prepared
        result = await service(provider).execute(prepared, 'confirm', 123)
        assert result.invoice.posted and result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
        assert fixture.posts == ui.generates == 1
        await provider.aclose()
    asyncio.run(scenario())


def test_current_export_resumes_existing_confirmed_draft_and_native_tax_lifecycle(tmp_path):
    fixture = StandaloneFixture()
    ui = SyntheticNativeUI(fixture, auto_posted=False)
    path = tmp_path/'private/operations.sqlite'

    async def scenario():
        provider = current_backend(fixture, path, ui)
        cmd = command().model_copy(update={'initial_overrides': (PreviewLineOverride(line_number=1,
            price=Decimal(1700), currency='AED', tax=PreviewTaxRequest(mode='export')),)})
        prepared = await service(provider).prepare(cmd, 'prepare', 123)
        ui.prepared = prepared
        provider.journal.reserve(prepared, 123)
        provider.journal.claim_mutation(prepared.operation_id, 'create')
        invoice = await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert provider.journal.get(prepared.operation_id).phase == 'create_started'
        assert fixture.created[0]['TaxInvoiceIsRequired'] is False
        assert not invoice.posted
        await provider.aclose()

        provider = current_backend(fixture, path, ui)
        try:
            document = fixture.created[0]
            amount = document['DocumentAmount']
            document['DocumentAmount'] = amount + 1
            with pytest.raises(InvoiceConflict):
                await provider.read_operation(prepared.basis, prepared.operation_id)
            document['DocumentAmount'] = amount
            assert fixture.posts == 1 and ui.posts == ui.generates == 0
            result = await service(provider).execute(prepared, 'resume', 123, resume_confirmed=True)
            assert result.invoice.document_id == invoice.document_id
            assert result.invoice.posted and result.tax_invoice.posted
            assert result.pdf.content.startswith(b'%PDF-')
            assert await service(provider).execute(prepared, 'repeat', 123, resume_confirmed=True) == result
            assert fixture.posts == ui.posts == ui.generates == ui.tax_posts == ui.prints == 1
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_partial_defaults_preserve_unconfigured_issuer_frozen_legacy_preview(tmp_path):
    fixture = fixture_without_history()
    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        original = await service(provider).prepare(command(), 'prepare', 123)
        assert original.preview.execution_review.policy == 'catalog_services_v1'
        payload = provider._frozen_payload(original.basis)
        provider.settings = provider.settings.model_copy(update={'standalone_defaults': (StandaloneDefaults(
            entity_id=UUID(ref(98)), payment_terms_id=UUID(ref(22)), base_unit_id=UUID(ref(81)),
            department_id=UUID(ref(81)), price_kind_id=UUID(ref(82)), emirate='Dubai',
            offset_prepayments='Yes'),)})
        refreshed = await service(provider).refresh(original, 'refresh', 123)
        assert refreshed.model_dump_json() == original.model_dump_json()
        assert refreshed.preview.digest == original.preview.digest
        assert provider._frozen_payload(refreshed.basis) == payload
        await provider.aclose()
    asyncio.run(scenario())
