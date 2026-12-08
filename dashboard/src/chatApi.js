import { request, API_BASE } from './api.js';
import { isServerConversationId } from './chatStorage.js';

export async function sendChatMessage(message, conversationId, options) {
  const result = await request('/api/v1/chat', { timeoutMs: 240000, ...options, method: 'POST',
    body: { message, conversation_id: conversationId || null } });
  if (!isServerConversationId(result?.conversation_id)
      || typeof result?.answer?.content !== 'string' || !result.answer.content.trim()
      || !Array.isArray(result.answer.visualizations)
      || !result.answer.visualizations.every(v => typeof v?.title === 'string' && Array.isArray(v?.figure?.data))) {
    throw new Error('The AI agent returned an unexpected reply. Please try again.');
  }
  return result;
}

export async function deleteChatConversation(conversationId, options) {
  if (!conversationId) return;
  try {
    await request(`/api/v1/chat/${encodeURIComponent(conversationId)}`, { ...options, method: 'DELETE' });
  } catch (error) {
    if (error.status !== 404) throw error; // An expired session is already forgotten.
  }
}

export async function streamChatMessage(message, conversationId, {signal, fetchImpl = fetch, timeoutMs = 300000, onEvent = () => {}} = {}) {
  const controller = new AbortController();
  let timedOut = false, reader;
  const cancel = () => {controller.abort(); reader?.cancel().catch(()=>{});};
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', cancel, {once:true});
  const timer = setTimeout(() => {timedOut = true; cancel();}, timeoutMs);
  try {
    const response = await fetchImpl(`${API_BASE}/api/v1/chat/stream`, {
      method:'POST', signal:controller.signal,
      headers:{Accept:'text/event-stream', 'Content-Type':'application/json'},
      body:JSON.stringify({message, conversation_id:conversationId || null}),
    });
    if (!response.ok) {
      const body = await response.json().catch(()=>null);
      if (response.status === 404 && body?.detail === 'Not Found') {
        throw new Error('Streaming chat is unavailable. Restart the updated backend and retry.');
      }
      const error = new Error(typeof body?.detail === 'string' ? body.detail : `The chat API returned HTTP ${response.status}.`);
      error.status = response.status;
      throw error;
    }
    if (!response.headers.get('content-type')?.includes('text/event-stream') || !response.body) {
      throw new Error('Streaming chat is unavailable. Restart the updated backend and retry.');
    }
    reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '', complete = null;
    while (true) {
      const {done, value} = await reader.read();
      if (controller.signal.aborted) throw new DOMException('Cancelled', 'AbortError');
      buffer += done ? decoder.decode() : decoder.decode(value, {stream:true});
      if (buffer.length > 2000000) throw new Error('The agent stream exceeded its message-size limit.');
      let match;
      while ((match = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, match.index); buffer = buffer.slice(match.index + match[0].length);
        const data = frame.split(/\r?\n/).filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n');
        if (!data) continue;
        let event;
        try {event = JSON.parse(data);} catch {throw new Error('The agent returned a malformed stream event.');}
        if (event.type === 'error') {
          const error = new Error(event.detail || 'The agent could not finish this response.');
          error.status = event.status; error.retryAfter = event.retry_after; throw error;
        }
        if (event.type === 'complete') {
          if (!isServerConversationId(event.conversation_id) || typeof event.answer?.content !== 'string'
              || !event.answer.content.trim() || !Array.isArray(event.answer.visualizations)
              || !event.answer.visualizations.every(v=>typeof v?.title === 'string' && Array.isArray(v?.figure?.data))) {
            throw new Error('The agent stream did not return a valid final answer.');
          }
          complete = event;
        }
        if (['started','progress','draft','evidence','charts','complete'].includes(event.type)) onEvent(event);
      }
      if (complete) return complete;
      if (done) throw new Error('The connection ended before the agent finished. The partial draft was not saved as an answer.');
    }
  } catch (error) {
    if (timedOut) throw new Error('The agent request timed out. The server may still be finishing its current call.');
    if (error instanceof TypeError) throw new Error('Cannot reach the AI agent. Check the connection and try again.');
    throw error;
  } finally {
    clearTimeout(timer); signal?.removeEventListener('abort', cancel);
    if (reader) {await reader.cancel().catch(()=>{}); reader.releaseLock();}
  }
}
