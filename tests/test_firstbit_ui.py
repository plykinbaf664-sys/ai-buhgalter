"""Native UI boundary tests use synthetic identifiers and never launch a browser."""
import json
from uuid import UUID
import pytest
from app.domain import BackendFailure
from app.firstbit_ui import native_reference_id, reference_from_native_id, document_link, FirstBitUI


def test_standard_1c_navigation_encoding_roundtrips_without_session_data():
    reference=UUID('01234567-89ab-cdef-0123-456789abcdef')
    assert native_reference_id(reference)=='0123456789abcdefcdef89ab01234567'
    assert reference_from_native_id(native_reference_id(reference))==reference
    assert document_link('TaxInvoice',reference)=='e1cib/data/Document.TaxInvoice?ref='+native_reference_id(reference)


@pytest.mark.parametrize('value',['', '../outside', 'x'*32, '0'*31, '0'*33, '0'*32+'?module=anything'])
def test_invalid_native_identifiers_never_become_navigation(value):
    with pytest.raises(BackendFailure):reference_from_native_id(value)


def test_arbitrary_metadata_path_cannot_be_requested():
    with pytest.raises(BackendFailure):document_link('TaxInvoice?module=unsafe',UUID(int=1))


def test_browser_state_cannot_escape_project_private_storage(tmp_path):
    with pytest.raises(ValueError):
        FirstBitUI(None,private_root=tmp_path/'outside-project')
    assert not (tmp_path/'outside-project').exists()


def test_browser_state_accepts_project_private_storage_symlink(tmp_path, monkeypatch):
    import app.firstbit_ui as ui_module
    workspace=tmp_path/'workspace'
    private=workspace/'.local/firstbit/native-ui'
    private.mkdir(parents=True)
    release=tmp_path/'release'
    (release/'app').mkdir(parents=True)
    try:
        (release/'.local').symlink_to(workspace/'.local',target_is_directory=True)
    except OSError as exc:
        pytest.skip(f'directory symlinks are unavailable: {exc}')
    monkeypatch.setattr(ui_module,'__file__',str(release/'app/firstbit_ui.py'))
    ui=FirstBitUI(None,private_root=release/'.local/firstbit/native-ui')
    assert ui.root==private.resolve()

@pytest.mark.parametrize('action',['post_document','generate_tax_invoice'])
def test_wrong_live_document_blocks_financial_action_before_provider_claim(action):
    import asyncio
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui._lock=asyncio.Lock()
        calls=[]
        async def opened(*args):return object()
        async def mismatch(*args):raise BackendFailure('firstbit_ui_reference_mismatch')
        async def claim():calls.append('mutation')
        async def verified():pass
        ui._open_document=opened
        ui._assert_reference=mismatch
        ui.aclose=verified
        with pytest.raises(BackendFailure):
            if action=='post_document':
                await ui.post_document('InventoryExpense',UUID(int=1),'SYNTHETIC',verified,before_send=claim)
            else:
                await ui.generate_tax_invoice(UUID(int=1),'SYNTHETIC',verified,before_send=claim)
        assert calls==[]
    asyncio.run(scenario())

def test_native_method_observer_handles_protocol_undefined_without_eval():
    from app.firstbit_ui import native_method_name
    assert native_method_name('{"root":{"name":"GenerateTaxInvoice","param":[undefined]}}')=='GenerateTaxInvoice'
    assert native_method_name('{"root":{"name":"CheckBasisBeforeFilling","param":[undefined]}}')=='CheckBasisBeforeFilling'
    assert native_method_name('unexpected wire data') is None
    assert native_method_name('{"root":{"name":"arbitrary;code()"}}') is None

