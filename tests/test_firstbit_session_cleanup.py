import asyncio
import sys
from types import ModuleType, SimpleNamespace
from uuid import UUID

import pytest

from app.domain import BackendFailure
from app.firstbit import FirstBitSessionCleanupUnavailable
from app.firstbit_ui import FirstBitUI


@pytest.mark.parametrize('outcome', ['success', 'failure', 'cancelled'])
def test_native_print_preserves_its_outcome_after_unacknowledged_logout(outcome, monkeypatch):
    async_api = ModuleType('playwright.async_api')
    async_api.TimeoutError = type('BrowserTimeout', (Exception,), {})
    monkeypatch.setitem(sys.modules, 'playwright.async_api', async_api)

    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        ui._lock = asyncio.Lock()
        ui._native_session = ('https://synthetic.invalid/application/e1cib/logout', 'synthetic-owned-session')
        ui._pw = None
        entered = asyncio.Event()
        cleanup_done = asyncio.Event()

        async def print_once(*args):
            entered.set()
            if outcome == 'failure':
                raise BackendFailure('synthetic_print_failure')
            if outcome == 'cancelled':
                await asyncio.Event().wait()
            return b'PDF'

        async def logout():
            raise FirstBitSessionCleanupUnavailable()

        class Context:
            async def close(self):
                cleanup_done.set()

        ui._print_once = print_once
        ui._logout_owned_session = logout
        ui._context = Context()
        task = asyncio.create_task(ui.print_tax_invoice(None, 'synthetic', None))
        await asyncio.wait_for(entered.wait(), timeout=3)
        if outcome == 'failure':
            with pytest.raises(BackendFailure, match='synthetic_print_failure'):
                await task
        elif outcome == 'cancelled':
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert await task == b'PDF'
        assert cleanup_done.is_set()

    asyncio.run(scenario())


def test_cancellation_during_context_close_keeps_session_blocked_until_cleanup_finishes():
    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        closing = asyncio.Event()
        finish_close = asyncio.Event()
        steps = []

        class Context:
            async def close(self):
                closing.set()
                await finish_close.wait()
                steps.append('context')

        class Playwright:
            async def stop(self):
                steps.append('driver')

        class Profile:
            def cleanup(self):
                steps.append('profile')

        ui._context = Context()
        ui._pw = Playwright()
        ui._profile_tmp = Profile()
        ui._page = ui._verified_document = ui._profile = object()
        task = asyncio.create_task(ui.aclose())
        await asyncio.wait_for(closing.wait(), timeout=3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)
        assert ui.session_cleanup_blocked and steps == []
        finish_close.set()
        await ui.aclose()
        assert not ui.session_cleanup_blocked
        assert steps == ['context', 'driver', 'profile']
        assert ui._context is ui._page is ui._pw is ui._profile_tmp is ui._profile is None
        assert ui._verified_document is None
        await ui.aclose()
        assert steps == ['context', 'driver', 'profile']

    asyncio.run(scenario())


@pytest.mark.parametrize('logout_outcome', ['acknowledged', 'failed', 'timed_out'])
def test_owned_session_logout_precedes_physical_cleanup(logout_outcome, caplog):
    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        ui._cleanup_step_timeout = .01
        ui._native_session = ('https://synthetic.invalid/application/en/e1cib/logout', 'synthetic-owned-session')
        steps = []

        async def logout():
            assert ui.session_cleanup_blocked
            steps.append('logout')
            if logout_outcome == 'failed':
                raise RuntimeError('synthetic unacknowledged logout')
            if logout_outcome == 'timed_out':
                await asyncio.Event().wait()

        class Context:
            async def close(self):
                assert ui.session_cleanup_blocked
                steps.append('context')

        class Playwright:
            async def stop(self):
                steps.append('driver')

        class Profile:
            def cleanup(self):
                steps.append('profile')

        ui._logout_owned_session = logout
        ui._context, ui._pw, ui._profile_tmp = Context(), Playwright(), Profile()
        await ui.aclose()
        expected_warnings = [] if logout_outcome == 'acknowledged' else ['firstbit_ui_logout_unacknowledged']
        assert [record.message for record in caplog.records] == expected_warnings
        assert not ui.session_cleanup_blocked
        assert ui._native_session is None
        await ui.aclose()
        assert steps == ['logout', 'context', 'driver', 'profile']

    asyncio.run(scenario())


def test_native_session_is_captured_only_from_owned_frame_inside_publication():
    ui = FirstBitUI.__new__(FirstBitUI)
    ui._page = page = SimpleNamespace(main_frame=object())
    ui._login_submitted = True
    ui._native_session = None
    ui.settings = SimpleNamespace(base_url='https://synthetic.invalid/application/odata/standard.odata/')

    def observe(url, *, frame=page.main_frame, status=200):
        request = SimpleNamespace(frame=frame, headers={'vrs-session': 'synthetic-owned-session'})
        ui._observe_native_session(page, SimpleNamespace(url=url, status=status, request=request))

    observe('https://external.invalid/application/en/e1cib/ping')
    observe('https://synthetic.invalid/other/e1cib/ping')
    observe('https://synthetic.invalid/application-other/en/e1cib/ping')
    observe('https://synthetic.invalid/application/%2E%2E/other/e1cib/ping')
    observe('https://synthetic.invalid/application/en/e1cib/ping', frame=object())
    observe('https://synthetic.invalid/application/en/e1cib/ping', status=500)
    assert ui._native_session is None
    observe('https://synthetic.invalid/application/en/e1cib/ping')
    assert ui._native_session == ('https://synthetic.invalid/application/en/e1cib/logout', 'synthetic-owned-session')


