"""Explicit VAT treatment survives the synthetic native invoice lifecycle."""
import asyncio
import copy
from datetime import date
from decimal import Decimal

import pytest

from app.domain import InvoiceCommand, InvoiceConflict, PreparedInvoice, PreviewLineOverride, PreviewTaxRequest, ServiceSelection, TaxRequest, UserProblem
from app.language import initial_tax_literal
from app.numbers import explicit_tax_rate, explicit_tax_treatment
from app.service import InvoiceService
from scripts.firstbit_fixture import ref
from test_firstbit_production import SyntheticNativeUI, backend
from test_firstbit_tax import TaxFixture


@pytest.mark.parametrize('phrase,mode', [('Out of Scope', 'outside_scope'),
    ('Экспорт 0 процентов', 'export'), ('VAT 5%', 'rate'),
    ('Измени налоговую ставку на 5%', 'rate'), ('VAT rate to 5%', 'rate'),
    ('Измени налоговую ставку на пять процентов', 'rate')])
def test_tax_treatment_is_grounded_in_literal_words(phrase, mode):
    request = initial_tax_literal(phrase)
    assert request.mode == mode
    if mode == 'rate':
        assert request.rate == explicit_tax_rate(phrase)[0] == Decimal(5)


@pytest.mark.parametrize('phrase', ['not Export', 'не экспорт', 'Export пять запятая ноль процентов', 'Export 5%'])
def test_ambiguous_or_nonzero_export_is_rejected(phrase):
    with pytest.raises(UserProblem):
        explicit_tax_treatment(phrase)


@pytest.mark.parametrize('source', ['not Export', 'Export пять запятая ноль процентов'])
def test_narrow_model_span_cannot_drop_negation_or_rate(source):
    with pytest.raises(UserProblem):
        explicit_tax_treatment('Export', source=source)


@pytest.mark.parametrize('mode,rate,tax_id', [('rate', Decimal(5), 6),
    ('outside_scope', None, 83), ('export', None, 84)])
def test_changed_tax_profile_native_flow_and_restart(tmp_path, mode, rate, tax_id):
    fixture = TaxFixture()
    for key, label, flag in [(83, 'Out of Scope', 'OutOfScope'), (84, 'Export (0%)', 'Export')]:
        profile = copy.deepcopy(fixture.records['Catalog_VATRates'][0])
        profile.update(Ref_Key=ref(key), Description=label, Rate=0)
        profile[flag] = True
        fixture.records['Catalog_VATRates'].append(profile)
    if mode == 'rate':
        source = fixture.records['Document_InventoryExpense'][0]
        for row in source['Inventory']:
            row.update(VATRate_Key=ref(83), VATAmount='0', AmountTotal=row['Amount'])
        source['DocumentAmount'] = source['PaymentTermsStages'][0]['Amount'] = '3000.00'
    fixture.records['Document_InventoryExpense'][0]['TaxInvoiceIsRequired'] = False
    ui = SyntheticNativeUI(fixture, auto_posted=False)
    path = tmp_path / 'operations.sqlite'

    async def scenario():
        provider = backend(fixture, path, ui)
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            prepared = await service.prepare(InvoiceCommand(client='ООО Синтетика',
                invoice_date=date(2026, 9, 1), tax=TaxRequest(mode=mode, rate=rate)), 'prepare', 123)
            assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
            assert all(line.tax.tax_id == ref(tax_id) for line in prepared.preview.lines)
            refreshed = await service.refresh(prepared, 'refresh', 123)
            assert refreshed.preview.digest == prepared.preview.digest
            payload = provider._frozen_payload(refreshed.basis)
            assert payload['TaxInvoiceIsRequired'] is True
            assert all(str(row['VATRate_Key']) == ref(tax_id) for row in payload['Inventory'])
            assert all(str(row['OutputVATGLAccount_GL_Key']) == ref(26) for row in payload['Inventory'])
            assert all(str(row['IncomeItem_Key']) == ref(28) for row in payload['Inventory'])
            assert all(request.method == 'GET' for request in fixture.calls)
            ui.prepared = refreshed
            result = await service.execute(refreshed, 'confirm', 123)
            assert result.invoice.posted and result.tax_invoice.posted and result.pdf.content.startswith(b'%PDF-')
            assert all(row['VATRate_Key'] == ref(tax_id) for row in fixture.tax[0]['Inventory'])
        finally:
            await provider.aclose()
        provider = backend(fixture, path, ui)
        try:
            stored = provider.journal.get(refreshed.operation_id)
            restored = PreparedInvoice.model_validate_json(stored.prepared.model_dump_json())
            assert restored.preview.digest == refreshed.preview.digest
            assert provider._frozen_payload(restored.basis) == payload
            repeated = await InvoiceService(provider, journal=provider.journal, allow_real_writes=True).execute(restored, 'restart', 123)
            assert repeated == result
            assert fixture.posts == ui.posts == ui.generates == ui.tax_posts == ui.prints == 1
        finally:
            await provider.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize('header', ['TaxableByVAT', 'ForExport', 'NotTaxableByVAT'])