@pytest.mark.parametrize('ack,preflight_rejected',[(200,False),(500,False),(200,True)])
def test_generation_claim_gates_real_rpc_and_only_unsent_preflight_can_reconnect(ack,preflight_rejected):
    import asyncio
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui._lock=asyncio.Lock();ui._generate_event=asyncio.Event()
        ui.settings=type('Settings',(),{'base_url':'https://synthetic.invalid/odata/standard.odata/'})()
        selected=[];events=[];clicks=[]
        class Request:
            method='POST'
            url='https://synthetic.invalid/e1cib/modules/call'
            post_data='{"root":{"name":"GenerateTaxInvoice","param":[undefined]}}'
        class Route:
            request=Request()
            async def continue_(self):
                events.append('dispatch')
                ui._generate_ack=ack;ui._generate_event.set()
            async def abort(self):events.append('abort')
        class Control:
            async def wait_for(self,**kwargs):pass
            async def click(self):
                clicks.append('native')
                if preflight_rejected and len(clicks)==1:
                    ui._generate_preflight_failed=True;ui._generate_event.set()
                    return
                await page.handler(Route())
                await page.handler(Route())  # a duplicate UI request must be blocked
        class Page:
            async def route(self,pattern,handler):self.handler=handler
            def locator(self,selector):
                selected.append(selector);return Control()
        page=Page()
        async def opened(*args):events.append('open');return page
        async def verified(*args):pass
        async def closed():events.append('close')
        async def validate(*args):events.append('validate')
        async def claim():events.append('claim')
        ui._open_document=opened;ui._assert_reference=verified;ui._wait_commands=verified;ui.aclose=closed
        if ack==200:
            await ui.generate_tax_invoice(UUID(int=1),'SYNTHETIC',validate,before_send=claim)
        else:
            with pytest.raises(BackendFailure):
                await ui.generate_tax_invoice(UUID(int=1),'SYNTHETIC',validate,before_send=claim)
        assert all(x=='[id$="_GenerateTaxInvoice"]:visible > a' for x in selected)
        assert len(clicks)==(2 if preflight_rejected else 1)
        assert events.count('claim')==events.count('dispatch')==1
        assert events.index('validate')<events.index('open')<events.index('claim')<events.index('dispatch')
        assert events[-1]=='close' and 'abort' in events and not ui._capture_native_print
    asyncio.run(scenario())


def test_native_session_rejection_requires_platform_exception_not_provider_text():
    import json
    from app.firstbit_ui import native_session_rejected
    rejection={'exception':{'descr':'Session error', '#inner':
        '{http://v8.1c.ru/8.2/managed-application/seancecontextexception}SeanceContextException',
        'inner':{'reason':1,'descr':'Session is not available or has been dropped'}}}
    assert native_session_rejected(json.dumps(rejection).encode())
    for value in ({'error':'Session is not available or has been dropped'},
                  {'exception':{'descr':'Business error','inner':rejection['exception']['inner']}},
                  {'exception':{'descr':'Session error','#inner':'BusinessException',
                                'inner':rejection['exception']['inner']}}):
        assert not native_session_rejected(json.dumps(value).encode())
    assert not native_session_rejected(b'not JSON')


@pytest.mark.parametrize('change', [None, 'reason', 'outer', 'inner_type', 'message', 'nested_business_error'])
def test_lost_form_context_requires_exact_platform_rejection(change):
    import json
    from app.firstbit_ui import native_session_rejected
    node={'reason':-5,'descr':'Unrecoverable error\nError executing the query POST to resource /e1cib/logForm:',
        '#inner':'{http://v8.1c.ru/8.1/data/core}Exception',
        'inner':{'descr':'Custom object is lost on server.'}}
    if change=='reason':node['reason']=0
    elif change=='outer':node['descr']='Business posting failed'
    elif change=='inner_type':node['#inner']='BusinessException'
    elif change=='message':node['inner']['descr']='Custom object is lost on server. Business transaction may have executed.'
    elif change=='nested_business_error':node['inner']['inner']={'descr':'Posting result unknown'}
    assert native_session_rejected(json.dumps({'exception':node}).encode()) is (change is None)


