"""User prices do not require any historical row for the selected service."""
import asyncio
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from app.domain import (InvoiceCommand, PreviewLineOverride, PreviewTaxRequest,
                        ServiceSelection, UserProblem, WorkflowFailure)
from app.firstbit_catalog import ItemAccounts, catalog_schema, select_accounts
from app.intent import InvoiceDraft
from app.presentation import preview_text
from app.service import InvoiceService
from scripts.firstbit_fixture import ref
from test_firstbit_production import SyntheticNativeUI, backend
from test_firstbit_tax import TaxFixture


def fixture_without_history():
    fixture = TaxFixture()
    item = fixture.records['Catalog_Items'][0]
    fixture.records['Catalog_Items'].append({**item, 'Ref_Key': ref(55), 'Description': 'Certificate Fee'})
    assert all(r['Item_Key'] != ref(55) for s in fixture.records['Document_InventoryExpense'] for r in s['Inventory'])
    return fixture


def command():
    return InvoiceCommand(catalog_pricing=True, client='ООО Синтетика', invoice_date=date(2026, 9, 1),
        services=(ServiceSelection(query='Certificate Fee', quantity=Decimal(2)),),
        initial_overrides=(PreviewLineOverride(line_number=1, price=Decimal('3500.00'), currency='AED'),))


def service(provider):
    return InvoiceService(provider, timeout=30, journal=provider.journal, allow_real_writes=True)


def test_absent_history_service_edit_refresh_create_tax_pdf_restart(tmp_path):
    fixture = fixture_without_history()
    ui = SyntheticNativeUI(fixture)
    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', ui)
        workflow = service(provider)
        original = command()
        prepared = await workflow.prepare(original, 'catalog', 123)
        assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
        assert prepared.preview.execution_review.policy == 'catalog_services_v1'
        assert prepared.preview.lines[0].source_id is None
        assert prepared.preview.lines[0].source_line_number is None
        assert prepared.preview.tax_amount == 350 and prepared.preview.total == 7350
        assert 'заданы вами' in preview_text(prepared.preview)
        assert 'Основа — указанный счёт' not in preview_text(prepared.preview)
        assert fixture.posts == 0
        # Model/draft round-trip used by the bot must retain explicit pricing.
        assert InvoiceDraft.from_command(original).command().catalog_pricing
        edited = InvoiceCommand(**{**original.model_dump(), 'initial_overrides': (),
            'services': (ServiceSelection(query='Certificate Fee', quantity=Decimal(3)),),
            'preview_overrides': (PreviewLineOverride(line_number=1, price=Decimal(100)),)})
        prepared = await workflow.prepare(edited, 'edit', 123, existing=prepared, old_command=original)
        refreshed = await workflow.refresh(prepared, 'refresh', 123)
        assert refreshed.preview == prepared.preview and refreshed.operation_id == prepared.operation_id
        assert prepared.preview.total == 315 and prepared.preview.tax_amount == 15
        ui.prepared = prepared
        result = await workflow.execute(prepared, 'confirm', 123)
        payload = fixture.created[0]
        assert len(payload['Inventory']) == 1
        row = payload['Inventory'][0]
        assert row['Item_Key'] == ref(55) and Decimal(str(row['Price'])) == 100
        assert Decimal(str(row['Quantity'])) == 3 and Decimal(str(row['VATAmount'])) == 15
        assert row['ConnectionKey'] == '0'
        assert row['OutputVATGLAccount_GL_Key'] == ref(26)
        assert row['ExpenseItem_Key'] == ref(29) and row['IncomeItem_Key'] == ref(28)
        assert result.invoice.posted and result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
        await provider.aclose()
        provider = backend(fixture, tmp_path/'private/operations.sqlite', ui)
        repeated = await service(provider).execute(prepared, 'restart', 123)
        assert repeated == result and fixture.posts == ui.generates == 1
        await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('change', ['missing_price', 'missing_quantity', 'missing_accounts', 'ambiguous_accounts', 'schema', 'deleted_item', 'missing_income', 'missing_expense'])
