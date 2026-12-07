from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json

import pytest
from openai import DefaultAsyncHttpxClient, DefaultHttpxClient, AsyncOpenAI, OpenAI, RateLimitError
# Use the HTTP implementation used by this installed SDK.
from openai._base_client import httpx2 as httpx

from ai_drought_agent.app.config import model_traffic as module
from ai_drought_agent.app.config.model_traffic import ModelQueueTimeout, ModelTraffic


class Clock:
    value = 100.0

    def __call__(self):
        return self.value

    def sleep(self, delay):
        self.value += delay


def request():
    return httpx.Request('POST', 'https://model.test/v1/chat/completions',
                         json={'model': 'fixture', 'messages': [{'role': 'user', 'content': 'Hi'}],
                               'max_tokens': 16})


def response(status=429, headers=None):
    return httpx.Response(status, request=request(), headers=headers,
                          json={'error': {'code': 'busy', 'type': 'rate_limit_error',
                                          'message': 'private provider text'}})


def test_rpm_spreads_requests_and_tpm_waits_for_window():
    clock = Clock()
    limiter = ModelTraffic('test', 30, 100, clock=clock)
    assert limiter.delay(60) == 0
    assert limiter.delay(30) == 2
    clock.sleep(2)
    assert limiter.delay(30) == 0
    clock.sleep(2)
    assert limiter.delay(20) == 56
    clock.sleep(56)
    assert limiter.delay(20) == 0


def test_oversized_request_fails_without_waiting():
    limiter = ModelTraffic('test', 30, 100)
    with pytest.raises(ValueError, match='exceeds configured'):
        limiter.delay(101)


def test_reservation_includes_tools_schemas_and_output():
    req = request()
    assert ModelTraffic.estimate_tokens(req) == len(req.content) + 16
    data = json.loads(req.content)
    data['tools'] = [{'name': 'lookup', 'description': 'Tool schema'}]
    other = httpx.Request('POST', req.url, json=data)
    assert ModelTraffic.estimate_tokens(other) > ModelTraffic.estimate_tokens(req)


def test_429_logs_metadata_and_sets_shared_cooldown(caplog):
    clock = Clock()
    limiter = ModelTraffic('jetstream', 0, 0, clock=clock)
    limiter.record_response(response(headers={'retry-after': '17', 'x-request-id': 'req-test'}))
    assert limiter.delay(1) == 17
    assert '429' in caplog.text and 'req-test' in caplog.text and 'busy' in caplog.text
    assert 'private provider text' not in caplog.text
    limiter.record_response(response(401))
    assert limiter.failures == 1  # Authentication errors are not treated as 429.


def test_retry_after_supports_http_dates_and_malformed_headers():
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=90))
    assert 88 < ModelTraffic.retry_after(response(headers={'Retry-After': when})) <= 90
    for value in ['bad', 'nan', '-4']:
        assert ModelTraffic.retry_after(response(headers={'Retry-After': value})) == 0


@pytest.mark.asyncio
async def test_async_and_sync_share_budget_without_blocking_loop(monkeypatch):
    clock = Clock()
    limiter = ModelTraffic('test', 6, 0, clock=clock)
    limiter.before_request(request())
    waits = []

    async def sleep(delay):
        waits.append(delay)
        clock.sleep(delay)

    monkeypatch.setattr(module.asyncio, 'sleep', sleep)
    await limiter.abefore_request(request())
    assert waits == [10]
    assert len(limiter.events) == 2


def test_queue_wait_is_bounded():
    limiter = ModelTraffic('test', 1, 0, max_queue_seconds=1)
    limiter.before_request(request())
    with pytest.raises(ModelQueueTimeout):
        limiter.before_request(request())


def test_sdk_retries_pass_through_limiter_and_preserve_exact_error(monkeypatch):
    clock = Clock()
    limiter = ModelTraffic('jetstream', 0, 0, clock=clock)
    monkeypatch.setattr(module.time, 'sleep', clock.sleep)
    attempts = []

    def handle(req):
        attempts.append(clock())
        return httpx.Response(429, request=req, headers={'retry-after': '7'},
                              json={'error': {'message': 'exact provider error',
                                              'type': 'rate_limit_error', 'code': 'model_busy'}})

    with DefaultHttpxClient(transport=httpx.MockTransport(handle), event_hooks=limiter.hooks()) as transport:
        client = OpenAI(api_key='fixture-only', base_url='https://model.test/v1',
                        max_retries=1, http_client=transport)
        with pytest.raises(RateLimitError, match='exact provider error') as captured:
            client.chat.completions.create(model='fixture', messages=[{'role': 'user', 'content': 'Hi'}],
                                           max_tokens=16)
    assert captured.value.status_code == 429
    assert captured.value.code == 'model_busy'
    assert len(attempts) == len(limiter.events) == 2
    assert attempts[1] - attempts[0] >= 7


@pytest.mark.asyncio
async def test_async_sdk_retries_also_share_admission_and_preserve_error(monkeypatch):
    clock = Clock()
    limiter = ModelTraffic('jetstream', 0, 0, clock=clock)
    attempts = []

    async def sleep(delay):
        clock.sleep(delay)

    async def handle(req):
        attempts.append(clock())
        return httpx.Response(429, request=req, headers={'retry-after': '9'},
                              json={'error': {'message': 'exact async error', 'code': 'busy'}})

    monkeypatch.setattr(module.asyncio, 'sleep', sleep)
    async with DefaultAsyncHttpxClient(transport=httpx.MockTransport(handle),
                                       event_hooks=limiter.hooks(asynchronous=True)) as transport:
        client = AsyncOpenAI(api_key='fixture-only', base_url='https://model.test/v1',
                             max_retries=1, http_client=transport)
        with pytest.raises(RateLimitError, match='exact async error'):
            await client.chat.completions.create(model='fixture', messages=[{'role': 'user', 'content': 'Hi'}],
                                                 max_tokens=16)
    assert len(attempts) == len(limiter.events) == 2
    assert attempts[1] - attempts[0] >= 9


def test_cli_catches_only_429_and_keeps_original_diagnostics(capsys):
    from scripts.chat import run_chat_turn

    def limited(*args):
        raise RateLimitError('private provider message', response=response(headers={
            'Retry-After': '9', 'x-request-id': 'req-cli'}), body={'code': 'busy'})

    assert not run_chat_turn(limited, None, 'Question', {})
    out = capsys.readouterr().out
    assert '429' in out and 'req-cli' in out and 'Retry-After=9' in out
    assert 'private provider message' not in out

    def broken(*args):
        raise ValueError('unrelated failure')

    with pytest.raises(ValueError, match='unrelated failure'):
        run_chat_turn(broken, None, 'Question', {})