@pytest.mark.parametrize('method,status,lost_form,preflight', [
    ('FormPost',200,False,'orders'),
    ('UnexpectedMutation',200,False,None),
    ('FormPost',500,False,'orders'),
    ('ControllerPost',200,False,'retention'),
    ('ControllerPost',200,False,'retention_direct_id'),
    ('ControllerPost',200,False,'retention_localized'),
    ('ControllerPost',200,False,'retention_other_locale'),
    ('ControllerPost',500,False,'orders'),
    ('ControllerPost',500,True,'orders'),
    ('FormPost',200,False,'retention_args'),
    ('FormPost',200,False,'retention_object_args'),
    ('FormPost',200,False,'retention_object_marker'),
    ('FormPost',200,False,'retention_without_marker'),
    ('FormPost',200,False,'retention_extra_action'),
    ('FormPost',200,False,'retention_duplicate_name'),
    ('FormPost',200,False,'retention_wrong_origin'),
    ('FormPost',200,False,'retention_wrong_publication'),
    ('FormPost',200,False,'retention_wrong_route'),
    ('FormPost',200,False,'retention_wrong_document'),
    ('FormPost',200,False,'retention_wrong_locale'),
    ('FormPost',200,False,'retention_nested_locale'),
    ('FormPost',200,False,'retention_encoded_traversal'),
    ('FormPost',200,False,'retention_missing_id'),
    ('FormPost',200,False,'retention_empty_id'),
    ('FormPost',200,False,'retention_duplicate_id'),
    ('FormPost',200,False,'retention_bad_percent_id'),
    ('FormPost',200,False,'retention_bad_utf8_id'),
    ('FormPost',200,False,'retention_nul_id'),
    ('FormPost',200,False,'retention_control_id'),
    ('FormPost',200,False,'retention_unknown_query'),
    ('FormPost',200,False,'retention_extra_query'),
    ('FormPost',200,False,'editing_lock'),
    ('FormPost',200,False,'unknown_lock'),
])
def test_native_post_claims_at_dispatch_and_releases_only_proved_session_rejection(method,status,lost_form,preflight,tmp_path):
    import asyncio
    import json

    direct_retention = preflight in ('retention', 'retention_direct_id')
    retention_allowed = direct_retention or preflight in ('retention_localized', 'retention_other_locale')

    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui._lock=asyncio.Lock()
        ui.settings=type('Settings',(),{'base_url':'https://synthetic.invalid/accounting/odata/standard.odata/'})()
        events=[]
        rejection={'exception':{'descr':'Session error','#inner':
            '{http://v8.1c.ru/8.2/managed-application/seancecontextexception}SeanceContextException',
            'inner':{'reason':1,'descr':'Session is not available or has been dropped'}}}
        if lost_form:
            rejection={'exception':{'reason':-5,
                'descr':'Unrecoverable error\nError executing the query POST to resource /e1cib/logForm:',
                '#inner':'{http://v8.1c.ru/8.1/data/core}Exception',
                'inner':{'descr':'Custom object is lost on server.'}}}
        class Request:
            method='POST'
            url='https://synthetic.invalid/e1cib/forms/call'
        Request.post_data=json.dumps({'root':{'name':method}})
        if method=='ControllerPost':
            Request.url='https://synthetic.invalid/e1cib/logForm'
            Request.post_data='{"root":{"id":"synthetic","prm":{"name":"controller::write","param":[{"Property":[{"name":"WriteMode","Value":"Posting"}]}]},"later":undefined}}'
        from app.firstbit_ui import native_method_name
        assert native_method_name(Request.post_data)==('FormPost' if method=='ControllerPost' else method)
        class Response:
            request=Request()
            def __init__(self):self.status=status
            async def body(self):return json.dumps(rejection).encode()
        class Route:
            request=Request()
            async def continue_(self):
                events.append('dispatch')
                await page.response_handler(Response())
            async def abort(self):events.append('abort')
        class ReadRequest:
            method='POST'
            url='https://synthetic.invalid/accounting/e1cib/modules/call'
            post_data='{"root":{"name":"GetCustomerOrdersStatuses"}}'
        if preflight and preflight.startswith('retention'):
            ReadRequest.post_data='{"root":{"name":"UseRetentionOnSales","#param":[],"param":[]}}'
            if not direct_retention:
                locale = 'ru_RU' if preflight == 'retention_other_locale' else 'en_US'
                ReadRequest.url=ReadRequest.url.replace('/e1cib/',f'/{locale}/e1cib/')
            queries = {
                'retention': '',
                'retention_missing_id': '',
                'retention_empty_id': '?id=',
                'retention_duplicate_id': '?id=synthetic&id=another',
                'retention_bad_percent_id': '?id=%ZZ',
                'retention_bad_utf8_id': '?id=%FF',
                'retention_nul_id': '?id=%00',
                'retention_control_id': '?id=synthetic%0A',
                'retention_unknown_query': '?method=synthetic',
                'retention_extra_query': '?id=synthetic&method=another',
            }
            ReadRequest.url += queries.get(preflight, '?id=synthetic%3Bmodule%3Dref')
        if preflight=='retention_without_marker':
            ReadRequest.post_data=ReadRequest.post_data.replace('"#param":[],','')
        if preflight=='retention_args':
            ReadRequest.post_data=ReadRequest.post_data.replace('"param":[]','"param":[true]')
        if preflight=='retention_object_args':
            ReadRequest.post_data=ReadRequest.post_data.replace('"param":[]','"param":{}')
        if preflight=='retention_object_marker':
            ReadRequest.post_data=ReadRequest.post_data.replace('"#param":[]','"#param":{}')
        if preflight=='retention_extra_action':
            ReadRequest.post_data=ReadRequest.post_data.replace('"param":[]','"param":[],"private_action":{"name":"controller::write"}')
        if preflight=='retention_duplicate_name':
            ReadRequest.post_data=ReadRequest.post_data.replace('"param"','"name":"UnexpectedMutation","param"')
        if preflight=='retention_wrong_origin':
            ReadRequest.url=ReadRequest.url.replace('synthetic.invalid','another.invalid')
        if preflight=='retention_wrong_publication':
            ReadRequest.url=ReadRequest.url.replace('/accounting/','/accounting-other/')
        if preflight=='retention_wrong_route':
            ReadRequest.url=ReadRequest.url.replace('/modules/call','/logout')
        if preflight=='retention_wrong_locale':
            ReadRequest.url=ReadRequest.url.replace('/en_US/','/en/')
        if preflight=='retention_nested_locale':
            ReadRequest.url=ReadRequest.url.replace('/en_US/','/en_US/en_US/')
        if preflight=='retention_encoded_traversal':
            ReadRequest.url=ReadRequest.url.replace('/en_US/','/en_US/%2e%2e/')
        if preflight in ('editing_lock', 'unknown_lock'):
            lock = editing_lock_notice()
            if preflight == 'unknown_lock':
                lock['root']['prm']['param'][0]['Property'][1]['Value'] += ' Unknown broker.'
            else:
                lock = nested_editing_lock_notice()
            ReadRequest.url='https://synthetic.invalid/browser/publication/e1cib/logForm'
            ReadRequest.post_data=json.dumps(lock)
        blocked_preflight=preflight not in (None,'orders') and not retention_allowed
        class ReadRoute:
            request=ReadRequest()
            async def continue_(self):events.append('read-preflight')
            async def abort(self):events.append('abort-read')
        class Control:
            async def wait_for(self,**kwargs):pass
            async def click(self):
                events.append('click')
                if preflight is not None:
                    await page.handler(ReadRoute())
                    if 'abort-read' in events and preflight not in ('editing_lock', 'unknown_lock'):return
                await page.handler(Route())
                if retention_allowed:
                    await page.handler(Route())
                    await page.handler(ReadRoute())
        class Page:
            def locator(self,selector):return Control()
            def on(self,event,handler):self.response_handler=handler
            async def route(self,pattern,handler):self.handler=handler
        page=Page()
        kind='TaxInvoice' if preflight=='retention_wrong_document' else 'InventoryExpense'
        async def close():events.append('close')
        async def validate(*args):events.append('validate')
        async def open_doc(*args):events.append('open');return page
        async def claim():events.append('claim')
        async def rejected():events.append('rejected')
        ui.aclose=close;ui._open_document=open_doc;ui._assert_reference=validate
        ui._wait_commands=validate
        ui.root=tmp_path
        if preflight in ('editing_lock', 'unknown_lock'):
            failure = 'firstbit_ui_editing_lock' if preflight == 'editing_lock' else 'firstbit_ui_post_unrecognized_command'
            with pytest.raises(BackendFailure,match=failure):
                await ui.post_document('InventoryExpense',UUID(int=1),'SYNTHETIC',validate,
                                       before_send=claim,on_rejected=rejected)
            assert events[-3:]==['abort-read','abort','close']
            assert not ({'claim','dispatch','rejected'} & set(events))
        elif blocked_preflight:
            with pytest.raises(BackendFailure,match='firstbit_ui_post_unrecognized_command'):
                await ui.post_document(kind,UUID(int=1),'SYNTHETIC',validate,
                                       before_send=claim,on_rejected=rejected)
            assert 'abort-read' in events
            assert 'read-preflight' not in events and 'claim' not in events and 'dispatch' not in events
            artifact,=tmp_path.glob('native-post-unrecognized-*.json')
            diagnostic=artifact.read_text()
            record=json.loads(diagnostic)
            if preflight=='retention_wrong_document':
                assert record=={'kind':'TaxInvoice','method':'UseRetentionOnSales'}
                return
            assert record['shape']['outer_members']==['root']
            assert 'private_action' not in diagnostic and 'controller::write' not in diagnostic
            assert ReadRequest.url not in diagnostic and 'module%3Dref' not in diagnostic
            if preflight in ('retention_wrong_publication', 'retention_extra_query'):
                assert record['shape_allowed'] is True and record['route_allowed'] is False
            if preflight=='retention_args':
                assert record['shape_allowed'] is False and record['route_allowed'] is True
                assert record['shape']['parameters']==[
                    {'member':'#param','kind':'array','count':0},
                    {'member':'param','kind':'array','count':1},
                ]
            if preflight=='retention_without_marker':
                assert record['shape']['root_members']==['name','param']
        elif method in ('FormPost','ControllerPost') and status==200:
            await ui.post_document('InventoryExpense',UUID(int=1),'SYNTHETIC',validate,
                                   before_send=claim,on_rejected=rejected)
            assert events.index('validate')<events.index('open')<events.index('claim')<events.index('dispatch')
            assert events.index('read-preflight')<events.index('claim')
            assert events.count('claim')==events.count('dispatch')==1
            if retention_allowed:
                assert events.count('abort')==events.count('abort-read')==1
                assert events.count('read-preflight')==1
            assert 'rejected' not in events
        elif method in ('FormPost','ControllerPost'):
            with pytest.raises(BackendFailure):
                await ui.post_document('InventoryExpense',UUID(int=1),'SYNTHETIC',validate,
                                       before_send=claim,on_rejected=rejected)
            assert events.count('claim')==1 and events.count('rejected')==1
        else:
            with pytest.raises(BackendFailure):
                await ui.post_document('InventoryExpense',UUID(int=1),'SYNTHETIC',validate,
                                       before_send=claim,on_rejected=rejected)
            assert 'claim' not in events and 'dispatch' not in events and 'abort' in events
        assert events[-1]=='close'
    asyncio.run(scenario())


