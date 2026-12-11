"""Independent legacy and current wire layouts for the same accounting contract."""
import asyncio
import json
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from xml.etree.ElementTree import fromstring, SubElement, tostring

import httpx
import pytest

from app.domain import BackendFailure, ResolvedInvoiceCommand, WorkflowFailure, WritesDisabled
from app.firstbit import FirstBit
from app.firstbit_production import full_execution_schema
from app.service import InvoiceService
from scripts.firstbit_fixture import FirstBitFixture, ref
from test_firstbit import provider as readonly_provider
from test_firstbit_production import SyntheticNativeUI, backend
from test_firstbit_tax import TaxFixture
from test_firstbit_write import prepare
from test_vat_inclusive import inclusive_fixture


OFFSET_FLAGS = ('AllowOffsettingPrepaymentsWithNoOrderAgainstAnyOrders',
                'AllowOffsettingPrepaymentsWithNoProjectAgainstAnyProjects')


def migrate_invoice(row):
    row['PricesIncludeVAT'] = row.pop('AmountVATIn')
    row['OffsetPrepaymentsAutomatically'] = row.pop('OffsetAdvancesDebtsAutomatically')
    row.update(dict.fromkeys(OFFSET_FLAGS, False), Prepayment=[])
    for stage in row['PaymentTermsStages']:
        stage['BlockProcessing'] = stage.pop('BlockSupplying')
        stage['DueDate'] = stage.pop('PayDate')


class AdaptiveTaxFixture(TaxFixture):
    current = False

    def add_prepayment_metadata(self, root):
        expense = root.find("EntityType[@Name='Document_InventoryExpense']")
        for key in OFFSET_FLAGS:
            SubElement(expense, 'Property', Name=key, Type='Edm.Boolean')
        SubElement(expense, 'Property', Name='Prepayment',
                   Type='Collection(StandardODATA.Document_InventoryExpense_Prepayment_RowType)')
        SubElement(root, 'ComplexType', Name='Document_InventoryExpense_Prepayment_RowType')

    def add_current_rows(self, document):
        for row in document['Inventory']:
            unit_set = row['UnitOfMeasure_Type'].split('.')[1]
            item = next(r for r in self.records['Catalog_Items'] if r['Ref_Key'] == row['Item_Key'])
            unit = next(r for r in self.records[unit_set] if r['Ref_Key'] == row['UnitOfMeasure'])
            total, vat = Decimal(str(row['AmountTotal'])), Decimal(str(row['VATAmount']))
            row.update(DELETERetentionPeriod='0', ItemDescription=item['Description'],
                       UOMInternationalAbbreviation=unit['InternationalAbbreviation'],
                       TotalDueOnInvoiceDate=float(total), VATAmountPayableOnInvoiceDate=float(vat),
                       VATCalculationBaseOnInvoiceDate=float(total - vat))

    def migrate(self):
        root = fromstring(self.metadata)
        for prop in root.iter('Property'):
            aliases = {'AmountVATIn': 'PricesIncludeVAT', 'OffsetAdvancesDebtsAutomatically': 'OffsetPrepaymentsAutomatically',
                       'BlockSupplying': 'BlockProcessing', 'PayDate': 'DueDate',
                       'CompanyTRN': 'Delete_CompanyTRN', 'EntityTRN': 'Delete_EntityTRN'}
            name = prop.attrib['Name']
            prop.set('Name', aliases.get(name, name))
        self.add_prepayment_metadata(root)
        expense = root.find("EntityType[@Name='Document_InventoryExpense']")
        inventory_name = expense.find("Property[@Name='Inventory']").attrib['Type'].split('.')[-1][:-1]
        inventory_type = root.find(f"ComplexType[@Name='{inventory_name}']")
        for kind, keys in {
            'Edm.Int64': ('DELETERetentionPeriod',),
            'Edm.String': ('ItemDescription', 'UOMInternationalAbbreviation'),
            'Edm.Double': ('TotalDueOnInvoiceDate', 'VATAmountPayableOnInvoiceDate', 'VATCalculationBaseOnInvoiceDate'),
        }.items():
            for key in keys:
                SubElement(inventory_type, 'Property', Name=key, Type=kind)
        for unit in ('Catalog_UOMClassifier', 'Catalog_UOM'):
            SubElement(root.find(f"EntityType[@Name='{unit}']"), 'Property',
                       Name='InternationalAbbreviation', Type='Edm.String')
            for row in self.records[unit]:
                row['InternationalAbbreviation'] = 'pcs'
        self.metadata = tostring(root)
        for row in [*self.records['Document_InventoryExpense'], *self.created]:
            migrate_invoice(row)
            self.add_current_rows(row)
        self.current = True

    def respond(self, request):
        if self.current and request.method == 'POST':
            document = json.loads(request.content)
            assert 'AmountVATIn' not in document and type(document['PricesIncludeVAT']) is bool
            assert 'OffsetAdvancesDebtsAutomatically' not in document
            assert document['OffsetPrepaymentsAutomatically'] in ('Yes', 'No')
            assert not (set(OFFSET_FLAGS) | {'Prepayment'}) & document.keys()
            for stage in document['PaymentTermsStages']:
                assert {'DueDate', 'BlockProcessing'} <= stage.keys()
                assert not {'PayDate', 'BlockSupplying'} & stage.keys()
            for row in document['Inventory']:
                assert not {'DELETERetentionPeriod', 'ItemDescription', 'UOMInternationalAbbreviation',
                            'TotalDueOnInvoiceDate', 'VATAmountPayableOnInvoiceDate',
                            'VATCalculationBaseOnInvoiceDate'} & row.keys()
            response = super().respond(request)
            self.created[-1].update(dict.fromkeys(OFFSET_FLAGS, False), Prepayment=[])
            self.add_current_rows(self.created[-1])
            return response
        if self.current and request.url.path.endswith('/Document_TaxInvoice'):
            for document in self.tax:
                if 'CompanyTRN' in document:
                    document['Delete_CompanyTRN'] = document.pop('CompanyTRN')
                    document['Delete_EntityTRN'] = document.pop('EntityTRN')
                    for row in document['Inventory']:
                        row['PricesIncludeVAT'] = row.pop('AmountVATIn')
        return super().respond(request)


