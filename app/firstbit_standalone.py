"""Current accounting for explicitly priced standalone service invoices."""
from datetime import datetime
import hashlib
import json
from xml.etree import ElementTree as ET
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import quote, urlencode
from uuid import UUID

from pydantic import field_validator

from app.domain import BackendFailure, ExternalModel, InvoiceConflict, Label, UserProblem
from app.firstbit import Company, Contract, Entity, Page, ZERO
from app.firstbit_write import VersionedReference
from app.http import bounded_request


class CurrentContract(Contract):
    DataVersion: Label
    SalesPaymentTerms_Key: UUID
    PriceKind_Key: UUID


class CurrentEntity(Entity):
    DataVersion: Label
    BankAccountByDefault_Key: UUID
    AccountingCurrency_Key: UUID
    NationalCurrency_Key: UUID


class CompanyAccounts(ExternalModel):
    Company_Key: UUID
    Entity_Key: UUID
    Contract_Key: UUID
    AccountsReceivableGLAccount_Key: UUID
    AdvancesReceivedGLAccount_Key: UUID


class TermsStage(ExternalModel):
    StageType: Label
    Days: int
    Percent: Decimal
    BlockProcessing: bool
    BlockShipping: bool

    @field_validator('Days', mode='before')
    @classmethod
    def int64(cls, value):
        if isinstance(value, str) and value.isascii() and value.isdigit():
            return int(value)
        return value


class VersionStage(TermsStage):
    DueDate: datetime
    AmountCur: Decimal


class CurrentTerms(VersionedReference):
    IsFolder: bool
    Stages: tuple[TermsStage, ...]


class CurrentVersion(VersionedReference):
    Stages: tuple[VersionStage, ...]


class ScheduleState(ExternalModel):
    Ref_Key: UUID
    PaymentTermsStagesChanged: bool


class VersionOwner(ExternalModel):
    Ref_Key: UUID
    PaymentTermsVersion_Key: UUID


async def rows(adapter, entity, model, predicate, top=2):
    params = {'$format': 'json', '$select': ','.join(model.model_fields),
              '$filter': predicate, '$top': str(top)}
    raw = await bounded_request(adapter._client, 'GET', adapter.settings.base_url + entity + '?' +
                                urlencode(params, quote_via=quote), limit=1_000_000, deadline=12)
    page = Page[model].model_validate_json(raw)
    if page.next_link or len(page.value) >= top:
        raise InvoiceConflict()
    return page.value


async def active(adapter, entity, model, key):
    values = await rows(adapter, entity, model, f"Ref_Key eq guid'{key}'")
    if (len(values) != 1 or values[0].Ref_Key != key or values[0].DeletionMark
            or getattr(values[0], 'Inactive', False) or getattr(values[0], 'IsFolder', False)):
        raise UserProblem(f'Current standalone accounting reference unavailable: {entity}.')
    return values[0]


def current_schema(raw):
    root = ET.fromstring(raw)
    local = lambda node: node.tag.rsplit('}', 1)[-1]
    types = {node.attrib['Name']: node for node in root.iter() if local(node) == 'EntityType'}
    sets = {node.attrib['Name']: node.attrib['EntityType'] for node in root.iter() if local(node) == 'EntitySet'}
    guid = 'Edm.Guid'
    fields = {
        'Catalog_Companies': {'ContractByDefault_Key': guid},
        'Catalog_CompanyContracts': {key: guid for key in ('Owner_Key', 'Entity_Key', 'SalesPaymentTerms_Key',
            'PriceKind_Key', 'AccountsCurrency_Key')},
        'Catalog_Entities': {key: guid for key in ('BankAccountByDefault_Key', 'AccountingCurrency_Key', 'NationalCurrency_Key')},
        'InformationRegister_CompaniesGLAccounts': {key: guid for key in CompanyAccounts.model_fields},
        'Document_InventoryExpense': {'PaymentTermsStagesChanged': 'Edm.Boolean'},
    }
    critical = {}
    try:
        for entity, required in fields.items():
            if sets[entity] != 'StandardODATA.' + entity:
                raise ValueError()
            props = {node.attrib['Name']: node.attrib for node in types[entity] if local(node) == 'Property'}
            for key, kind in required.items():
                if props[key]['Type'] != kind:
                    raise ValueError()
                critical[entity + '.' + key] = props[key]
    except (KeyError, ValueError):
        raise BackendFailure('firstbit_catalog_schema_mismatch') from None
    return hashlib.sha256(json.dumps(critical, sort_keys=True).encode()).hexdigest()


