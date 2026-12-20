"""Explicit user-priced service rows and their current catalogue accounting."""
import hashlib
import json
from decimal import Decimal
from urllib.parse import quote, urlencode
from uuid import UUID
from xml.etree import ElementTree as ET

from app.domain import (BackendFailure, ExternalModel, InvoiceLine, Label,
                        PreviewTaxRequest, UserProblem)
from app.firstbit import Item, Page, Record, ZERO
from app.http import bounded_request


REGISTER = 'InformationRegister_ItemsGLAccounts'
CATALOG_REFERENCE = 'CATALOG user prices'


class CatalogItem(Item):
    DataVersion: Label
    UnitOfMeasure_Key: UUID
    BusinessActivity_Key: UUID
    VATRate_Key: UUID


class ItemAccounts(ExternalModel):
    Entity_Key: UUID
    Item_Key: UUID
    ItemType: str
    GLAccount_Key: UUID
    SalesRevenueGLAccount_Key: UUID
    OutputVATGLAccount_Key: UUID
    TradeDiscountsGLAccount_Key: UUID


class SaleAnalytic(Record):
    DataVersion: Label
    Description: Label
    IsFolder: bool
    PredefinedDataName: str


SALE_ANALYTICS = {'Catalog_IncomeItems': 'SalesRevenue', 'Catalog_ExpenseItems': 'CostSales'}


SCHEMA_FIELDS = {
    'Catalog_Items': {
        **{key: 'Edm.Guid' for key in ('Ref_Key', 'UnitOfMeasure_Key', 'BusinessActivity_Key', 'VATRate_Key')},
        **{key: 'Edm.String' for key in ('Description', 'Code', 'DataVersion', 'ItemType')},
        **{key: 'Edm.Boolean' for key in ('DeletionMark', 'IsFolder', 'Inactive')}},
    REGISTER: {key: 'Edm.String' if key == 'ItemType' else 'Edm.Guid' for key in ItemAccounts.model_fields}}
SCHEMA_FIELDS.update({entity: {'Ref_Key': 'Edm.Guid', 'DeletionMark': 'Edm.Boolean',
    'IsFolder': 'Edm.Boolean', 'DataVersion': 'Edm.String', 'Description': 'Edm.String',
    'PredefinedDataName': 'Edm.String'} for entity in SALE_ANALYTICS})


def catalog_schema(raw):
    """An additive, explicit schema gate; never replaces the approved writer pin."""
    root = ET.fromstring(raw)
    local = lambda node: node.tag.rsplit('}', 1)[-1]
    types = {schema.attrib['Namespace'] + '.' + node.attrib['Name']: node
             for schema in root.iter() if local(schema) == 'Schema'
             for node in schema if local(node) in ('EntityType', 'Association')}
    sets = {node.attrib['Name']: node for node in root.iter() if local(node) == 'EntitySet'}
    critical = {}
    try:
        for name, fields in SCHEMA_FIELDS.items():
            binding = sets[name]
            if binding.attrib['EntityType'] != 'StandardODATA.' + name:
                raise ValueError()
            node = types[binding.attrib['EntityType']]
            props = {p.attrib['Name']: p for p in node if local(p) == 'Property'}
            critical[name] = dict(binding.attrib)
            for key, kind in fields.items():
                if props[key].attrib['Type'] != kind:
                    raise ValueError()
                critical[name + '.' + key] = dict(props[key].attrib)
        item = types['StandardODATA.Catalog_Items']
        nav = next(p for p in item if local(p) == 'NavigationProperty' and p.attrib['Name'] == 'UnitOfMeasure')
        assoc = types[nav.attrib['Relationship']]
        ends = {p.attrib['Role']: p.attrib for p in assoc if local(p) == 'End'}
        if (ends[nav.attrib['ToRole']]['Type'] != 'StandardODATA.Catalog_UOMClassifier'
                or ends[nav.attrib['FromRole']]['Type'] != 'StandardODATA.Catalog_Items'):
            raise ValueError()
        critical['uom_navigation'], critical['uom_ends'] = dict(nav.attrib), ends
    except (KeyError, ValueError, StopIteration):
        raise BackendFailure('firstbit_catalog_schema_mismatch') from None
    return hashlib.sha256(json.dumps(critical, sort_keys=True).encode()).hexdigest()