@pytest.mark.parametrize(('migrate_at', 'inclusive'), [
    ('before_preview', True), ('after_preview', False), ('after_issue', False),
])
def test_adaptive_native_lifecycle_uses_approved_legacy_pin_and_same_operation(tmp_path, migrate_at, inclusive):
    fixture = AdaptiveTaxFixture()
    if inclusive:
        inclusive_fixture(fixture)
    old_pin = full_execution_schema(fixture.metadata).sha256
    ui = SyntheticNativeUI(fixture, auto_posted=False)
    path = tmp_path / 'private/operations.sqlite'

    async def scenario():
        if migrate_at == 'before_preview':
            fixture.migrate()
        provider = backend(fixture, path, ui)
        try:
            prepared = await prepare(provider)
            assert prepared.preview.price_includes_tax is inclusive
            assert prepared.preview.tax_amount == Decimal('150.00')
            assert prepared.preview.total == Decimal('3150.00')
            ui.prepared = prepared
            if migrate_at == 'after_preview':
                fixture.migrate()
            assert provider.schema_sha256 == full_execution_schema(fixture.metadata).sha256 == old_pin
            assert prepared.preview.execution_review.schema_sha256 == old_pin
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            result = await service.execute(prepared, 'confirmed', 123)
            assert result.invoice.preview_digest == prepared.preview.digest
            assert result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
        finally:
            await provider.aclose()
        if migrate_at == 'after_issue':
            fixture.migrate()
        provider = backend(fixture, path, ui)
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            assert await service.execute(prepared, 'restart', 123) == result
            assert fixture.posts == ui.posts == ui.generates == ui.tax_posts == ui.prints == 1
        finally:
            await provider.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize('fault', [None, 'unregistered', 'legacy', 'unposted', 'mixed', 'buyer_trn',
                                  'buyer_inactive', 'buyer_vat_status', 'supplier_trn', 'pdf_swapped',
                                  'pdf_unlabeled', 'pdf_shifted', 'pdf_same_side', 'pdf_unexpected_buyer_trn'])