def test_explicit_matching_rate_requires_tax_invoice_and_default_stays_unchanged(tmp_path, header):
    fixture = TaxFixture()
    fixture.records['Document_InventoryExpense'][0].update(TaxationVAT=header, TaxInvoiceIsRequired=False)
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'operations.sqlite', ui)
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            command = InvoiceCommand(client='ООО Синтетика', invoice_date=date(2026, 9, 1))
            default = await service.prepare(command, 'default', 123)
            if header == 'TaxableByVAT':
                assert provider._frozen_payload(default.basis)['TaxInvoiceIsRequired'] is False
            else:
                assert default.preview.execution_review is None and default.preview.write_blocker
            explicit = await service.prepare(command.model_copy(update={'tax': TaxRequest(mode='rate', rate=Decimal(5))}), 'explicit', 123)
            assert explicit.preview.execution_review is not None, explicit.preview.write_blocker
            assert provider._frozen_payload(explicit.basis)['TaxInvoiceIsRequired'] is True
            refreshed = await service.refresh(explicit, 'refresh', 123)
            assert refreshed.preview.digest == explicit.preview.digest
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_catalog_explicit_rate_requires_tax_invoice(tmp_path):
    fixture = TaxFixture()
    fixture.records['Document_InventoryExpense'][0]['TaxInvoiceIsRequired'] = False

    async def scenario():
        provider = backend(fixture, tmp_path / 'operations.sqlite', SyntheticNativeUI(fixture))
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            command = InvoiceCommand(client='ООО Синтетика', invoice_date=date(2026, 9, 1), catalog_pricing=True,
                services=(ServiceSelection(query=fixture.records['Catalog_Items'][0]['Description'], quantity=Decimal(1)),),
                initial_overrides=(PreviewLineOverride(line_number=1, price=Decimal(100), tax=PreviewTaxRequest(mode='rate', rate=Decimal(5))),))
            prepared = await service.prepare(command, 'prepare', 123)
            assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
            assert provider._frozen_payload(prepared.basis)['TaxInvoiceIsRequired'] is True
            # A prior admitted catalogue preview with a same-profile override
            # lacked the new explicit-lines reference and froze the old flag.
            candidate = prepared.preview.model_copy(update={'execution_review': None})
            legacy_review = await provider._plan(candidate, prepared.basis.client_id)
            legacy_preview = candidate.model_copy(update={'execution_review': legacy_review})
            legacy_basis = prepared.basis.model_copy(update={'preview': legacy_preview})
            assert provider._frozen_payload(legacy_basis)['TaxInvoiceIsRequired'] is False
            assert await provider._plan(legacy_preview, legacy_basis.client_id) == legacy_review
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_explicit_historical_tax_accounting_change_revokes_create(tmp_path):
    fixture = TaxFixture()

    async def scenario():
        provider = backend(fixture, tmp_path / 'operations.sqlite', SyntheticNativeUI(fixture))
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            prepared = await service.prepare(InvoiceCommand(client='ООО Синтетика', invoice_date=date(2026, 9, 1),
                tax=TaxRequest(mode='rate', rate=Decimal(5))), 'prepare', 123)
            provider.journal.reserve(prepared, 123)
            fixture.records['InformationRegister_ItemsGLAccounts'][0]['SalesRevenueGLAccount_Key'] = ref(26)
            with pytest.raises(InvoiceConflict):
                await provider.ensure_draft(prepared.basis, prepared.operation_id)
            assert fixture.posts == 0
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_preview_tax_edit_overrides_global_tax_and_keeps_distinct_rows(tmp_path):
    fixture = TaxFixture()
    for key, label, flag in [(83, 'Out of Scope', 'OutOfScope'), (84, 'Export (0%)', 'Export')]:
        profile = copy.deepcopy(fixture.records['Catalog_VATRates'][0])
        profile.update(Ref_Key=ref(key), Description=label, Rate=0)
        profile[flag] = True
        fixture.records['Catalog_VATRates'].append(profile)
    ui = SyntheticNativeUI(fixture)

    async def scenario():
        provider = backend(fixture, tmp_path / 'operations.sqlite', ui)
        try:
            service = InvoiceService(provider, journal=provider.journal, allow_real_writes=True)
            command = InvoiceCommand(client='ООО Синтетика', invoice_date=date(2026, 9, 1),
                tax=TaxRequest(mode='outside_scope'))
            original = await service.prepare(command, 'prepare', 123)
            edited_command = InvoiceCommand(**{**command.model_dump(), 'preview_overrides': (
                PreviewLineOverride(line_number=2, tax=PreviewTaxRequest(mode='export')), )})
            edited = await service.prepare(edited_command, 'edit', 123, existing=original, old_command=command)
            assert edited.preview.execution_review is not None
            assert [line.tax.tax_id for line in edited.preview.lines] == [ref(83), ref(84)]
            assert edited.preview.digest != original.preview.digest
            assert edited.operation_id != original.operation_id
            refreshed = await service.refresh(edited, 'refresh', 123)
            assert refreshed.preview.digest == edited.preview.digest
            assert all(request.method == 'GET' for request in fixture.calls)
        finally:
            await provider.aclose()

    asyncio.run(scenario())


