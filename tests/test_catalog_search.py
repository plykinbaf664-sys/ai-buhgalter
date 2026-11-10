import pytest

from app.domain import ResolvedService
from app.invoice_builder import InvoiceCatalog, search_services
from scripts.firstbit_fixture import FirstBitFixture, ref
from test_firstbit import run


@pytest.fixture
def catalog():
    return InvoiceCatalog(currency='AED', services=tuple(
        ResolvedService(service_id=str(i), display_name=name, code=f'SVC-{i:03}') for i, name in enumerate((
            'Certificate Fee', 'Certificate Renewal', 'AML consulting', 'Accounting and bookkeeping',
            'Payroll services', 'Visa application', 'Tax registration', 'Licence renewal', 'Audit services'))))


@pytest.mark.parametrize('query,expected', [
    ('CERT', (0, 1)), ('сертификат', (0, 1)), ('сертификаты', (0, 1)),
    ('certficate', (0, 1)), ('Certificate Fee', (0,)), ('бухгалтерия', (3,)),
    ('зарплата', (4,)), ('амл', (2,)), ('лицензия', (7,)), ('аудит', (8,)),
    ('certificate renewal', (1,)), ('SVC-004', (4,)), ('zzzzzz', ()), ('!!!', ())])
def test_local_search(catalog, query, expected):
    assert search_services(catalog, query) == expected


def test_catalog_frequency_counts_documents_not_quantity_and_excludes_unavailable():
    fixture = FirstBitFixture()
    source = fixture.records['Document_InventoryExpense'][0]
    item = fixture.records['Catalog_Items'][0]
    fixture.records['Catalog_Items'].append({**item, 'Ref_Key': ref(15), 'Description': 'Payroll services'})
    other = {**source, 'Ref_Key': ref(81), 'Inventory': [{**source['Inventory'][0], 'Item_Key': ref(15)}]}
    fixture.records['Document_InventoryExpense'] = [other, source, {**other, 'Ref_Key': ref(82)}]
    result = run(fixture, lambda provider: provider.invoice_catalog(ref(1)))
    assert result.frequent_ids == (ref(15), ref(5))
    fixture.records['Catalog_Items'][-1]['Inactive'] = True
    assert run(fixture, lambda provider: provider.invoice_catalog(ref(1))).frequent_ids == (ref(5),)


@pytest.mark.parametrize('failure', ['empty', 'unavailable', 'wrong_customer'])
def test_optional_history_does_not_block_catalogue(failure):
    fixture = FirstBitFixture()
    if failure == 'empty':
        fixture.records['Document_InventoryExpense'] = []
    elif failure == 'wrong_customer':
        fixture.records['Document_InventoryExpense'][0]['Company_Key'] = ref(999)
    else:
        import httpx
        original = fixture.respond
        def respond(request):
            if request.url.path.endswith('/Document_InventoryExpense'):
                return httpx.Response(503)
            return original(request)
        fixture.respond = respond
    result = run(fixture, lambda provider: provider.invoice_catalog(ref(1)))
    assert len(result.services) == 1 and result.frequent_ids == ()