def test_retired_tax_trns_require_exact_registration_and_pdf_evidence(tmp_path, fault):
    fixture = AdaptiveTaxFixture()
    if fault != 'legacy':
        fixture.migrate()
    buyer = fixture.records['Catalog_Companies'][0]
    unregistered_buyer = fault in ('unregistered', 'pdf_same_side', 'pdf_unexpected_buyer_trn')
    buyer['VATTaxpayer'] = not unregistered_buyer
    if unregistered_buyer:
        buyer['TRN'] = ''
    succeeds = fault in (None, 'unregistered')
    path = tmp_path / 'private/operations.sqlite'

    class RetiredTrnUI(SyntheticNativeUI):
        async def generate_tax_invoice(self, *args, **kwargs):
            await super().generate_tax_invoice(*args, **kwargs)
            tax = fixture.tax[0]
            tax['CompanyTRN'] = ''
            if fault != 'mixed':
                tax['EntityTRN'] = ''
            if fault == 'buyer_trn':
                buyer['TRN'] = 'OTHER-BUYER-TRN'
            elif fault == 'buyer_inactive':
                buyer['Inactive'] = True
            elif fault == 'buyer_vat_status':
                buyer['VATTaxpayer'] = False
            elif fault == 'supplier_trn':
                fixture.vat_registrations[0]['TRNVAT'] = 'OTHER-SUPPLIER-TRN'

        async def print_tax_invoice(self, reference, number, before_action):
            import pymupdf

            await before_action()
            self.prints += 1
            issuer, recipient = self.prepared.preview.issuer.tax_number, self.prepared.preview.recipient.tax_number
            if fault == 'pdf_swapped':
                issuer, recipient = recipient, issuer
            elif fault == 'pdf_unexpected_buyer_trn':
                recipient = 'UNEXPECTED-BUYER-TRN'
            label = 'Registration:' if fault == 'pdf_unlabeled' else 'TRN:'
            buyer_row = 130 if fault != 'pdf_shifted' else 150
            buyer_label_x = 290 if fault == 'pdf_same_side' else 405
            with pymupdf.open() as document:
                page = document.new_page(width=842, height=595)
                page.insert_text((30, 30), f'Tax Invoice {number}')
                page.insert_text((35, 130), label)
                page.insert_text((125, 130), issuer)
                page.insert_text((buyer_label_x, buyer_row), label)
                if recipient is not None:
                    page.insert_text((510, buyer_row), recipient)
                page.insert_text((510, 170), 'Another field below the TRN row')
                return document.tobytes()

    ui = RetiredTrnUI(fixture, auto_posted=fault != 'unposted')

    async def scenario():
        provider = backend(fixture, path, ui)
        try:
            prepared = await prepare(provider)
            ui.prepared = prepared
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            if succeeds:
                result = await service.execute(prepared, 'confirm', 123)
                assert result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
            else:
                pdf_rejected = fault.startswith('pdf_')
                with pytest.raises(WorkflowFailure) as caught:
                    await service.execute(prepared, 'confirm', 123)
                assert caught.value.stage == ('tax_pdf' if pdf_rejected else 'readback_mismatch')
                assert ui.prints == int(pdf_rejected)
                assert provider.journal.get(prepared.operation_id).pdf is None
                assert not (path.parent / 'native-pdf').exists()
        finally:
            await provider.aclose()

        provider = backend(fixture, path, ui)
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            if succeeds:
                assert await service.execute(prepared, 'restart', 123) == result
                assert ui.prints == 1
            else:
                with pytest.raises(WorkflowFailure):
                    await service.execute(prepared, 'restart', 123)
            assert fixture.posts == ui.posts == ui.generates == 1
            assert ui.tax_posts == 0 and len(fixture.tax) == 1
            assert fixture.tax[0]['Posted'] is (fault != 'unposted')
        finally:
            await provider.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize('current', [True, False])
def test_writer_requires_neutral_prepayments_whenever_published(tmp_path, current):
    fixture = AdaptiveTaxFixture()
    if current:
        fixture.migrate()
    else:
        root = fromstring(fixture.metadata)
        fixture.add_prepayment_metadata(root)
        fixture.metadata = tostring(root)
        fixture.records['Document_InventoryExpense'][0].update(dict.fromkeys(OFFSET_FLAGS, False), Prepayment=[])
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)
        try:
            prepared = await prepare(provider)
            fixture.records['Document_InventoryExpense'][0][OFFSET_FLAGS[0]] = True
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            with pytest.raises(WorkflowFailure):
                await service.execute(prepared, 'confirm', 123)
            assert fixture.posts == ui.posts == ui.generates == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize('change', [
    'both_vat_fields', 'wrong_vat_type', 'unknown_vat_name', 'unknown_stage_name', 'pin',
    'missing_prepayment_type', 'duplicate_prepayment_type', 'incomplete_prepayment', 'wrong_derived_type',
])
def test_current_writer_blocks_unreviewed_metadata(change):
    fixture = AdaptiveTaxFixture()
    old_pin = full_execution_schema(fixture.metadata).sha256
    fixture.migrate()
    root = fromstring(fixture.metadata)
    invoice = root.find("EntityType[@Name='Document_InventoryExpense']")
    vat = invoice.find("Property[@Name='PricesIncludeVAT']")
    if change == 'both_vat_fields':
        SubElement(invoice, 'Property', Name='AmountVATIn', Type='Edm.Boolean')
    elif change == 'wrong_vat_type':
        vat.set('Type', 'Edm.String')
    elif change == 'unknown_vat_name':
        vat.set('Name', 'UnknownVATFlag')
    elif change == 'unknown_stage_name':
        next(p for p in root.iter('Property') if p.attrib['Name'] == 'DueDate').set('Name', 'UnknownDate')
    elif change == 'missing_prepayment_type':
        root.remove(root.find("ComplexType[@Name='Document_InventoryExpense_Prepayment_RowType']"))
    elif change == 'duplicate_prepayment_type':
        SubElement(root, 'ComplexType', Name='Document_InventoryExpense_Prepayment_RowType')
    elif change == 'incomplete_prepayment':
        invoice.remove(invoice.find(f"Property[@Name='{OFFSET_FLAGS[0]}']"))
    elif change == 'wrong_derived_type':
        next(p for p in root.iter('Property') if p.attrib['Name'] == 'VATAmountPayableOnInvoiceDate').set('Type', 'Edm.String')
    else:
        vat.set('Nullable', 'true')
    with pytest.raises(WritesDisabled if change == 'pin' else BackendFailure):
        full_execution_schema(tostring(root)).require_approved(old_pin)