def test_telegram_builder_restart_mixed_tax_native_pdf(tmp_path):
    import json
    import httpx
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app

    fixture = TaxFixture()
    for key, label, flag in [(83, 'Out of Scope', 'OutOfScope'), (84, 'Export (0%)', 'Export')]:
        profile = copy.deepcopy(fixture.records['Catalog_VATRates'][0])
        profile.update(Ref_Key=ref(key), Description=label, Rate=0)
        profile[flag] = True
        fixture.records['Catalog_VATRates'].append(profile)
    ui = SyntheticNativeUI(fixture, auto_posted=False)
    path = tmp_path/'operations.sqlite'
    messages, documents = [], []
    provider = backend(fixture, path, ui)
    settings = Settings(token='123:'+'x'*32, webhook_secret='y'*32, allowed_users=frozenset({123}),
        mode='firstbit_write', onec_write_enabled=True, operation_db=path,
        firstbit_write_schema_sha256=provider.schema_sha256)

    def telegram(request):
        method = request.url.path.rsplit('/', 1)[1]
        if method in ('answerCallbackQuery', 'editMessageReplyMarkup'):
            return httpx.Response(200, json={'ok': True, 'result': True})
        if method == 'sendDocument':
            documents.append(request.content)
        else:
            assert method == 'sendMessage'
            messages.append(json.loads(request.content))
        return httpx.Response(200, json={'ok': True, 'result': {
            'message_id': len(messages), 'chat': {'id': 123, 'type': 'private'}}})

    number = 0
    def send(client, text=None, data=None):
        nonlocal number
        number += 1
        sender = {'id': 123, 'is_bot': False}
        message = {'message_id': number, 'chat': {'id': 123, 'type': 'private'}}
        update = {'update_id': number}
        if data is None:
            update['message'] = {**message, 'from': sender, 'text': text}
        else:
            update['callback_query'] = {'id': str(number), 'from': sender, 'message': message, 'data': data}
        assert client.post('/telegram/webhook', json=update,
            headers={'X-Telegram-Bot-Api-Secret-Token': 'y'*32}).status_code == 200

    app = create_app(settings, backend=provider, telegram_transport=httpx.MockTransport(telegram))
    with TestClient(app) as client:
        send(client, 'Сформируй счет для ООО Синтетика за сентябрь 2026 года')
        send(client, data=messages[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data'])
        builder = app.state.bot.builders[123]
        send(client, data=f'build:{builder.token}:item0')
        send(client, '150')
        send(client, '2')
        old_tax_button = f'build:{builder.token}:taxvat'
        assert not builder.rows and fixture.posts == 0
    asyncio.run(provider.aclose())

    provider = backend(fixture, path, ui)
    app = create_app(settings, backend=provider, telegram_transport=httpx.MockTransport(telegram))
    with TestClient(app) as client:
        builder = app.state.bot.builders[123]
        assert builder.quantity == 2 and builder.price.price == 150 and not builder.rows
        send(client, data=old_tax_button)
        assert '/retry' in messages[-1]['text']
        assert not builder.rows
        send(client, '/retry')
        button = f'build:{builder.token}:taxvat'
        send(client, data=button)
        send(client, data=button)
        assert len(builder.rows) == 1
        for tax in ('outside', 'export'):
            send(client, data=f'build:{builder.token}:item0')
            send(client, '100')
            send(client, '1')
            send(client, data=f'build:{builder.token}:tax{tax}')
        send(client, data=f'build:{builder.token}:done')
        prepared = app.state.bot.pending[123].prepared
        assert prepared.preview.execution_review is not None, prepared.preview.write_blocker
        assert [line.tax.tax_id for line in prepared.preview.lines] == [ref(6), ref(83), ref(84)]
        assert prepared.preview.total == 515
        assert all(call.method == 'GET' for call in fixture.calls)
        ui.prepared = prepared
        confirm = messages[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
        send(client, data=confirm)
        send(client, data=confirm)
        assert fixture.posts == ui.posts == ui.generates == ui.tax_posts == ui.prints == 1
        assert fixture.created[0]['Posted'] and fixture.tax[0]['Posted']
        assert [row['VATRate_Key'] for row in fixture.created[0]['Inventory']] == [ref(6), ref(83), ref(84)]
        assert [row['VATRate_Key'] for row in fixture.tax[0]['Inventory']] == [ref(6), ref(83), ref(84)]
        assert len(documents) == 1 and b'%PDF-' in documents[0]
    asyncio.run(provider.aclose())