@pytest.mark.parametrize('status,headers,body', [
    (200, {}, b''), (200, {}, b'unexpected'), (200, {'location': '/elsewhere'}, b''), (302, {}, b''),
])
def test_native_logout_checks_exact_acknowledgment_without_following_redirects(status, headers, body):
    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        url = 'https://synthetic.invalid/application/en/e1cib/logout'
        session = 'synthetic-owned-session+test='
        ui._native_session = (url, session)
        requests = []

        async def read_body():
            return body

        async def post(url, **kwargs):
            requests.append((url, kwargs))
            return SimpleNamespace(status=status, headers=headers, body=read_body)

        ui._context = SimpleNamespace(request=SimpleNamespace(post=post))
        if status == 200 and not headers and not body:
            await ui._logout_owned_session()
        else:
            with pytest.raises(FirstBitSessionCleanupUnavailable):
                await ui._logout_owned_session()

        assert requests == [(url, {
            'params': {'seanceId': session, 'beaconAPI': 'true'},
            'data': b'{"root":{}}', 'headers': {'content-type': 'application/json'},
            'max_redirects': 0, 'timeout': 5000,
        })]

    asyncio.run(scenario())


@pytest.mark.parametrize('context_outcome,driver_outcome', [
    ('stall', 'stall'), ('fail', 'fail'), ('stall', 'ok'), ('ok', 'stall'),
])
def test_owned_cleanup_is_bounded_and_only_verified_shutdown_clears_quarantine(context_outcome, driver_outcome):
    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        ui._cleanup_step_timeout = .01
        release = asyncio.Event()
        attempted = []
        cleaned = []

        async def close(name, outcome):
            attempted.append(name)
            if outcome == 'fail':
                raise RuntimeError('synthetic private Playwright message')
            if outcome == 'stall':
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    # A stalled transport may fail to honor cancellation.
                    await release.wait()

        class Context:
            async def close(self):
                await close('context', context_outcome)

        class Playwright:
            async def stop(self):
                await close('driver', driver_outcome)

        class Profile:
            def cleanup(self):
                cleaned.append('profile')

        ui._context, ui._pw, ui._profile_tmp = Context(), Playwright(), Profile()
        try:
            if 'ok' in (context_outcome, driver_outcome):
                await asyncio.wait_for(ui.aclose(), timeout=1)
                assert not ui.session_cleanup_blocked
                assert cleaned == ['profile']
            else:
                for _ in range(2):
                    with pytest.raises(FirstBitSessionCleanupUnavailable, match='^firstbit_ui_cleanup_unavailable$'):
                        await asyncio.wait_for(ui.aclose(), timeout=1)
                assert ui.session_cleanup_blocked
                assert ui._context is not None and ui._pw is not None and ui._profile_tmp is not None
                assert cleaned == []
            assert attempted == ['context', 'driver']
        finally:
            release.set()
            await asyncio.sleep(0)

    asyncio.run(scenario())


@pytest.mark.parametrize('action', ['FormPost', 'GenerateTaxInvoice'])
def test_financial_dispatch_aborts_a_late_request_during_cleanup(action):
    async def scenario():
        ui = FirstBitUI.__new__(FirstBitUI)
        ui._lock = asyncio.Lock()
        ui._generate_event = asyncio.Event()
        ui._context = ui._pw = None
        observed = []

        class Request:
            url = 'https://synthetic.invalid/e1cib/modules/call'
            method = 'POST'
            post_data = '{"root":{"name":"' + action + '"}}'

        class Route:
            request = Request()

            async def abort(self):
                observed.append('aborted')

        class Page:
            def on(self, event, handler):
                pass

            async def route(self, pattern, handler):
                self.handler = handler

            def locator(self, selector):
                return self

            async def wait_for(self, **kwargs):
                pass

            async def click(self):
                raise BackendFailure('synthetic_interruption')

        class Context:
            async def close(self):
                await page.handler(Route())

        page = Page()

        async def open_form(*args):
            ui._context = Context()
            return page

        async def verify():
            pass

        async def claim():
            observed.append('claimed')

        ui._financial_form = open_form
        with pytest.raises(BackendFailure, match='synthetic_interruption'):
            if action == 'FormPost':
                await ui.post_document('InventoryExpense', UUID(int=1), 'synthetic', verify, before_send=claim)
            else:
                await ui.generate_tax_invoice(UUID(int=1), 'synthetic', verify, before_send=claim)
        assert observed == ['aborted']

    asyncio.run(scenario())