def test_catalog_never_infers_missing_values_or_ignores_accounting_failure(tmp_path, change):
    fixture = fixture_without_history()
    cmd = command()
    if change == 'missing_price':
        cmd = cmd.model_copy(update={'initial_overrides': (PreviewLineOverride(line_number=1, description='New name'),)})
    elif change == 'missing_quantity':
        cmd = cmd.model_copy(update={'services': (ServiceSelection(query='Certificate Fee'),)})
    elif change == 'missing_accounts':
        fixture.records['InformationRegister_ItemsGLAccounts'] = []
    elif change == 'ambiguous_accounts':
        accounts = fixture.records['InformationRegister_ItemsGLAccounts']
        accounts.append({**accounts[0], 'SalesRevenueGLAccount_Key': ref(26)})
    elif change == 'schema':
        fixture.metadata = fixture.metadata.replace(b'Name="UnitOfMeasure_Key" Type="Edm.Guid"', b'Name="UnitOfMeasure_Key" Type="Edm.String"')
    elif change == 'deleted_item':
        fixture.records['Catalog_Items'][-1]['DeletionMark'] = True
    elif change in ('missing_income', 'missing_expense'):
        fixture.records['Catalog_IncomeItems' if change=='missing_income' else 'Catalog_ExpenseItems'] = []
    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        try:
            prepared = await service(provider).prepare(cmd, 'bad', 123)
        except (UserProblem, WorkflowFailure):
            pass
        else:
            assert prepared.preview.execution_review is None and prepared.preview.write_blocker
        assert fixture.posts == 0
        await provider.aclose()
    asyncio.run(scenario())


def test_catalog_configuration_change_revokes_create(tmp_path):
    fixture = fixture_without_history()
    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        prepared = await service(provider).prepare(command(), 'prepare', 123)
        provider.journal.reserve(prepared, 123)
        fixture.records['InformationRegister_ItemsGLAccounts'][0]['SalesRevenueGLAccount_Key'] = ref(26)
        from app.domain import InvoiceConflict
        with pytest.raises(InvoiceConflict):
            await provider.ensure_draft(prepared.basis, prepared.operation_id)
        assert fixture.posts == 0
        await provider.aclose()
    asyncio.run(scenario())


@pytest.mark.parametrize('deleted', [True, False])
def test_catalog_blocker_identifies_invalid_payment_terms_version(tmp_path, deleted):
    fixture = fixture_without_history()
    entity = 'Catalog_SalesPaymentTermsVersions'
    if deleted:
        fixture.records[entity][0]['DeletionMark'] = True
    else:
        fixture.records[entity] = []

    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        try:
            prepared = await service(provider).prepare(command(), 'blocked', 123)
            assert prepared.preview.execution_review is None
            blocker = prepared.preview.write_blocker
            assert 'PaymentTermsVersion_Key' in blocker and entity in blocker
            assert ('помечена на удаление' if deleted else 'недоступна') in blocker
            assert ref(23) not in blocker
            with pytest.raises(WorkflowFailure):
                await service(provider).execute(prepared, 'confirm', 123)
            assert fixture.posts == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_accounts_specificity_does_not_guess_between_incomparable_scopes():
    raw = fixture_without_history().records['InformationRegister_ItemsGLAccounts'][0]
    parse = lambda r: ItemAccounts.model_validate_json(__import__('json').dumps(r))
    default = parse(raw)
    item = parse({**raw, 'Item_Key': ref(55), 'GLAccount_Key': ref(27)})
    entity = parse({**raw, 'Entity_Key': ref(3)})
    assert select_accounts([default, item], UUID(ref(3)), UUID(ref(55))) == item
    with pytest.raises(UserProblem):
        select_accounts([default, item, entity], UUID(ref(3)), UUID(ref(55)))
    both = parse({**raw, 'Entity_Key': ref(3), 'Item_Key': ref(55)})
    assert select_accounts([default, item, entity, both], UUID(ref(3)), UUID(ref(55))) == both


def test_catalog_schema_checks_navigation():
    fixture = fixture_without_history()
    catalog_schema(fixture.metadata)
    from app.domain import BackendFailure
    with pytest.raises(BackendFailure):
        catalog_schema(fixture.metadata.replace(b'Type="StandardODATA.Catalog_UOMClassifier"', b'Type="StandardODATA.Catalog_UOM"'))


def test_twenty_explicit_rows_remain_separate(tmp_path):
    fixture = fixture_without_history()
    async def scenario():
        provider = backend(fixture, tmp_path/'private/operations.sqlite', SyntheticNativeUI(fixture))
        cmd = command().model_copy(update={
            'services': tuple(ServiceSelection(query='Certificate Fee', quantity=Decimal(1)) for _ in range(20)),
            'initial_overrides': tuple(PreviewLineOverride(line_number=i, price=Decimal(i)) for i in range(1, 21))})
        prepared = await service(provider).prepare(cmd, 'many', 123)
        assert len(prepared.preview.lines) == 20
        assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
        assert prepared.preview.total == Decimal('220.50')
        await provider.aclose()
    asyncio.run(scenario())
