export const initialProgress = () => ({activity:[], content:'', visualizations:[], evidence:[]});

export function progressDuration(milliseconds) {
  const seconds = Math.max(0, Math.floor((Number.isFinite(milliseconds) ? milliseconds : 0) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export function pendingAnswer(progress) {
  // Evidence is attached only to the authoritative, completed assistant message.
  return {content:progress.content, visualizations:progress.visualizations};
}

export function applyChatEvent(previous, event) {
  const state = previous || initialProgress();
  if (event.type === 'draft' && typeof event.content === 'string') return {...state, content:event.content};
  if (event.type === 'charts' && Array.isArray(event.visualizations)) return {...state, visualizations:event.visualizations};
  if (event.type === 'evidence' && event.evidence?.id) return {...state,
    evidence:[...state.evidence.filter(item=>item.id !== event.evidence.id), event.evidence].slice(-40)};
  if (event.type === 'progress' && typeof event.label === 'string') {
    const activity = [...state.activity];
    const last = activity.findLastIndex(item=>item.stage === event.stage && item.status === 'running');
    if (last >= 0) activity[last] = event;
    else activity.push(event);
    return {...state, activity:activity.slice(-20)};
  }
  return state;
}

export function sourceHref(source) {
  try {
    const url = new URL(source.url);
    if (!['http:','https:'].includes(url.protocol) || url.username) return null;
    if (Number.isInteger(source.pdf_page) && source.pdf_page > 0 && /\.pdf$/i.test(url.pathname)) url.hash = `page=${source.pdf_page}`;
    return url.href;
  } catch {return null;}
}

export function groupEvidence(items) {
  const primary = items.filter(item=>item.kind === 'data' || item.cited || item.verification === 'citation_verified');
  return {primary, retrieved:items.filter(item=>!primary.includes(item))};
}