@pytest.mark.parametrize('mode,expected', [('Posting','FormPost'),('Write','controller::write'),('UndoPosting','controller::write')])
def test_controller_posting_mode_is_exact_and_prefix_decoded(mode,expected):
    from app.firstbit_ui import native_method_name
    raw='{"root":{"id":"synthetic","prm":{"name":"controller::write","param":[{"Property":[{"name":"WriteMode","Value":"'+mode+'"}]}]},"later":undefined}}'
    assert native_method_name(raw)==expected
    assert native_method_name('{"root":{"nested":'+raw+'}}') is None
    assert native_method_name(raw.replace('"Value":"'+mode+'"','"Value":"'+mode+'"},{"name":"WriteMode","Value":"Posting"'))=='controller::write'


def test_native_print_opens_fresh_session_only_after_live_validation():
    import asyncio
    class NavigationReached(Exception):pass
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI);events=[]
        async def close():events.append('close')
        async def validate():events.append('validate')
        async def open_document(*args):
            events.append('open')
            raise NavigationReached()
        ui.aclose=close;ui._open_document=open_document
        with pytest.raises(NavigationReached):
            await ui._print_once(UUID(int=1),'SYNTHETIC',validate)
        assert events==['close','validate','open']
    asyncio.run(scenario())


def test_pre_document_login_timeout_reopens_clean_session_without_write():
    import asyncio
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui.settings=type('Settings',(),{'base_url':'https://synthetic.invalid/odata/standard.odata/'})()
        ui._session_failed=False;ui._context=None;ui._verified_document=None
        attempts=[];closed=[]
        async def once(*args):
            attempts.append('open')
            if len(attempts)==1:raise BackendFailure('firstbit_ui_login_timeout')
            return 'verified-form'
        async def close():
            closed.append('close');ui._context=None
        ui._open_once=once;ui.aclose=close
        assert await ui._open_document('TaxInvoice',UUID(int=1),'SYNTHETIC')=='verified-form'
        assert attempts==['open','open'] and closed==['close']
    asyncio.run(scenario())