async def current_header(adapter, preview, client_id):
    history = preview.historical_proposal
    defaults = next((entry for entry in adapter.settings.standalone_defaults
                     if entry.entity_id == UUID(history.entity_id)), None)
    if defaults is None:
        raise UserProblem('Current standalone integration defaults are required for this issuer.')
    company = await active(adapter, 'Catalog_Companies', Company, UUID(client_id))
    selected = await adapter._contract(company)
    if str(selected.Ref_Key) != history.contract_id or selected.Entity_Key != defaults.entity_id:
        raise InvoiceConflict()
    contract = await active(adapter, 'Catalog_CompanyContracts', CurrentContract, selected.Ref_Key)
    if contract.Owner_Key != company.Ref_Key or contract.Entity_Key != defaults.entity_id:
        raise InvoiceConflict()
    entity = await active(adapter, 'Catalog_Entities', CurrentEntity, contract.Entity_Key)
    currency = await adapter._record('Catalog_Currencies', contract.AccountsCurrency_Key)
    if (preview.currency != 'AED' or currency.Code != '784'
            or not contract.AccountsCurrency_Key == entity.AccountingCurrency_Key == entity.NationalCurrency_Key):
        raise UserProblem('Current standalone currency conversion is unsupported.')
    term_id = contract.SalesPaymentTerms_Key if contract.SalesPaymentTerms_Key != ZERO else defaults.payment_terms_id
    term = await active(adapter, 'Catalog_SalesPaymentTerms', CurrentTerms, term_id)
    if len(term.Stages) != 1 or term.Stages[0] != TermsStage(StageType='PaymentOnDelivery',
            Days=0, Percent=Decimal(100), BlockProcessing=False, BlockShipping=False):
        raise UserProblem('Current standalone payment schedule is unsupported.')
    dimensions = {'Company_Key': company.Ref_Key, 'Entity_Key': entity.Ref_Key, 'Contract_Key': contract.Ref_Key}
    predicate = ' and '.join(f"({key} eq guid'{value}' or {key} eq guid'{ZERO}')" for key, value in dimensions.items())
    candidates = await rows(adapter, 'InformationRegister_CompaniesGLAccounts', CompanyAccounts, predicate, 100)
    scope = lambda row: {key for key in dimensions if getattr(row, key) != ZERO}
    if any(any(getattr(row, key) not in (ZERO, value) for key, value in dimensions.items()) for row in candidates):
        raise InvoiceConflict()
    winners = [row for row in candidates if not any(scope(row) < scope(other) for other in candidates)]
    if len(winners) != 1:
        raise UserProblem('Current standalone company GL accounts are ambiguous or absent.')
    account = winners[0]
    header = SimpleNamespace(Entity_Key=entity.Ref_Key, DocumentCurrency_Key=currency.Ref_Key,
        AccountingCurrency_Key=entity.AccountingCurrency_Key, NationalCurrency_Key=entity.NationalCurrency_Key,
        BankAccount_Key=entity.BankAccountByDefault_Key, PaymentTerms_Key=term.Ref_Key,
        AccountsReceivableGLAccount_GL_Key=account.AccountsReceivableGLAccount_Key,
        AdvancesReceivedGLAccount_GL_Key=account.AdvancesReceivedGLAccount_Key,
        BaseUnit_Key=defaults.base_unit_id, Department_Key=defaults.department_id,
        PriceKind_Key=contract.PriceKind_Key if contract.PriceKind_Key != ZERO else defaults.price_kind_id,
        TaxInvoiceIsRequired=True, BaseUnitPosition='InHeader', CustomerOrderPosition='InHeader',
        IncomingDocumentInfoPosition='InHeader', PositionCell='InHeader', ProjectPosition='InHeader',
        ProjectTaskPosition='InTabularPart', Emirate=defaults.emirate,
        OffsetAdvancesDebtsAutomatically=defaults.offset_prepayments, Repetition=1)
    fingerprint = current_schema(await adapter._get('$metadata', metadata=True))
    return header, [fingerprint, *(value.model_dump_json() for value in (defaults, company, contract, entity, currency, account, term))]


async def verify_version(adapter, document, expected):
    current_schema(await adapter._get('$metadata', metadata=True))
    schedule = await rows(adapter, 'Document_InventoryExpense', ScheduleState, f"Ref_Key eq guid'{document.Ref_Key}'")
    if len(schedule) != 1 or schedule[0].Ref_Key != document.Ref_Key or schedule[0].PaymentTermsStagesChanged:
        raise InvoiceConflict()
    key = document.PaymentTermsVersion_Key
    if key == ZERO:
        raise InvoiceConflict()
    version = await active(adapter, 'Catalog_SalesPaymentTermsVersions', CurrentVersion, key)
    owners = await rows(adapter, 'Document_InventoryExpense', VersionOwner,
                        f"PaymentTermsVersion_Key eq guid'{key}'", 3)
    stage = expected['PaymentTermsStages'][0]
    required = VersionStage(StageType=stage['StageType'], Days=int(stage['Days']), Percent=stage['Percent'],
        BlockProcessing=stage['BlockSupplying'], BlockShipping=stage['BlockShipping'],
        DueDate=stage['PayDate'], AmountCur=stage['Amount'])
    if (len(owners) != 1 or owners[0].Ref_Key != document.Ref_Key or owners[0].PaymentTermsVersion_Key != key
            or version.Stages != (required,)):
        raise InvoiceConflict()
