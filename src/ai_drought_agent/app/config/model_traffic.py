"""Shared sync/async admission control at the OpenAI-compatible HTTP boundary.

Every attempt, including SDK retries, consumes RPM and a conservative TPM
reservation. Budgets are process-local, shared by provider endpoint/credential.
"""
import asyncio
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import logging
import math
import random
from threading import Lock
import time
from types import SimpleNamespace


logger = logging.getLogger(__name__)


class ModelQueueTimeout(RuntimeError):
    status_code = 429

    def __init__(self, delay):
        self.response = SimpleNamespace(headers={'retry-after': str(max(1, math.ceil(delay)))})
        super().__init__('Local model RPM/TPM queue wait exceeded; retry later.')


class ModelTraffic:
    def __init__(self, provider, rpm, tpm, *, max_queue_seconds=180,
                 initial_backoff=2, max_backoff=60, clock=time.monotonic):
        self.provider, self.rpm, self.tpm = provider, rpm, tpm
        self.max_queue_seconds = max_queue_seconds
        self.initial_backoff, self.max_backoff = initial_backoff, max_backoff
        self.clock = clock
        self.lock = Lock()
        self.events = deque()
        self.next_request = self.cooldown_until = 0.0
        self.failures = 0

    @staticmethod
    def estimate_tokens(request):
        payload = json.loads(request.content)
        output = payload.get('max_completion_tokens') or payload.get('max_tokens')
        if output is None:
            raise ValueError('A model output-token limit is required for TPM accounting.')
        # UTF-8 byte count is a conservative proxy without a provider tokenizer.
        # Includes messages, tool schemas, structured output, and other JSON fields.
        return len(request.content) + int(output)

    def delay(self, tokens):
        """Atomically reserve an attempt, or return how long to wait and retry."""
        if self.tpm and tokens > self.tpm:
            raise ValueError(f'Model request reservation ({tokens} tokens) exceeds configured '
                             f'{self.provider} TPM ({self.tpm}); shorten context/output or raise TPM.')
        with self.lock:
            now = self.clock()
            while self.events and self.events[0][0] <= now - 60:
                self.events.popleft()
            delay = max(0.0, self.cooldown_until - now, self.next_request - now)
            if self.tpm:
                used = sum(count for _, count in self.events)
                for timestamp, count in self.events:
                    if used + tokens <= self.tpm:
                        break
                    delay = max(delay, timestamp + 60 - now)
                    used -= count
            if delay > 0:
                return delay
            self.events.append((now, tokens))
            if self.rpm:
                self.next_request = now + 60 / self.rpm
            return 0.0

    def before_request(self, request):
        tokens = self.estimate_tokens(request)
        deadline = self.clock() + self.max_queue_seconds
        while (delay := self.delay(tokens)) > 0:
            if self.clock() + delay > deadline:
                raise ModelQueueTimeout(delay)
            logger.debug('Model admission delay provider=%s seconds=%.2f', self.provider, delay)
            time.sleep(delay)

    async def abefore_request(self, request):
        tokens = self.estimate_tokens(request)
        deadline = self.clock() + self.max_queue_seconds
        while (delay := self.delay(tokens)) > 0:
            if self.clock() + delay > deadline:
                raise ModelQueueTimeout(delay)
            await asyncio.sleep(delay)

    @staticmethod
    def retry_after(response):
        raw = response.headers.get('retry-after')
        try:
            delay = float(raw)
        except (TypeError, ValueError):
            try:
                point = parsedate_to_datetime(raw)
                if point.tzinfo is None:
                    point = point.replace(tzinfo=timezone.utc)
                delay = (point - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                return 0.0
        return max(0.0, delay) if math.isfinite(delay) else 0.0

    def record_response(self, response):
        """Catch precisely HTTP 429; leave SDK exception type/body intact on exhaustion."""
        try:
            response.raise_for_status()
        except Exception:
            if response.status_code != 429:
                return
            with self.lock:
                self.failures += 1
                backoff = min(self.max_backoff, self.initial_backoff * 2 ** min(self.failures - 1, 10))
                delay = max(self.retry_after(response), backoff + random.uniform(0, backoff * 0.25))
                self.cooldown_until = max(self.cooldown_until, self.clock() + delay)
            # Log precise provider diagnostics, not message text, prompts, keys, or raw bodies.
            try:
                error = response.json().get('error', {})
                if not isinstance(error, dict):
                    error = {}
            except (ValueError, AttributeError):
                error = {}
            logger.warning('Model HTTP 429 provider=%s code=%r type=%r request_id=%r '
                           'retry_after=%r cooldown_seconds=%.2f',
                           self.provider, error.get('code'), error.get('type'),
                           response.headers.get('x-request-id'), response.headers.get('retry-after'), delay)
        else:
            with self.lock:
                self.failures = 0

    def after_response(self, response):
        if response.status_code == 429:
            response.read()
        self.record_response(response)

    async def aafter_response(self, response):
        if response.status_code == 429:
            await response.aread()
        self.record_response(response)

    def hooks(self, *, asynchronous=False):
        return {'request': [self.abefore_request if asynchronous else self.before_request],
                'response': [self.aafter_response if asynchronous else self.after_response]}
