"""Dedicated project-local native FirstBit UI; OData remains accounting authority."""
import asyncio
import logging
import re
import uuid
import time
from pathlib import Path
from typing import Literal
from urllib.parse import SplitResult, urlsplit, parse_qs, unquote
from uuid import UUID

from app.domain import BackendFailure
from app.firstbit import FirstBitSessionCleanupUnavailable


EDITING_LOCK = 'firstbit_ui_editing_lock'
PREFLIGHT_UNAVAILABLE = 'firstbit_ui_preflight_unavailable'
_TRANSIENT_FORM_ERRORS = frozenset({'firstbit_ui_session_unavailable', 'firstbit_ui_command_not_ready',
                                    'firstbit_ui_login_timeout'})
_EDITING_LOCK_FIELDS = {
    'Title': 'Cannot start editing',
    'ErrorMessage': 'You are editing this data in another session. Would you like to start editing anyway? '
                    '(you will not be able to finish editing in another session)',
}


def native_editing_lock(raw: str, url: str, base_url: str) -> bool:
    """Identify the blocked lock notice, never an acknowledgement or controller action."""
    import json

    if len(raw) > 8192:
        return False

    def unique_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('Duplicate object member')
        return result

    def reject_constant(value):
        raise ValueError('Invalid JSON constant')

    def objects(node):
        if isinstance(node, dict):
            yield node
            node = node.values()
        elif not isinstance(node, list):
            return
        for child in node:
            yield from objects(child)

    try:
        request_url = urlsplit(url)
        expected_url = urlsplit(base_url)
        if ((request_url.scheme, request_url.netloc) != (expected_url.scheme, expected_url.netloc)
                or not request_url.path.endswith('/e1cib/logForm')):
            return False
        envelope = json.loads(raw.lstrip(chr(65279)), object_pairs_hook=unique_object, parse_constant=reject_constant)
        if not isinstance(envelope, dict) or set(envelope) != {'root'}:
            return False
        root = envelope['root']
        if not isinstance(root, dict):
            return False
        fields = {}
        for obj in objects(root):
            if any(key.casefold() in {'writemode', 'generic', 'action'} for key in obj):
                return False
            if 'name' not in obj:
                continue
            name = obj['name']
            if name not in (*_EDITING_LOCK_FIELDS, 'FormPresentation', 'FormURL') or name in fields:
                return False
            values = [obj[key] for key in ('Value', 'value', 'val') if key in obj]
            if name in _EDITING_LOCK_FIELDS and (len(values) != 1 or not isinstance(values[0], str)):
                return False
            fields[name] = ' '.join(values[0].split()) if name in _EDITING_LOCK_FIELDS else None
        return (set(fields) == {*_EDITING_LOCK_FIELDS, 'FormPresentation', 'FormURL'}
                and all(fields[name] == value for name, value in _EDITING_LOCK_FIELDS.items()))
    except (ValueError, TypeError, RecursionError):
        return False


def native_reference_id(reference: UUID) -> str:
    text=UUID(str(reference)).hex
    return text[16:]+text[12:16]+text[8:12]+text[:8]


def reference_from_native_id(value: str) -> UUID:
    if not re.fullmatch(r'[0-9a-fA-F]{32}',value):
        raise BackendFailure('firstbit_ui_reference_mismatch')
    return UUID(value[24:32]+value[20:24]+value[16:20]+value[:16])


def document_link(kind: Literal['InventoryExpense','TaxInvoice'],reference: UUID) -> str:
    if kind not in ('InventoryExpense','TaxInvoice'):
        raise BackendFailure('firstbit_ui_document_type')
    return 'e1cib/data/Document.'+kind+'?ref='+native_reference_id(reference)