def test_pre_document_reference_mismatch_never_retries():
    import asyncio
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui._session_failed=False;ui._context=None;ui._verified_document=None
        attempts=[]
        async def once(*args):
            attempts.append('open')
            raise BackendFailure('firstbit_ui_reference_mismatch')
        ui._open_once=once
        closed=[]
        async def close():closed.append(True)
        ui.aclose=close
        with pytest.raises(BackendFailure,match='firstbit_ui_reference_mismatch'):
            await ui._open_document('TaxInvoice',UUID(int=1),'SYNTHETIC')
        assert attempts==['open']
        assert closed==[True]
    asyncio.run(scenario())


@pytest.mark.parametrize('cancelled', [False, True])
def test_failed_or_cancelled_native_open_always_closes_last_context(cancelled):
    import asyncio
    pytest.importorskip('playwright.async_api')
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui._session_failed=False;ui._context=None;ui._verified_document=None
        contexts=[];closed=[];entered=asyncio.Event()
        async def once(*args):
            context=object();contexts.append(context);ui._context=context
            entered.set()
            if cancelled:await asyncio.Event().wait()
            raise BackendFailure('firstbit_ui_session_unavailable')
        async def close():
            if ui._context is not None:closed.append(ui._context)
            ui._context=None
        ui._open_once=once;ui.aclose=close
        task=asyncio.create_task(ui._open_document('InventoryExpense',UUID(int=1),'SYNTHETIC'))
        await asyncio.wait_for(entered.wait(), timeout=2)
        if cancelled:task.cancel()
        with pytest.raises(asyncio.CancelledError if cancelled else BackendFailure):await task
        assert ui._context is None and contexts==closed
        assert len(contexts)==(1 if cancelled else 2)
    asyncio.run(scenario())


