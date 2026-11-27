import { request } from './api.js';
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