def test_changed_approved_fingerprint_after_preview_stops_refresh(tmp_path):
    fixture = AdaptiveTaxFixture()
    fixture.migrate()
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)
        try:
            prepared = await prepare(provider)
            assert prepared.preview.execution_review is not None
            root = fromstring(fixture.metadata)
            invoice = root.find("EntityType[@Name='Document_InventoryExpense']")
            invoice.find("Property[@Name='PricesIncludeVAT']").set('Nullable', 'true')
            fixture.metadata = tostring(root)
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            with pytest.raises(WorkflowFailure) as failure:
                await service.refresh(prepared, 'changed-schema', 123)
            assert failure.value.stage == 'schema'
            assert fixture.posts == ui.posts == ui.generates == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(('key', 'mismatch'), [
    ('DELETERetentionPeriod', '1'), ('ItemDescription', 'Unrelated item'),
    ('UOMInternationalAbbreviation', 'kg'), ('VATCalculationBaseOnInvoiceDate', 0),
    ('VATAmountPayableOnInvoiceDate', '100'), ('UnreviewedAnalytics', 'nonempty'),
])
def test_current_writer_blocks_unverified_inventory_fields(tmp_path, key, mismatch):
    fixture = AdaptiveTaxFixture()
    fixture.migrate()
    fixture.records['Document_InventoryExpense'][0]['Inventory'][0][key] = mismatch
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)
        try:
            prepared = await prepare(provider)
            assert prepared.preview.execution_review is None and prepared.preview.write_blocker
            assert fixture.posts == ui.posts == ui.generates == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_current_failed_derived_readback_never_posts_or_recreates(tmp_path):
    class WrongDerivedRecord(AdaptiveTaxFixture):
        def respond(self, request):
            result = super().respond(request)
            if request.method == 'POST':
                self.created[-1]['Inventory'][0]['TotalDueOnInvoiceDate'] = 0
            return result

    fixture = WrongDerivedRecord()
    fixture.migrate()
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'private/operations.sqlite', ui)
        try:
            prepared = await prepare(provider)
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            for request_id in ('confirm', 'retry'):
                with pytest.raises(WorkflowFailure):
                    await service.execute(prepared, request_id, 123)
                assert fixture.posts == 1 and ui.posts == ui.generates == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_concurrent_readers_keep_their_fresh_wire_layouts():
    old = FirstBitFixture()
    current = FirstBitFixture()
    current.metadata = current.metadata.replace(b'Name="AmountVATIn"', b'Name="PricesIncludeVAT"')
    source = current.records['Document_InventoryExpense'][0]
    source['PricesIncludeVAT'] = source.pop('AmountVATIn')

    async def scenario():
        old_started = asyncio.Event()
        current_inspected = asyncio.Event()
        legacy_task = ContextVar('legacy_task', default=False)

        async def respond(request):
            if legacy_task.get():
                if request.url.path.endswith('/Catalog_Companies'):
                    old_started.set()
                    await current_inspected.wait()
                return old.respond(request)
            if request.url.path.endswith('/Catalog_Companies'):
                current_inspected.set()
            return current.respond(request)

        original = readonly_provider(old)
        provider = FirstBit(original.settings, transport=httpx.MockTransport(respond))
        await original.aclose()
        command = ResolvedInvoiceCommand(client_id=ref(1), invoice_date=date(2026, 9, 1))
        async def resolve_legacy():
            legacy_task.set(True)
            return await provider.resolve_basis(command)
        try:
            legacy = asyncio.create_task(resolve_legacy())
            await asyncio.wait_for(old_started.wait(), 2)
            modern = asyncio.create_task(provider.resolve_basis(command))
            a, b = await asyncio.wait_for(asyncio.gather(legacy, modern), 2)
            assert a.preview.digest == b.preview.digest
            for fixture, field in ((old, 'AmountVATIn'), (current, 'PricesIncludeVAT')):
                request = next(r for r in fixture.calls if r.url.path.endswith('/Document_InventoryExpense'))
                assert field in request.url.params['$select'].split(',')
        finally:
            await provider.aclose()

    asyncio.run(scenario())