def test_each_native_session_has_clean_private_profile_and_cleanup_is_owned(tmp_path, monkeypatch):
    import asyncio
    import playwright.async_api
    class LaunchObserved(Exception):pass
    async def scenario():
        ui=FirstBitUI.__new__(FirstBitUI)
        ui.root=tmp_path/'private';ui.root.mkdir(mode=0o700)
        old=ui.root/'profile';old.mkdir();(old/'unrelated.txt').write_text('synthetic old profile')
        ui._busy_commands=set();ui._context=ui._page=ui._pw=ui._profile_tmp=None
        ui._login_rejected=asyncio.Event()
        paths=[]
        class Chromium:
            async def launch_persistent_context(self,path,**kwargs):
                candidate=type(tmp_path)(path);paths.append(candidate)
                assert candidate.is_dir() and candidate.parent==ui.root
                assert kwargs['chromium_sandbox'] is True and kwargs['service_workers']=='block'
                raise LaunchObserved()
        class Playwright:
            chromium=Chromium()
            async def stop(self):pass
        class Manager:
            async def start(self):return Playwright()
        monkeypatch.setattr(playwright.async_api,'async_playwright',lambda:Manager())
        for _ in range(2):
            with pytest.raises(LaunchObserved):
                await ui._launch('synthetic-link')
            await ui.aclose()
            assert not paths[-1].exists()
        assert paths[0]!=paths[1] and (old/'unrelated.txt').read_text()=='synthetic old profile'
    asyncio.run(scenario())


