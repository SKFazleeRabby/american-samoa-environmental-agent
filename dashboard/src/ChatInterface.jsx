import React, { lazy, Suspense, useEffect, useRef, useState, useTransition } from 'react';
import { CHAT_KEY, conversationTitle, loadConversations, newConversation } from './chatStorage.js';
import { streamChatMessage, deleteChatConversation } from './chatApi.js';
import AgentAnswer from './AgentAnswer.jsx';
import AgentProgress, {ActivityLog} from './AgentProgress.jsx';
import {initialProgress, applyChatEvent} from './chatProgress.js';
import './agentTransparency.css';
import PageLoading from './PageLoading.jsx';
const ChatWelcome = lazy(() => import('./ChatWelcome.jsx'));

const Icon = ({ name }) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;
const dateLabel = value => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Saved conversation' : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
};

export default function ChatInterface({ visible, onExplorer }) {
  const [conversations, setConversations] = useState(() => { const loaded = loadConversations(); return loaded.length ? loaded : [newConversation()]; });
  const [activeId, setActiveId] = useState(() => conversations[0].id);
  const [search, setSearch] = useState('');
  const [switching, startChatTransition] = useTransition();
  const [sidebar, setSidebar] = useState(() => window.innerWidth > 850);
  const [pending, setPending] = useState({});
  const [actionBusy, setActionBusy] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [storageError, setStorageError] = useState(false);
  const [action, setAction] = useState(null);
  const [rename, setRename] = useState('');
  const input = useRef(null), end = useRef(null), scroll = useRef(null), modal = useRef(null), requests = useRef(new Map()), stickToBottom = useRef(true);
  const active = conversations.find(c => c.id === activeId) || conversations[0];
  const empty = active.messages.length === 0;
  useEffect(() => () => { requests.current.forEach(controller => controller.abort()); }, []);
  useEffect(() => {
    const closeMenus = event => {
      if (event.type === 'keydown' && event.key !== 'Escape') return;
      if (event.type === 'pointerdown' && event.target.closest('.conversation-menu')) return;
      document.querySelectorAll('.conversation-menu[open]').forEach(menu=>{menu.open=false;});
    };
    document.addEventListener('pointerdown',closeMenus);
    document.addEventListener('keydown',closeMenus);
    return () => { document.removeEventListener('pointerdown',closeMenus); document.removeEventListener('keydown',closeMenus); };
  },[]);
  useEffect(() => {
    try { localStorage.setItem(CHAT_KEY, JSON.stringify(conversations)); setStorageError(false); }
    catch { setStorageError(true); }
  }, [conversations]);
  useEffect(() => { if (visible && !empty && stickToBottom.current) end.current?.scrollIntoView({ block: 'nearest' }); }, [active.messages.length, active.id, visible, empty, pending[active.id]?.content, pending[active.id]?.activity.length]);
  useEffect(() => { if (empty && scroll.current) scroll.current.scrollTop = 0; }, [active.id, empty]);
  useEffect(() => { if (feedback) { const timer = setTimeout(() => setFeedback(''), 3500); return () => clearTimeout(timer); } }, [feedback]);
  useEffect(() => { if (input.current) { input.current.style.height = 'auto'; input.current.style.height = Math.min(input.current.scrollHeight, 180) + 'px'; } }, [active.draft, visible]);
  function update(change) { setConversations(items => items.map(c => c.id === active.id ? { ...c, ...change } : c)); }
  function select(id) { startChatTransition(() => setActiveId(id)); if (window.innerWidth <= 850) setSidebar(false); }
  function create() {
    const existing = conversations.find(c => !c.messages.length && !c.draft);
    if (existing) select(existing.id);
    else { const fresh = newConversation(); setConversations(items => [fresh, ...items]); select(fresh.id); }
    requestAnimationFrame(() => input.current?.focus());
  }
  async function send(event) {
    event.preventDefault();
    await runMessage(active, active.draft.trim());
  }
  async function runMessage(conversation, text, retryId = null) {
    if (!text || requests.current.has(conversation.id)) return;
    if (conversation.expired) { setFeedback('Start a new conversation; this server session has expired.'); return; }
    if (text.length > 4000) { setFeedback('Keep each message within 4,000 characters.'); return; }
    const id = conversation.id, messageId = retryId || crypto.randomUUID();
    const controller = new AbortController();
    let progress = {...initialProgress(), startedAt:Date.now()};
    requests.current.set(id, controller);
    setPending(items => ({ ...items, [id]: progress }));
    setConversations(items => items.map(c => c.id !== id ? c : { ...c,
      draft: retryId ? c.draft : '', title: !c.messages.length ? conversationTitle(text) : c.title,
      updatedAt: new Date().toISOString(), messages: retryId
        ? [...c.messages.filter(m => m.id !== messageId), { ...c.messages.find(m => m.id === messageId), status: 'pending', error: '' }]
        : [...c.messages, { id: messageId, role: 'user', content: text, status: 'pending', attachments: [], createdAt: new Date().toISOString() }] }));
    input.current?.focus();
    try {
      const result = await streamChatMessage(text, conversation.serverId, { signal: controller.signal,
        onEvent: event => {
          if (controller.signal.aborted || requests.current.get(id) !== controller) return;
          progress = applyChatEvent(progress, event);
          setPending(items => ({...items, [id]:progress}));
        } });
      setConversations(items => items.map(c => c.id !== id ? c : { ...c, serverId: result.conversation_id,
        updatedAt: new Date().toISOString(), messages: [
          ...c.messages.map(m => m.id === messageId ? { ...m, status: 'sent', error: '' } : m),
          { id: crypto.randomUUID(), role: 'assistant', content: result.answer.content,
            visualizations: result.answer.visualizations, evidence:result.answer.evidence || [],
            activity:progress.activity.map(item=>({...item,status:'complete'})),
            durationMs:Math.max(0,Date.now()-progress.startedAt), createdAt: new Date().toISOString() },
        ] }));
    } catch (error) {
      const expired = error.status === 404;
      const message = error.name === 'AbortError' ? 'Stopped waiting. The server may still be processing this message.' : error.message;
      setConversations(items => items.map(c => c.id !== id ? c : { ...c,
        ...(expired ? { serverId: null, expired: true } : {}),
        messages: c.messages.map(m => m.id === messageId ? { ...m, status: 'failed', error: message } : m) }));
    } finally {
      requests.current.delete(id);
      setPending(items => { const next = { ...items }; delete next[id]; return next; });
    }
  }
  async function copy(text) { try { await navigator.clipboard.writeText(text); setFeedback('Copied to clipboard.'); } catch { setFeedback('Clipboard unavailable. Select the message text to copy it.'); } }
  function openAction(type, conversation) { setAction({ type, id: conversation.id }); setRename(conversation.title); modal.current.showModal(); }
  async function applyAction(event) {
    event.preventDefault();
    if (actionBusy) return;
    if (action.type === 'rename') setConversations(items => items.map(c => c.id === action.id ? { ...c, title: rename.trim() || c.title } : c));
    else {
      if (requests.current.has(action.id)) { setFeedback('Wait for this conversation’s reply before deleting it.'); return; }
      setActionBusy(true);
      try { await deleteChatConversation(conversations.find(c => c.id === action.id)?.serverId); }
      catch (error) { setFeedback(error.message); setActionBusy(false); return; }
      const remaining = conversations.filter(c => c.id !== action.id);
      const next = remaining.length ? remaining : [newConversation()];
      setConversations(next); if (active.id === action.id) select(next[0].id);
    }
    setActionBusy(false);
    modal.current.close(); setAction(null);
  }
  function exportChat() {
    const text = `# ${active.title}\n\n` + active.messages.map(m => `## ${m.role === 'user' ? 'You' : m.role === 'assistant' ? 'Pip' : 'Notice'}\n\n${m.content}${m.attachments?.length ? '\n\nAttachments (metadata only): ' + m.attachments.map(f => f.name).join(', ') : ''}`).join('\n\n');
    const url = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }));
    const link = document.createElement('a'); link.href = url; link.download = 'drought-analyst-conversation.md'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <main className={`analyst-layout ${sidebar ? 'with-sidebar' : ''}`}>
    {sidebar && <button className="sidebar-scrim" aria-label="Close conversation sidebar" onClick={() => setSidebar(false)} />}
    <aside className="chat-sidebar" hidden={!sidebar} aria-label="Conversations">
      <div className="sidebar-heading"><span className="sidebar-label"><Icon name="pip" />Pip <small>AI Analyst</small></span><button className="chat-icon-button" aria-label="Close conversation sidebar" onClick={() => setSidebar(false)}><Icon name="sidebar" /></button></div>
      <button className="new-chat-button" onClick={create}><Icon name="plus" />New conversation</button>
      <label className="chat-search"><Icon name="search" /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search conversations" aria-label="Search conversations" />{search && <button className="chat-icon-button" aria-label="Clear search" onClick={() => setSearch('')}><Icon name="close" /></button>}</label>
      <div className="history-heading">CONVERSATIONS <span>{conversations.filter(c => c.messages.length).length}</span></div>
      <div className="conversation-list">{conversations.filter(c => `${c.title} ${c.messages.map(m => m.content).join(' ')}`.toLowerCase().includes(search.toLowerCase())).map(c => <div className={`conversation-item ${active.id === c.id ? 'active' : ''}`} key={c.id}>
        <button className="conversation-select" onClick={() => select(c.id)} aria-current={active.id === c.id ? 'true' : undefined}><Icon name="chat" /><span><strong>{c.title}</strong><small>{c.messages.length ? dateLabel(c.updatedAt) : 'No messages yet'}</small></span></button>
        <details className="conversation-menu"><summary aria-label={`Actions for ${c.title}`}><Icon name="more" /></summary><div className="conversation-actions"><button className="chat-icon-button" aria-label={`Rename ${c.title}`} onClick={() => openAction('rename', c)}><Icon name="edit" /><span>Rename</span></button><button className="chat-icon-button" aria-label={`Delete ${c.title}`} disabled={!!pending[c.id] || actionBusy} onClick={() => openAction('delete', c)}><Icon name="trash" /><span>Delete</span></button></div></details>
      </div>)}{search && !conversations.some(c => `${c.title} ${c.messages.map(m => m.content).join(' ')}`.toLowerCase().includes(search.toLowerCase())) && <p className="chat-search-empty">No conversations found.</p>}</div>
      <div className="sidebar-bottom"><div className="local-profile"><span className="storage-icon"><Icon name="layers" /></span><span><strong>Your conversations, kept here</strong><small>Saved on this device</small></span></div></div>
    </aside>
    <section className="chat-main" aria-label="AI Analyst conversation">
      <header className="chat-utilities"><div>{!sidebar && <button className="chat-icon-button" aria-label="Open conversation sidebar" onClick={() => setSidebar(true)}><Icon name="sidebar" /></button>}<span>{empty ? 'New chat' : active.title}</span></div><div>{!empty && <button className="chat-icon-button" onClick={exportChat} aria-label="Download conversation" title="Download conversation"><Icon name="download" /></button>}{!sidebar && <button className="chat-icon-button" aria-label="New conversation" onClick={create}><Icon name="plus" /></button>}</div></header>
      {active.expired && <p className="chat-storage-warning" role="alert">This server conversation expired or restarted. Your saved messages remain on this device. <button type="button" className="text-button" onClick={create}>Start a new conversation</button></p>}
      {storageError && <p className="chat-storage-warning" role="alert">Browser storage is unavailable or full. Changes will last only for this session.</p>}
      <div ref={scroll} key={active.id} className={`chat-scroll ${empty ? 'welcome-scroll' : ''}`} onScroll={event=>{const el=event.currentTarget;stickToBottom.current=el.scrollHeight-el.scrollTop-el.clientHeight<100;}}>
        {switching ? <PageLoading compact /> : empty ? <Suspense fallback={<PageLoading compact />}><ChatWelcome onPrompt={prompt => { update({draft:prompt}); input.current?.focus(); }} onExplorer={onExplorer} /></Suspense>
          : <div className="message-list"><div className="conversation-intro"><span><Icon name="layers" /></span><p>{active.title}<small>American Samoa · Pip</small></p></div>{active.messages.map(m => m.role === 'user' ? <article className="chat-message user-message" key={m.id} aria-label="Your message"><div className="message-author">You<span>AS</span></div>{m.content && <div className="message-bubble">{m.content}</div>}{m.attachments?.length > 0 && <div className="message-files">{m.attachments.map(f => <span key={f.id}><Icon name="file" />{f.name}</span>)}</div>}<div className="message-actions"><button className="chat-icon-button" aria-label="Copy message" onClick={() => copy(m.content)}><Icon name="copy" /></button><button className="chat-icon-button" aria-label="Use message as a new draft" onClick={() => { update({ draft: m.content }); input.current?.focus(); }}><Icon name="edit" /></button></div>{m.status === 'failed' && <div className="chat-request-error" role="alert"><p>{m.error || 'This message could not be sent.'}</p>{!active.expired && <button type="button" className="text-button" disabled={!!pending[active.id]} onClick={() => runMessage(active, m.content, m.id)}>Retry message</button>}</div>}</article> : <article className="chat-message system-message" key={m.id}><span className="analyst-message-mark"><Icon name="pip" /></span><div><strong>{m.role === 'assistant' ? 'Pip' : 'Notice'}</strong>{m.role === 'assistant' ? <><ActivityLog items={m.activity} durationMs={m.durationMs} complete /><AgentAnswer message={m} /></> : <p>{m.content}</p>}<button className="chat-icon-button" aria-label="Copy reply" onClick={() => copy(m.content)}><Icon name="copy" /></button></div></article>)}{pending[active.id] && <AgentProgress progress={pending[active.id]} />}<div ref={end} /></div>}
      </div>
      <div className="composer-region"><form className="chat-composer" onSubmit={send}>
        <label className="sr-only" htmlFor="analyst-message">Message AI Analyst</label><textarea id="analyst-message" maxLength={4000} disabled={active.expired} ref={input} value={active.draft} placeholder="What would you like to understand?" rows={2} onChange={e => update({ draft: e.target.value })} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(e); } }} />
        <div className="composer-controls"><div><button type="button" className="chat-icon-button" aria-label="File uploads unavailable" title="File uploads are not supported by the chat API" disabled><Icon name="attach" /></button><span className="composer-scope"><Icon name="pin" />American Samoa</span></div><div><span className="keyboard-hint">Shift + Enter for a new line</span>{pending[active.id] ? <button type="button" className="send-message stop-response" aria-label="Stop response" title="Stop response" onClick={()=>requests.current.get(active.id)?.abort()}><span aria-hidden="true" /></button> : <button className="send-message" disabled={!active.draft.trim() || active.expired} aria-label="Send message"><Icon name="send" /></button>}</div></div>
      </form><p className="composer-disclaimer"><Icon name="info" />AI can make mistakes. Check the evidence and data coverage in each answer.</p></div>
    </section>
    <dialog className="workspace-dialog" ref={modal} onCancel={event => { if (actionBusy) event.preventDefault(); else setAction(null); }}><form onSubmit={applyAction}><h2>{action?.type === 'rename' ? 'Rename conversation' : 'Delete conversation?'}</h2>{action?.type === 'rename' ? <label>Conversation name<input value={rename} onChange={e => setRename(e.target.value)} maxLength={100} required autoFocus /></label> : <p>This removes the saved conversation from this browser and forgets its current server session.</p>}<div className="chat-dialog-actions"><button type="button" className="chat-secondary" disabled={actionBusy} onClick={() => { modal.current.close(); setAction(null); }}>Cancel</button><button disabled={actionBusy} className={action?.type === 'delete' ? 'chat-danger' : 'chat-primary'}>{action?.type === 'rename' ? 'Save name' : 'Delete'}</button></div></form></dialog>
    <div className={`chat-feedback ${feedback ? 'visible' : ''}`} role="status">{feedback}</div>
  </main>;
}
