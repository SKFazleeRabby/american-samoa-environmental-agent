import React, {useEffect, useState} from 'react';
import AgentAnswer from './AgentAnswer.jsx';
import {progressDuration, pendingAnswer} from './chatProgress.js';

export function ActivityLog({items = [], complete = false, startedAt, durationMs}) {
  const [now, setNow] = useState(Date.now);
  useEffect(()=>{
    if (complete) return;
    const timer=setInterval(()=>setNow(Date.now()),1000);
    return ()=>clearInterval(timer);
  },[complete]);
  if (!items.length) return null;
  const duration=progressDuration(complete ? durationMs : now-(startedAt || now));
  return <details className={`agent-activity ${complete ? 'is-complete' : 'is-thinking'}`}>
    <summary><span className="agent-thinking-label">{complete ? Number.isFinite(durationMs) ? `Thought for ${duration}` : 'Activity' : 'Thinking'}</span>
      {!complete && <span className="agent-elapsed" aria-hidden="true">{duration}</span>}
      <svg className="agent-activity-chevron" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>
    </summary>
    <ol aria-label="Agent activity">{items.map((item,i)=><li key={i} className={complete || item.status==='complete' ? 'done' : 'current'}><span className="agent-step-marker" aria-hidden="true" /><span>{item.label}</span></li>)}</ol>
  </details>;
}

export default function AgentProgress({progress}) {
  const latest = progress.activity.at(-1);
  return <section className="chat-message system-message agent-live" aria-label="Response in progress" aria-busy="true">
    <span className="analyst-message-mark" aria-hidden="true"><svg><use href="#pip" /></svg></span>
    <div className="agent-live-body"><strong>Pip</strong>
      <ActivityLog items={progress.activity} startedAt={progress.startedAt} />
      <p className="agent-current-stage" role="status" aria-live="polite">{latest?.label || 'Connecting…'}</p>
      {progress.content && <p className="agent-draft-label">Draft · final checks in progress</p>}
      {Boolean(progress.content || progress.visualizations.length) && <AgentAnswer message={pendingAnswer(progress)} showEvidence={false} />}
    </div>
  </section>;
}