async def rows(adapter, entity, model, predicate, top):
    if (entity, model) not in (('Catalog_Items', CatalogItem), (REGISTER, ItemAccounts),
                              *((name, SaleAnalytic) for name in SALE_ANALYTICS)):
        raise BackendFailure('firstbit_path')
    params = {'$format': 'json', '$select': ','.join(model.model_fields), '$filter': predicate, '$top': str(top)}
    raw = await bounded_request(adapter._client, 'GET', adapter.settings.base_url + entity + '?' +
                                urlencode(params, quote_via=quote), limit=1_000_000, deadline=12)
    page = Page[model].model_validate_json(raw)
    if page.next_link or len(page.value) >= top:
        raise UserProblem('Настройки услуги неоднозначны или превышают предел чтения. Проверьте их в 1С.')
    return page.value


async def item_record(adapter, service_id):
    key = UUID(service_id)
    found = await rows(adapter, 'Catalog_Items', CatalogItem, f"Ref_Key eq guid'{key}'", 2)
    if (len(found) != 1 or found[0].Ref_Key != key or found[0].DeletionMark
            or found[0].Inactive or found[0].IsFolder or found[0].UnitOfMeasure_Key == ZERO):
        raise UserProblem('Услуга или её единица измерения недоступна в 1С.')
    return found[0]


def select_accounts(records, entity_id, item_id):
    candidates = [r for r in records if r.Entity_Key in (ZERO, entity_id)
                  and r.Item_Key in (ZERO, item_id) and r.ItemType == 'Service']
    # More specific only when it dominates in BOTH dimensions. Never invent a
    # priority between entity-only and item-only settings with conflicting values.
    scope = lambda r: {k for k in ('Entity_Key', 'Item_Key') if getattr(r, k) != ZERO}
    winners = [r for r in candidates if not any(scope(r) < scope(other) for other in candidates)]
    fields = ('GLAccount_Key', 'SalesRevenueGLAccount_Key', 'OutputVATGLAccount_Key', 'TradeDiscountsGLAccount_Key')
    if not winners or len({tuple(getattr(r, key) for key in fields) for r in winners}) != 1:
        raise UserProblem('Для услуги не настроены однозначные счета учёта в 1С.')
    chosen = winners[0]
    if any(getattr(chosen, key) == ZERO for key in fields[:3]):
        raise UserProblem('Для услуги не заполнены обязательные счета учёта и НДС в 1С.')
    return chosen


async def resolve_catalog_basis(adapter, command, company, contract, vat_field):
    catalog_schema(await adapter._get('$metadata', metadata=True))
    edits = {edit.line_number: edit for edit in command.preview_overrides}
    if not command.services or set(edits) != set(range(1, len(command.services) + 1)):
        raise UserProblem('Укажите цену без НДС и количество для каждой новой услуги.')
    lines = []
    for index, selection in enumerate(command.services, 1):
        edit = edits[index]
        if selection.quantity is None or edit.price is None and edit.amount is None:
            raise UserProblem(f'Укажите цену без НДС и количество для пункта {index}.')
        item = await item_record(adapter, selection.service_id)
        uom = await adapter._record('Catalog_UOMClassifier', item.UnitOfMeasure_Key)
        if item.VATRate_Key == ZERO:
            # A catalogue default may be empty; the user workflow specifies 5%.
            rates = await adapter._rows('Catalog_VATRates', filter='DeletionMark eq false and Rate eq 5', top=20)
            profiles = [adapter._tax_profile(r) for r in rates if not r.Export and not r.Calculated
                        and not r.Exempt and not r.OutOfScope and r.Rate == 5]
            if len(rates) == 20 or len(profiles) != 1:
                raise UserProblem('В 1С не найден однозначный профиль НДС 5%.')
            current_tax = profiles[0]
        else:
            current_tax = adapter._tax_profile(await adapter._record('Catalog_VATRates', item.VATRate_Key))
        tax = await adapter._preview_tax(edit.tax or command.tax.explicit_choice() or PreviewTaxRequest(mode='rate', rate=Decimal(5)), current_tax)
        line = InvoiceLine(service_id=selection.service_id, description=item.Description,
            quantity=selection.quantity, uom=uom.Description, price=Decimal(0), tax=tax,
            subtotal=Decimal(0), tax_amount=Decimal(0), total=Decimal(0))
        lines.append(line.overridden(edit.user_edit(), tax))
    if any(entry.entity_id == contract.Entity_Key for entry in adapter.settings.standalone_defaults):
        return await adapter._compose_basis(command, company, contract, None, tuple(lines))
    # Only the validated header/accounting context comes from a prior document.
    # No item lookup, source-line identity, price, quantity or tax comes from it.
    history = await adapter._history_rows(company, contract, command, vat_field)
    source = next((s for s in history if str(s.Ref_Key) == command.preview_source_id), None) if command.preview_source_id else history[0]
    if source is None or source.DocumentCurrency_Key != contract.AccountsCurrency_Key:
        raise UserProblem('Учётные реквизиты компании изменились. Подготовьте новый preview.')
    return await adapter._compose_basis(command, company, contract, source, tuple(lines))