def editing_lock_notice():
    return {'root': {'id': 'synthetic-form', 'prm': {'param': [{'Property': [
        {'name': 'Title', 'Value': 'Cannot start editing'},
        {'name': 'ErrorMessage', 'Value':
            'You are editing this data in another session. Would you like to start editing anyway? '
            '(you will not be able to finish editing in another session)'},
        {'name': 'FormPresentation', 'Value': 'Synthetic document'},
        {'name': 'FormURL', 'Value': 'synthetic-form-url'},
    ]}]}}}


def nested_editing_lock_notice():
    properties = editing_lock_notice()['root']['prm']['param'][0]['Property']
    fields = [{'name': prop['name'], 'val': prop['Value'], 'metadata': 1} for prop in properties]
    fields[0]['val'] = ' Cannot\tstart editing '
    fields[1]['val'] = fields[1]['val'].replace('session. Would', 'session.\r\nWould')
    root = {f'synthetic-{index}': index for index in range(8)}
    root['event'] = {'context': [{'prm': {'param': [{'Property': fields}]}}]}
    return {'root': root}


@pytest.mark.parametrize('change', ['none', 'nested_path_prefix', 'other_origin', 'other_scheme', 'other_method',
                                   'extra_command', 'generic_envelope', 'action_envelope', 'other_name',
                                   'other_message', 'repeated_field', 'duplicate_json', 'nonfinite'])
def test_native_editing_lock_requires_exact_same_origin_native_notice(change):
    from app.firstbit_ui import native_editing_lock
    publication = 'https://synthetic.invalid/accounting/'
    url = publication + 'e1cib/logForm?form=synthetic'
    notice = editing_lock_notice()
    properties = notice['root']['prm']['param'][0]['Property']
    if change == 'other_origin':
        url = url.replace('synthetic.invalid', 'elsewhere.invalid')
    elif change == 'other_scheme':
        url = url.replace('https:', 'http:')
    elif change == 'nested_path_prefix':
        notice = nested_editing_lock_notice()
        url = url.replace('/accounting/', '/browser/publication/')
    elif change == 'other_method':
        url = url.replace('/e1cib/logForm', '/logForm')
    elif change == 'extra_command':
        properties.append({'name': 'WriteMode', 'Value': 'Posting'})
    elif change == 'generic_envelope':
        notice['root']['generic'] = {'operation': 'controller::write'}
    elif change == 'action_envelope':
        notice['root']['action'] = {'operation': 'controller::write'}
    elif change == 'other_name':
        properties.append({'name': 'Lookup', 'Value': 'extra'})
    elif change == 'other_message':
        properties[1]['Value'] += ' Unknown broker.'
    elif change == 'repeated_field':
        properties.append(properties[0])
    elif change == 'nonfinite':
        notice['root']['extra'] = float('nan')
    raw = json.dumps(notice)
    if change == 'duplicate_json':
        raw = raw.replace('"prm":', '"prm": {}, "prm":')
    assert native_editing_lock(raw, url, publication + 'odata/standard.odata/') is (change in ('none', 'nested_path_prefix'))
