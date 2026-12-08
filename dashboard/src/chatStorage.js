export const CHAT_KEY = 'drought-analyst-conversations-v1';
export const isServerConversationId = value => typeof value === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value);

export function newConversation() {
  return { id: crypto.randomUUID(), serverId: null, expired: false, title: 'New conversation', messages: [], draft: '', updatedAt: new Date().toISOString() };
}

export function loadConversations(storage) {
  try {
    const value = JSON.parse((storage || globalThis.localStorage).getItem(CHAT_KEY));
    if (!Array.isArray(value)) return [];
    return value.filter(c => c && typeof c.id === 'string' && typeof c.title === 'string' && Array.isArray(c.messages))
      .map(c => ({ ...c, serverId: isServerConversationId(c.serverId) ? c.serverId : null,
        expired: c.expired === true, draft: typeof c.draft === 'string' ? c.draft : '', messages: c.messages
        .filter(m => m && typeof m.id === 'string' && typeof m.content === 'string' && ['user', 'assistant', 'notice'].includes(m.role)
          && !(m.role === 'notice' && m.content.includes('Live AI Analyst replies are not connected yet')))
        .map(m => ({ ...m,
          status: m.status === 'pending' ? 'failed' : m.status,
          error: m.status === 'pending' ? 'The previous request did not finish in this browser. The server may still be processing.' : m.error,
          visualizations: Array.isArray(m.visualizations) ? m.visualizations.filter(v => typeof v?.title === 'string' && Array.isArray(v?.figure?.data)) : [],
          evidence: Array.isArray(m.evidence) ? m.evidence.filter(e=>e && typeof e.id === 'string' && typeof e.title === 'string').slice(0,40) : [],
          activity: Array.isArray(m.activity) ? m.activity.filter(e=>e && typeof e.label === 'string').slice(-20) : [],
          attachments: Array.isArray(m.attachments) ? m.attachments.filter(f => f && typeof f.id === 'string' && typeof f.name === 'string' && Number.isFinite(f.size)) : [] })) }));
  } catch { return []; }
}

export function conversationTitle(text) {
  return text.trim().replace(/\s+/g, ' ').slice(0, 60) || 'Attached files';
}