async def accounting_rows(adapter, preview, primary, *, historical=False, lines=None):
    """Return current new-row accounting and fingerprint evidence for confirmation."""
    schema = catalog_schema(await adapter._get('$metadata', metadata=True))
    records = await rows(adapter, REGISTER, ItemAccounts, "ItemType eq 'Service'", 500)
    evidence, result = [schema], []
    analytics = {}
    for entity, name in SALE_ANALYTICS.items():
        found = await rows(adapter, entity, SaleAnalytic,
            f"PredefinedDataName eq '{name}' and DeletionMark eq false and IsFolder eq false", 2)
        if (len(found) != 1 or found[0].PredefinedDataName != name
                or found[0].DeletionMark or found[0].IsFolder):
            raise UserProblem('В 1С не подтверждены обязательные аналитики продаж услуг. Создание заблокировано.')
        analytics[entity] = found[0].Ref_Key
        evidence.append(found[0].model_dump_json())
    for line in preview.lines if lines is None else lines:
        item = await item_record(adapter, line.service_id)
        account = select_accounts(records, primary.Entity_Key, item.Ref_Key)
        uom = await adapter._record('Catalog_UOMClassifier', item.UnitOfMeasure_Key)
        tax = adapter._tax_profile(await adapter._record('Catalog_VATRates', line.tax.tax_id))
        if (preview.execution_review is not None and not any(
                ref.role == 'header:ExplicitVATLines' for ref in preview.execution_review.references)
                and tax.treatment == 'export' and line.tax.treatment == 'zero_rated'):
            # Older confirmed catalogue plans represented Export as zero_rated.
            tax = tax.model_copy(update={'treatment': 'zero_rated'})
        if tax != line.tax or (not historical and (uom.Description != line.uom
                or line.source_id is not None or line.source_line_number is not None)):
            raise UserProblem('Настройки услуги изменились. Подготовьте новый preview.')
        evidence.extend((item.model_dump_json(), account.model_dump_json(), uom.model_dump_json(), tax.model_dump_json()))
        result.append({
            **{key.replace('_Key', '_GL_Key'): getattr(account, key) for key in
               ('GLAccount_Key', 'SalesRevenueGLAccount_Key', 'OutputVATGLAccount_Key', 'TradeDiscountsGLAccount_Key')},
            'BusinessActivity_Key': item.BusinessActivity_Key, 'BaseUnit_Key': primary.BaseUnit_Key,
            'ExpenseItem_Key': analytics['Catalog_ExpenseItems'], 'IncomeItem_Key': analytics['Catalog_IncomeItems'],
            'UnitOfMeasure': item.UnitOfMeasure_Key, 'UnitOfMeasure_Type': 'StandardODATA.Catalog_UOMClassifier',
            'ConnectionKey': 0})
    return result, evidence