def native_method_name(raw: str) -> str | None:
    # 1C's wire format can contain bare undefined in params. Inspect only the
    # fixed method-name prefix; never eval or rewrite arbitrary response data.
    match=re.match(r'\s*\{\s*"root"\s*:\s*\{\s*"name"\s*:\s*"([A-Za-z_][A-Za-z0-9_]*)"',raw.lstrip(chr(65279)))
    if match:
        return match.group(1)
    # Newer forms serialize posting as a controller operation on /logForm.
    # Decode complete root members only: later 1C members may contain undefined.
    # Never search nested objects for a name or rewrite/eval the wire payload.
    import json
    text=raw.lstrip(chr(65279))
    prefix=re.match(r'\s*\{\s*"root"\s*:\s*\{',text)
    if prefix is None or len(text)>2_000_000:
        return None
    decoder=json.JSONDecoder();position=prefix.end()
    try:
        while True:
            position=re.match(r'\s*',text[position:]).end()+position
            key,position=decoder.raw_decode(text,position)
            if not isinstance(key,str):return None
            position=re.match(r'\s*:\s*',text[position:]).end()+position
            value,position=decoder.raw_decode(text,position)
            if key=='generic':
                name=value.get('name') if isinstance(value,dict) else None
                return name if isinstance(name,str) else None
            if key=='prm':
                if not isinstance(value,dict):return None
                if value.get('name')!='controller::write':return None
                params=value.get('param')
                properties=params[0].get('Property') if isinstance(params,list) and params and isinstance(params[0],dict) else None
                modes=[p.get('Value') for p in properties if isinstance(p,dict) and p.get('name')=='WriteMode'] if isinstance(properties,list) else []
                return 'FormPost' if modes==['Posting'] else 'controller::write'
            separator=re.match(r'\s*,\s*',text[position:])
            if separator is None:return None
            position+=separator.end()
    except (ValueError,TypeError,AttributeError):
        return None


def _retention_settings_envelope(raw: str) -> tuple | None:
    import json
    if len(raw) > 1024:
        return None
    try:
        # Keep all object members so duplicate keys cannot hide another action.
        envelope = json.loads(raw.lstrip(chr(65279)), object_pairs_hook=tuple)
    except (ValueError, RecursionError):
        return None
    return envelope if isinstance(envelope, tuple) else None


def _is_retention_settings_read(envelope: tuple | None) -> bool:
    return envelope == (('root', (('name', 'UseRetentionOnSales'), ('#param', []), ('param', []))),)


def _is_retention_settings_route(request: SplitResult, base_url: str) -> bool:
    publication = urlsplit(base_url.removesuffix('odata/standard.odata/'))
    if ((request.scheme, request.netloc) != (publication.scheme, publication.netloc)
            or request.fragment or not request.path.startswith(publication.path)):
        return False
    route = request.path.removeprefix(publication.path)
    if not request.query:
        return route == 'e1cib/modules/call'
    # The browser uses a locale such as en_US and an opaque module ID.
    if not re.fullmatch(r'(?:[a-z]{2}_[A-Z]{2}/)?e1cib/modules/call', route):
        return False
    if re.search(r'%(?![0-9A-Fa-f]{2})', request.query):
        return False
    try:
        parameters = parse_qs(request.query, keep_blank_values=True, strict_parsing=True,
                              encoding='utf-8', errors='strict', max_num_fields=1)
    except ValueError:
        return False
    module_id = parameters.get('id', [''])[0]
    return module_id.isprintable() and bool(module_id.strip())


def _retention_settings_shape(envelope: tuple | None) -> dict:
    if envelope is None:
        return {'parsed': False}
    root = next((value for key, value in envelope if key == 'root'), None)
    outer = [key for key, _ in envelope if key == 'root']
    shape = {'parsed': True, 'outer_members': outer, 'other_outer_count': len(envelope) - len(outer)}
    if isinstance(root, tuple):
        members = [key for key, _ in root if key in ('name', 'param', '#param', 'prm', 'generic')]
        parameters = []
        for key, value in root:
            if key not in ('param', '#param'):
                continue
            field = {'member': key}
            if isinstance(value, (list, tuple)):
                field.update(kind='array' if isinstance(value, list) else 'object', count=len(value))
            else:
                field['kind'] = type(value).__name__
            parameters.append(field)
        shape.update(root_members=members, other_root_count=len(root) - len(members), parameters=parameters)
    return shape


def native_session_rejected(payload: bytes) -> bool:
    """Recognize only the platform's pre-application session rejection."""
    import json
    try:
        node = json.loads(payload).get('exception')
        if (isinstance(node, dict) and node.get('reason') == -5
                and node.get('descr') == 'Unrecoverable error\nError executing the query POST to resource /e1cib/logForm:'
                and node.get('#inner') == '{http://v8.1c.ru/8.1/data/core}Exception'
                and isinstance(node.get('inner'), dict)
                and node['inner'].get('descr') == 'Custom object is lost on server.'
                and 'inner' not in node['inner'] and '#inner' not in node['inner']):
            # The platform cannot dispatch a form command when its server object
            # does not exist. This exact envelope is a pre-application rejection,
            # not an inferred failure from an arbitrary server message.
            return True
        if not isinstance(node, dict) or not node.get('descr', '').startswith('Session error'):
            return False
        for _ in range(6):
            kind = node.get('#inner')
            inner = node.get('inner')
            if not isinstance(inner, dict):
                return False
            if (kind == '{http://v8.1c.ru/8.2/managed-application/seancecontextexception}SeanceContextException'
                    and inner.get('reason') == 1
                    and inner.get('descr', '').startswith('Session is not available or has been dropped')):
                return True
            node = inner
    except (ValueError, TypeError, AttributeError):
        pass
    return False


