export const CHAT_KEY = 'drought-analyst-conversations-v1';

export function newConversation() {
  return { id: crypto.randomUUID(), title: 'New conversation', messages: [], draft: '', updatedAt: new Date().toISOString() };
}

export function loadConversations(storage) {
  try {
    const value = JSON.parse((storage || globalThis.localStorage).getItem(CHAT_KEY));
    if (!Array.isArray(value)) return [];
    return value.filter(c => c && typeof c.id === 'string' && typeof c.title === 'string' && Array.isArray(c.messages))
      .map(c => ({ ...c, draft: typeof c.draft === 'string' ? c.draft : '', messages: c.messages
        .filter(m => m && typeof m.id === 'string' && typeof m.content === 'string' && ['user', 'notice'].includes(m.role))
        .map(m => ({ ...m, attachments: Array.isArray(m.attachments) ? m.attachments.filter(f => f && typeof f.id === 'string' && typeof f.name === 'string' && Number.isFinite(f.size)) : [] })) }));
  } catch { return []; }
}

export function conversationTitle(text) {
  return text.trim().replace(/\s+/g, ' ').slice(0, 60) || 'Attached files';
}
