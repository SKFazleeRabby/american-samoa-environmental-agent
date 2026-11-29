import test from 'node:test';
import assert from 'node:assert/strict';
import { sendChatMessage, deleteChatConversation } from '../src/chatApi.js';
import { CHAT_KEY, loadConversations } from '../src/chatStorage.js';

const id = '3952d0fa-76c0-4cd8-91b5-e8d66755969d';
const answer = () => ({ conversation_id: id, answer: { content: 'Observed rainfall [source](https://example.org)',
  visualizations: [{ title: 'Rainfall', figure: { data: [{ x: [1], y: [0] }], layout: {} } }] }, route: 'research' });

test('chat starts a server session and reuses its ID on follow-ups, retaining citations and plots', async () => {
  const calls = [];
  const options = { fetchImpl: async (url, options) => { calls.push([url, JSON.parse(options.body)]); return Response.json(answer()); } };
  const result = await sendChatMessage('Rainfall?', null, options);
  await sendChatMessage('Same station?', result.conversation_id, options);
  assert.equal(calls[0][0], '/api/v1/chat');
  assert.deepEqual(calls[0][1], { message: 'Rainfall?', conversation_id: null });
  assert.equal(calls[1][1].conversation_id, id);
  assert.match(result.answer.content, /\[source\]/);
  assert.equal(result.answer.visualizations[0].figure.data[0].y[0], 0);
});

test('expired, busy and unavailable sessions retain their error status without fake answers', async () => {
  for (const status of [404, 409, 429, 503]) {
    await assert.rejects(sendChatMessage('Question', id, { fetchImpl: async () => Response.json({ detail: 'Agent unavailable' }, { status }) }),
      error => error.status === status && /unavailable/.test(error.message));
  }
  await assert.rejects(sendChatMessage('Question', id, { fetchImpl: async () => Response.json({}) }), /unexpected reply/);
});

test('model rate-limit guidance reaches AI Analyst without becoming an assistant reply', async () => {
  const detail = 'The AI model service is busy (rate limited). Please try again in 7 seconds.';
  await assert.rejects(sendChatMessage('Question', id, { fetchImpl: async () => Response.json({ detail },
    { status: 429, headers: { 'Retry-After': '7' } }) }), error => error.status === 429 && error.message === detail);
});

test('delete handles empty 204 responses and already-expired sessions; busy deletion remains an error', async () => {
  await deleteChatConversation(id, { fetchImpl: async (url, options) => {
    assert.equal(url, '/api/v1/chat/' + id); assert.equal(options.method, 'DELETE'); return new Response(null, { status: 204 });
  } });
  await deleteChatConversation(id, { fetchImpl: async () => Response.json({ detail: 'Expired' }, { status: 404 }) });
  await assert.rejects(deleteChatConversation(id, { fetchImpl: async () => Response.json({ detail: 'Busy' }, { status: 409 }) }), /Busy/);
});

test('saved assistant replies, figures and server IDs survive reload; interrupted sends become retryable', () => {
  const stored = [{ id: 'local-id', serverId: id, title: 'Rainfall', draft: 'Next question', messages: [
    { id: 'user', role: 'user', content: 'Question', status: 'pending' },
    { id: 'reply', role: 'assistant', ...answer().answer },
    { id: 'old-preview', role: 'notice', content: 'Live AI Analyst replies are not connected yet' },
  ] }];
  const loaded = loadConversations({ getItem: key => { assert.equal(key, CHAT_KEY); return JSON.stringify(stored); } });
  assert.equal(loaded[0].serverId, id);
  assert.equal(loaded[0].messages.length, 2);
  assert.equal(loaded[0].messages[0].status, 'failed');
  assert.match(loaded[0].messages[0].error, /server may still be processing/);
  assert.deepEqual(loaded[0].messages[1].visualizations, answer().answer.visualizations);
  assert.equal(loaded[0].draft, 'Next question');
});

test('chat cancellation and timeouts propagate rather than being saved as agent answers', async () => {
  const fetchImpl = (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('Cancelled', 'AbortError')), { once: true });
  });
  const controller = new AbortController();
  const promise = sendChatMessage('Hello', null, { fetchImpl, signal: controller.signal });
  controller.abort();
  await assert.rejects(promise, { name: 'AbortError' });
  await assert.rejects(sendChatMessage('Hello', null, { fetchImpl, timeoutMs: 5 }), /agent request timed out/);
});