class FirstBitUI:
    _cleanup_step_timeout = 5

    def __init__(self,settings,*,private_root:Path):
        self.settings=settings
        candidate=Path(private_root)
        if not candidate.is_absolute() or candidate.is_symlink():raise ValueError('Absolute private root required')
        self.root=candidate.resolve()
        project=Path(__file__).resolve().parents[1]
        private_base=(project/'.local/firstbit').resolve()
        if not self.root.is_relative_to(private_base):raise ValueError('Browser state must stay in project private storage')
        self.root.mkdir(parents=True,mode=0o700,exist_ok=True)
        self._lock=asyncio.Lock()
        self._pw=self._context=self._page=None
        self._profile=None
        self._profile_tmp=None
        self._cleanup_task=None
        self._cleanup_failed=False
        self._native_session=None
        self._trace=[]
        self._capture_native_print=False
        self._login_submitted=False
        self._verified_document=None
        self._busy_commands=set()
        self._last_command=0.0
        self._session_failed=False
        self._generate_ack=None
        self._generate_dispatched=False
        self._generate_preflight_failed=False
        self._generate_response_rejected=False
        self._generate_dispatch_error=None
        self._generate_event=asyncio.Event()
        self._login_rejected=asyncio.Event()

    async def _launch(self,link):
        self._busy_commands.clear()
        self._session_failed=False
        self._login_submitted=False
        self._login_rejected.clear()
        from playwright.async_api import Error as BrowserError, async_playwright
        self._pw=await async_playwright().start()
        import tempfile
        self._profile_tmp=tempfile.TemporaryDirectory(prefix='session-',dir=self.root)
        self._profile=Path(self._profile_tmp.name)
        self._context=await self._pw.chromium.launch_persistent_context(str(self._profile),
            headless=True,channel='chromium',chromium_sandbox=True,accept_downloads=True,service_workers="block")
        self._page=self._context.pages[0]
        page=self._page
        self._page.set_default_timeout(25000)
        def native_command(request):
            path=urlsplit(request.url).path
            return any(part in path for part in ('/forms/','/modules/','/cmi/')) or path.endswith('/logForm')
        def command_started(request):
            if native_command(request):
                self._busy_commands.add(id(request))
                self._last_command=time.monotonic()
        def command_finished(request):
            self._busy_commands.discard(id(request))
            if native_command(request):self._last_command=time.monotonic()
        self._page.on('request',command_started)
        self._page.on('requestfinished',command_finished)
        self._page.on('requestfailed',command_finished)
        async def native_response(response):
            from urllib.parse import urlsplit
            path=urlsplit(response.url).path
            try:
                self._observe_native_session(page, response)
            except BrowserError:
                # Playwright may report a response without an available frame.
                pass
            method_name=native_method_name(response.request.post_data or '') if response.request.method=='POST' else None
            if method_name=='GenerateTaxInvoice' and self._capture_native_print:
                self._generate_ack=response.status
                if response.status >= 400 and native_session_rejected(await response.body()):
                    self._generate_response_rejected=True
                receipt=self.root/('native-generate-receipt-'+uuid.uuid4().hex+'.json')
                receipt.write_text(__import__('json').dumps({'method':method_name,'http_status':response.status,'at':time.time()}))
                receipt.chmod(0o600)
                self._generate_event.set()
            if (method_name == 'CheckBasisBeforeFilling' and self._capture_native_print
                    and response.status >= 400 and not self._generate_dispatched):
                if native_session_rejected(await response.body()):
                    self._generate_preflight_failed = True
                    self._generate_event.set()
            if path.endswith('/login'):
                self._trace.append({'at':round(time.monotonic(),3),'status':response.status,'resource':'login','submitted':self._login_submitted})
                if self._login_submitted and response.status>=400:
                    self._login_rejected.set()
            if self._capture_native_print and response.request.method=='POST' and any(part in path for part in ('/forms/','/modules/')):
                try:
                    payload=await response.body()
                    if len(payload)<=2000000:
                        artifact=self.root/('print-call-'+uuid.uuid4().hex+'.private')
                        artifact.write_bytes(payload);artifact.chmod(0o600)
                        request_artifact=artifact.with_suffix('.request-private')
                        request_artifact.write_text(response.request.post_data or '');request_artifact.chmod(0o600)
                except Exception:pass
            if any(part in path for part in ('/forms/','/modules/','/cmi/')) or path.endswith('/logForm'):
                self._trace.append({'at':round(time.monotonic(),3),'status':response.status,'method':response.request.method,'resource':path.rsplit('/',1)[-1],'native_method':method_name})
                if len(self._trace)>300:self._trace.pop(0)
            if response.status>=500 and '/e1cib/' in path:
                self._session_failed=True
            if response.status>=400:
                try:
                    payload=await response.body()
                    if len(payload)<=1000000:
                        path=self.root/('native-error-'+uuid.uuid4().hex+'.private')
                        path.write_bytes(payload);path.chmod(0o600)
                except Exception:pass
        self._page.on('response',native_response)

        publication=self.settings.base_url.removesuffix('odata/standard.odata/')
        # The platform flag suppresses startup/home-page forms. In this
        # publication the saved Accounts Receivable home form can crash its
        # native session before the requested document opens.
        await self._page.goto(publication+'?DisableHomePageForms#'+link,
                              wait_until='domcontentloaded',timeout=45000)
        login=self._page.locator('#authWindow_basic_login:visible')
        ready=self._page.locator('[id$="_Number_i0"]:visible')
        await login.or_(ready).first.wait_for(state='visible',timeout=60000)
        if await login.count():
            if urlsplit(self._page.url).netloc!=urlsplit(self.settings.base_url).netloc:
                raise BackendFailure('firstbit_ui_untrusted_origin')
            await login.fill(self.settings.username.get_secret_value())
            password=self._page.locator('#authWindow_basic_password')
            await password.fill(self.settings.password.get_secret_value())
            if (await login.input_value()!=self.settings.username.get_secret_value()
                    or await password.input_value()!=self.settings.password.get_secret_value()):
                raise BackendFailure('firstbit_ui_login_input_mismatch')
            self._login_submitted=True
            await self._page.get_by_role('button',name='Log in',exact=True).click()
        # Startup/home-page forms are disabled in the launch URL below. Wait
        # for the exact document form rather than acting on the shell early.
        for _ in range(180):
            # Session loss can arrive as a failed login response after a valid
            # login. Reopen navigation rather than waiting for the outer timeout.
            if self._session_failed:
                raise BackendFailure('firstbit_ui_session_unavailable')
            if self._login_rejected.is_set():
                raise BackendFailure('firstbit_ui_login_rejected')
            if await ready.count():
                return
            await self._page.wait_for_timeout(500)
        raise BackendFailure('firstbit_ui_login_timeout')

    def _observe_native_session(self, page, response):
        if page is not self._page or self.session_cleanup_blocked or not self._login_submitted:
            return
        if not 200 <= response.status < 300:
            return
        actual = urlsplit(response.url)
        publication = urlsplit(self.settings.base_url.removesuffix('odata/standard.odata/'))
        directory, separator, resource = actual.path.partition('/e1cib/')
        if (not separator or not resource or not actual.path.startswith(publication.path)
                or (actual.scheme, actual.netloc) != (publication.scheme, publication.netloc)
                or any(part in ('.', '..') for part in unquote(directory).split('/'))
                or response.request.frame is not page.main_frame):
            return
        session = response.request.headers.get('vrs-session')
        if session:
            self._native_session = (f'{actual.scheme}://{actual.netloc}{directory}/e1cib/logout', session)

    async def _open_document(self,kind,reference,number):
        try:
            return await self._open_document_with_retry(kind,reference,number)
        except BaseException:
            # Opening occurs before the financial action's try/finally. Final
            # navigation failures AND service timeout cancellation must release
            # Chromium instead of retaining a reconnecting, invalid session.
            await self.aclose()
            raise

    async def _open_document_with_retry(self,kind,reference,number):
        # Only navigation/read preparation can reconnect. Actual financial
        # clicks below are one-shot and never covered by this retry.
        from playwright.async_api import TimeoutError as BrowserTimeout
        for attempt in range(2):
            if self._session_failed and self._context is not None:
                await self.aclose()
            try:
                if (self._context is not None and not self._page.is_closed() and
                        self._verified_document==(kind,UUID(str(reference)))):
                    current=urlsplit(self._page.url);expected=urlsplit(self.settings.base_url)
                    if (current.scheme,current.netloc)!=(expected.scheme,expected.netloc):
                        raise BackendFailure('firstbit_ui_untrusted_origin')
                    fields=self._page.locator('[id$="_Number_i0"]:visible')
                    if await fields.count()==1 and await fields.input_value()==number:
                        await self._wait_commands()
                        return self._page
                if self._context is not None:
                    await self.aclose()
                return await self._open_once(kind,reference,number)
            except (BrowserTimeout,BackendFailure) as error:
                if attempt or (isinstance(error,BackendFailure) and str(error) not in _TRANSIENT_FORM_ERRORS):
                    raise
                await self.aclose()

    async def _open_once(self,kind,reference,number):
        link=document_link(kind,reference)
        if self._context is not None:
            raise BackendFailure('firstbit_ui_session_unavailable')
        await self._launch(link)
        fields=self._page.locator('[id$="_Number_i0"]:visible')
        await fields.wait_for(state='visible',timeout=45000)
        current=urlsplit(self._page.url);expected=urlsplit(self.settings.base_url)
        if (current.scheme,current.netloc)!=(expected.scheme,expected.netloc):
            raise BackendFailure('firstbit_ui_untrusted_origin')
        if not number or await fields.count()!=1 or await fields.input_value()!=number:
            raise BackendFailure('firstbit_ui_reference_mismatch')
        await self._wait_commands()
        return self._page

    async def warm_document(self,kind,reference,number):
        async with self._lock:
            await self._open_document(kind,reference,number)
            await self._assert_reference(kind,reference)

    async def _assert_reference(self,kind,reference):
        self._verified_document=None
        await self._wait_commands()
        await self._page.locator('[id$="headerTopLine_cmd_GetURLButton"]:visible').click()
        show=self._page.locator('[id$="_btnGetURL"]:visible')
        await show.wait_for(state='visible')
        await show.click()
        field=self._page.locator('[id$="_CurrentNavPointContent_i0"]:visible')
        await field.wait_for(state='visible')
        actual=unquote(await field.input_value()).split('#',1)[-1]
        parsed=urlsplit(actual);values=parse_qs(parsed.query)
        if (parsed.path!='e1cib/data/Document.'+kind or set(values)!={'ref'}
            or len(values['ref'])!=1 or reference_from_native_id(values['ref'][0])!=UUID(str(reference))):
            raise BackendFailure('firstbit_ui_reference_mismatch')
        await self._page.keyboard.press('Escape')
        await field.wait_for(state='hidden')
        self._verified_document=(kind,UUID(str(reference)))

    async def _financial_form(self,kind,reference,number):
        try:
            page=await self._open_document(kind,reference,number)
            await self._assert_reference(kind,reference)
            await self._wait_commands()
        except BackendFailure as error:
            if str(error) in _TRANSIENT_FORM_ERRORS:
                raise BackendFailure(PREFLIGHT_UNAVAILABLE) from None
            raise
        return page

    async def post_document(self,kind,reference,number,before_action,*,before_send,on_rejected=None):
        if not callable(before_action) or not callable(before_send):
            raise BackendFailure('firstbit_ui_missing_write_guard')
        async with self._lock:
            # OData checks may invalidate a native web session. Finish them
            # before opening a fresh one, then claim only at transport dispatch.
            await self.aclose()
            await before_action()
            try:
                page=await self._financial_form(kind,reference,number)
                control=page.locator('[id$="_FormPost"]:visible')
                await control.wait_for(state='visible')
                dispatched=False
                dispatch_error=None
                dispatch_event=asyncio.Event()
                response_event=asyncio.Event()
                response_status=None
                response_rejected=False

                async def response_seen(response):
                    nonlocal response_status,response_rejected
                    request=response.request
                    if (request.method=='POST' and
                            native_method_name(request.post_data or '') in ('FormPost','FormPostAndClose')):
                        response_status=response.status
                        # Native validation refusals can return HTTP 200. Keep
                        # bounded private evidence so they are distinguishable
                        # from transport/session failures without business logs.
                        try:
                            payload=await response.body()
                            if len(payload)<=2_000_000:
                                artifact=self.root/('native-post-result-'+uuid.uuid4().hex+'.private')
                                artifact.write_bytes(payload);artifact.chmod(0o600)
                                import hashlib, json, os
                                receipt=artifact.with_suffix('.receipt-private')
                                receipt.write_text(json.dumps({'kind':kind,'reference':str(reference),
                                    'http_status':response.status,
                                    'sha256':hashlib.sha256(payload).hexdigest()}))
                                receipt.chmod(0o600)
                                with receipt.open('rb') as stream:os.fsync(stream.fileno())
                        except Exception:
                            pass
                        if response.status>=400:
                            response_rejected=native_session_rejected(await response.body())
                        response_event.set()

                page.on('response',response_seen)

                async def dispatch(route):
                    nonlocal dispatched,dispatch_error
                    request=route.request
                    raw=(request.post_data or '') if request.method=='POST' else ''
                    if dispatch_error is not None or self.session_cleanup_blocked:
                        await route.abort()
                        return
                    if raw and native_editing_lock(raw, request.url, self.settings.base_url):
                        if not dispatched:
                            dispatch_error=BackendFailure(EDITING_LOCK)
                            dispatch_event.set()
                        await route.abort()
                        return
                    method=native_method_name(raw) if raw else None
                    request_url=urlsplit(request.url)
                    native=request_url.path
                    if (request.method=='POST' and (method == 'UseRetentionOnSales'
                            or any(part in native for part in ('/forms/','/modules/','/cmi/')) or native.endswith('/logForm'))
                            and method not in ('FormPost','FormPostAndClose','ActiveNotifications',
                                               'SessionLockParameters','CanUseSeparatedData',
                                               'EnablePerformanceMeasurements',
                                               'GetCustomerOrdersStatuses','form::forceLockProperties')):
                        if dispatched:
                            await route.abort()
                            return
                        record = {'kind': kind, 'method': method}
                        if kind == 'InventoryExpense' and method == 'UseRetentionOnSales':
                            envelope = _retention_settings_envelope(raw)
                            shape_allowed = _is_retention_settings_read(envelope)
                            route_allowed = _is_retention_settings_route(request_url, self.settings.base_url)
                            if shape_allowed and route_allowed:
                                await route.continue_()
                                return
                            record.update(shape=_retention_settings_shape(envelope),
                                          shape_allowed=shape_allowed, route_allowed=route_allowed)
                        artifact=self.root/('native-post-unrecognized-'+uuid.uuid4().hex+'.json')
                        artifact.write_text(__import__('json').dumps(record))
                        artifact.chmod(0o600)
                        dispatch_error=BackendFailure('firstbit_ui_post_unrecognized_command')
                        dispatch_event.set()
                        await route.abort()
                        return
                    if method not in ('FormPost','FormPostAndClose'):
                        await route.continue_()
                        return
                    if dispatched:
                        await route.abort()
                        return
                    try:
                        await before_send()
                        dispatched=True
                    except Exception as error:
                        dispatch_error=error
                        dispatch_event.set()
                        await route.abort()
                        return
                    await route.continue_()
                    dispatch_event.set()

                await page.route('**/*',dispatch)
                await control.click()
                try:
                    await asyncio.wait_for(dispatch_event.wait(),timeout=25)
                except asyncio.TimeoutError:
                    raise BackendFailure('firstbit_ui_post_not_submitted') from None
                if dispatch_error is not None:
                    raise dispatch_error
                if not dispatched:
                    raise BackendFailure('firstbit_ui_post_not_submitted')
                try:
                    await asyncio.wait_for(response_event.wait(),timeout=45)
                except asyncio.TimeoutError:
                    raise BackendFailure('firstbit_ui_post_not_acknowledged') from None
                if response_rejected:
                    if on_rejected is not None:
                        await on_rejected()
                    raise BackendFailure('firstbit_ui_session_unavailable')
                if response_status != 200:
                    raise BackendFailure('firstbit_ui_post_not_acknowledged')
            finally:
                await self.aclose()

    async def generate_tax_invoice(self,reference,number,before_action,*,before_send,on_rejected=None):
        if not callable(before_action) or not callable(before_send) or (on_rejected is not None and not callable(on_rejected)):
            raise BackendFailure('firstbit_ui_missing_write_guard')
        async with self._lock:
            for attempt in range(2):
                # OData verification must finish before opening a fresh native
                # session. A previous session can be invalidated by read-back.
                await self.aclose()
                await before_action()
                try:
                    page=await self._financial_form('InventoryExpense',reference,number)
                    control=page.locator('[id$="_GenerateTaxInvoice"]:visible > a')
                    await control.wait_for(state='visible')
                    self._verified_document=None
                    self._generate_event.clear()
                    self._generate_ack=None
                    self._generate_dispatched=False
                    self._generate_preflight_failed=False
                    self._generate_response_rejected=False
                    self._generate_dispatch_error=None

                    async def dispatch(route):
                        request=route.request
                        if self._generate_dispatch_error is not None or self.session_cleanup_blocked:
                            await route.abort()
                            return
                        raw=(request.post_data or '') if request.method=='POST' else ''
                        if raw and native_editing_lock(raw, request.url, self.settings.base_url):
                            if not self._generate_dispatched:
                                self._generate_dispatch_error=BackendFailure(EDITING_LOCK)
                                self._generate_event.set()
                            await route.abort()
                            return
                        method=native_method_name(raw) if raw else None
                        if raw and urlsplit(request.url).path.endswith('/logForm') and method in (
                                None, 'controller::write', 'FormPost', 'FormPostAndClose'):
                            if not self._generate_dispatched:
                                self._generate_dispatch_error=BackendFailure('firstbit_ui_generate_unrecognized_command')
                                self._generate_event.set()
                            await route.abort()
                            return
                        if method != 'GenerateTaxInvoice':
                            await route.continue_()
                            return
                        if self._generate_dispatched or self._generate_preflight_failed:
                            await route.abort()
                            return
                        try:
                            # The last durable claim gates the actual financial
                            # RPC, not its read-only CheckBasisBeforeFilling.
                            await before_send()
                            self._generate_dispatched=True
                        except Exception as error:
                            self._generate_dispatch_error=error
                            self._generate_event.set()
                            await route.abort()
                            return
                        await route.continue_()

                    await page.route('**/*',dispatch)
                    self._capture_native_print=True
                    await control.click()
                    try:
                        await asyncio.wait_for(self._generate_event.wait(),timeout=35)
                    except asyncio.TimeoutError:
                        code=('firstbit_ui_generate_not_acknowledged' if self._generate_dispatched
                              else 'firstbit_ui_generate_not_submitted')
                        raise BackendFailure(code) from None
                    if self._generate_dispatch_error is not None:
                        raise self._generate_dispatch_error
                    if self._generate_preflight_failed and not self._generate_dispatched:
                        if not attempt:
                            continue
                        raise BackendFailure('firstbit_ui_session_unavailable')
                    if self._generate_response_rejected and self._generate_dispatched:
                        if on_rejected is not None:
                            await on_rejected()
                        if not attempt:
                            continue
                        raise BackendFailure('firstbit_ui_session_unavailable')
                    if self._generate_ack != 200 or not self._generate_dispatched:
                        raise BackendFailure('firstbit_ui_generate_not_acknowledged')
                    return
                finally:
                    self._capture_native_print=False
                    # Keep the dispatch gate until every pending browser task is
                    # cancelled, including delayed preflight callbacks.
                    await self.aclose()

    async def print_tax_invoice(self,reference,number,before_action):
        return await self._print_with_retry(reference,number,before_action)

    async def print_invoice(self,reference,number,before_action):
        return await self._print_with_retry(reference,number,before_action,kind='InventoryExpense')

    async def _print_with_retry(self,reference,number,before_action,**kwargs):
        from playwright.async_api import TimeoutError as BrowserTimeout
        async with self._lock:
            for attempt in range(2):
                try:
                    return await self._print_once(reference,number,before_action,**kwargs)
                except (BrowserTimeout,BackendFailure) as error:
                    if attempt or (isinstance(error,BackendFailure) and
                            str(error) not in ('firstbit_ui_session_unavailable','firstbit_ui_command_not_ready')):
                        raise
                finally:
                    await self.aclose()

    async def _print_once(self,reference,number,before_action,*,kind='TaxInvoice'):
        if not callable(before_action):raise BackendFailure('firstbit_ui_missing_write_guard')
        await self.aclose()
        await before_action()
        page=await self._open_document(kind,reference,number)
        await self._assert_reference(kind,reference)
        await self._wait_commands()
        await page.locator('[id$="_PrintSubmenu"]:visible').click()
        if kind == 'InventoryExpense':
            await page.locator('[id$="_PrintSubmenuOrdinary_InvoiceEN"]:visible').click()
        else:
            await page.get_by_text('Tax Invoice (EN, landscape)',exact=True).filter(visible=True).click()
        # These controls belong to 1C CommonForm.PrintDocuments, not the
        # browser's page-print dialog. Only its native PDF download is accepted.
        print_form=page.locator('[id^="form"][id$="_CurrentPrintForm"]:visible')
        await print_form.wait_for(state='visible',timeout=45000)
        await self._wait_commands()
        save=page.locator('[id^="form"][id$="_SaveButton"]:visible')
        await save.wait_for(state='visible',timeout=45000)
        formats=page.locator('[id^="form"][id$="_SelectedSaveFormats"]:visible')
        # Showing the native save dialog is read-only and safe to repeat if
        # 1C ignored an early click while initializing the Moxel control.
        for attempt in range(2):
            await save.click()
            try:
                await formats.wait_for(state='visible',timeout=8000)
                break
            except Exception:
                if attempt or self._session_failed:raise
                await self._wait_commands()
        await formats.wait_for(state='visible')
        prefix=(await formats.get_attribute('id')).removesuffix('SelectedSaveFormats')
        local=page.locator('[id="'+prefix+'SavingOption"]:visible')
        if not await local.count():raise BackendFailure('firstbit_ui_print_schema')
        if 'select' not in (await local.get_attribute('class') or '').split():
            await local.click()
        rows=formats.locator('.gridLine')
        if await rows.count()<1:raise BackendFailure('firstbit_ui_print_schema')
        selected_pdf=0
        for row in await rows.all():
            label=' '.join((await row.inner_text()).split())
            checkbox=row.locator('.checkbox')
            if await checkbox.count()!=1:raise BackendFailure('firstbit_ui_print_schema')
            is_pdf=label=='Adobe PDF document (.pdf)'
            selected_pdf+=int(is_pdf)
            checked='select' in (await checkbox.get_attribute('class') or '').split()
            if checked!=is_pdf:await checkbox.click()
        if selected_pdf!=1:raise BackendFailure('firstbit_ui_print_schema')
        archive=page.locator('[id="'+prefix+'PackToArchive"]:visible')
        if await archive.count()!=1:raise BackendFailure('firstbit_ui_print_schema')
        if 'select' in (await archive.get_attribute('class') or '').split():
            await archive.click()
        async with page.expect_download(timeout=90000) as pending:
            await page.locator('[id="'+prefix+'SaveButton"]:visible').click()
        download=await pending.value
        prefix='invoice-native-' if kind=='InventoryExpense' else 'tax-native-'
        artifact=self.root/(prefix+uuid.uuid4().hex+'.pdf')
        await download.save_as(artifact)
        artifact.chmod(0o600)
        if not 100<=artifact.stat().st_size<=20_000_000:
            raise BackendFailure('firstbit_native_pdf_size')
        content=artifact.read_bytes()
        if not content.startswith(b'%PDF-'):
            raise BackendFailure('firstbit_native_pdf_signature')
        return content

    async def _wait_commands(self):
        for attempt in range(150):
            if self._session_failed:raise BackendFailure('firstbit_ui_session_unavailable')
            if not self._busy_commands and time.monotonic()-self._last_command>=.8:
                return
            await asyncio.sleep(.2)
        raise BackendFailure('firstbit_ui_command_not_ready')

    @property
    def session_cleanup_blocked(self):
        return getattr(self, '_cleanup_failed', False) or getattr(self, '_cleanup_task', None) is not None

    async def aclose(self):
        if getattr(self, '_cleanup_failed', False):
            raise FirstBitSessionCleanupUnavailable()
        cleanup = getattr(self, '_cleanup_task', None)
        if cleanup is None:
            if self._context is None and self._pw is None and getattr(self, '_profile_tmp', None) is None:
                return
            # Reject new routed requests before yielding to the close task.
            self._cleanup_task = cleanup = asyncio.create_task(self._close_owned_session())
        if not await asyncio.shield(cleanup):
            raise FirstBitSessionCleanupUnavailable()

    @staticmethod
    def _cleanup_step_succeeded(task):
        return not task.cancelled() and task.exception() is None

    async def _cleanup_step(self, close):
        task = asyncio.create_task(close())
        done, _ = await asyncio.wait((task,), timeout=self._cleanup_step_timeout)
        if not done:
            task.cancel()
            task.add_done_callback(self._cleanup_step_succeeded)
            return False
        return self._cleanup_step_succeeded(task)

    async def _logout_owned_session(self):
        # The verified browser logout uses the current page's vrs-session as
        # seanceId. Send only that RPC while page routes still reject late work.
        url, session = self._native_session
        response = await self._context.request.post(
            url, params={'seanceId': session, 'beaconAPI': 'true'},
            data=b'{"root":{}}', headers={'content-type': 'application/json'},
            max_redirects=0, timeout=self._cleanup_step_timeout * 1000,
        )
        if response.status != 200 or response.headers.get('location') or await response.body():
            raise FirstBitSessionCleanupUnavailable()

    async def _close_owned_session(self):
        try:
            if (getattr(self, '_native_session', None) is not None
                    and not await self._cleanup_step(self._logout_owned_session)):
                logging.getLogger(__name__).warning('firstbit_ui_logout_unacknowledged')
            context_closed = self._context is None and self._pw is None
            if self._context is not None:
                context_closed = await self._cleanup_step(self._context.close)
            driver_stopped = self._pw is not None and await self._cleanup_step(self._pw.stop)
            if not (context_closed or driver_stopped):
                self._cleanup_failed = True
                return False
            self._context = self._page = self._verified_document = self._pw = None
            temporary = getattr(self, '_profile_tmp', None)
            if temporary is not None:
                temporary.cleanup()
                self._profile_tmp = self._profile = None
            return True
        except asyncio.CancelledError:
            self._cleanup_failed = True
            raise
        except Exception:
            self._cleanup_failed = True
            return False
        finally:
            self._native_session = None
            self._cleanup_task = None
