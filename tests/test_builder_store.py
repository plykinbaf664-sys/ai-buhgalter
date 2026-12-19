import os
import json
import time
from pathlib import Path
from types import SimpleNamespace

from app.bot import Bot
from app.builder_store import BuilderStore
from app.domain import InvoiceCommand,ResolvedService,PreviewLineOverride
from decimal import Decimal
from app.invoice_builder import InvoiceBuilder,InvoiceCatalog


def builder():
    return InvoiceBuilder(token='a'*32,client_id='synthetic-client',command=InvoiceCommand(client='Synthetic company'),
        catalog=InvoiceCatalog(currency='AED',services=(ResolvedService(service_id='item1',display_name='Service'),)),
        expires_at=time.monotonic()+3600,preview_failed=True,selected=0)


def test_builder_checkpoint_restart_restores_input_without_confirmation(tmp_path):
    store=BuilderStore(tmp_path/'invoice-builders')
    saved=builder();store.save(123,saved)
    journal=SimpleNamespace(path=tmp_path/'operations.sqlite',pending_recoveries=lambda:{})
    service=SimpleNamespace(journal=journal,onec=SimpleNamespace(is_fake=False,write_capable=True))
    bot=Bot(service,object(),object())
    restored=bot.builders[123]
    assert restored.command==saved.command and restored.catalog==saved.catalog
    assert restored.selected==0 and restored.preview_failed and restored.token!=saved.token
    assert bot.contexts[123].selected_client_id=='synthetic-client'
    assert bot.pending=={} and bot.confirmed_tokens=={}
    if os.name!='nt':assert (tmp_path/'invoice-builders/123.json').stat().st_mode & 0o077==0
    store.delete(123)
    assert store.load()=={}


def test_checkpoint_owner_expiry_and_corrupt_input_fail_closed(tmp_path,monkeypatch):
    store=BuilderStore(tmp_path/'private')
    store.save(123,builder());store.save(124,builder())
    (store.root/'125.json').write_bytes((store.root/'123.json').read_bytes())
    (store.root/'126.json').write_text('{broken')
    assert set(store.load())=={123,124}
    now=time.time();monkeypatch.setattr('app.builder_store.time.time',lambda:now+3601)
    assert store.load()=={}


def test_legacy_checkpoint_without_quantity_is_valid(tmp_path):
    store = BuilderStore(tmp_path/'private')
    saved = builder()
    saved.price = PreviewLineOverride(line_number=1, price=Decimal(150), currency='AED')
    store.save(123, saved)
    path = store.root/'123.json'
    content = json.loads(path.read_bytes())
    content['builder'].pop('quantity')
    path.write_text(json.dumps(content))
    restored = store.load()[123]
    assert restored.quantity is None and restored.price == saved.price and restored.selected == 0


def test_pending_quantity_without_price_is_rejected_on_restore(tmp_path):
    store = BuilderStore(tmp_path/'private')
    store.save(123, builder())
    path = store.root/'123.json'
    content = json.loads(path.read_bytes())
    content['builder']['quantity'] = '2'
    path.write_text(json.dumps(content))
    assert store.load() == {}
