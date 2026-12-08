import React from 'react';
const Icon = ({name}) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;

export default function ExplorerComposer({question,setQuestion,inputRef,ask,querying,overview,compact=false,error,failedQuestion,onRetry,onEditFailed,onDismissError,onCancel,completion,onViewResult,notice,onDismissNotice,hideFeedback=false}) {
  const id = compact ? 'ex-followup-prompt' : 'ex-prompt';
  return <div className="ex-composer-stack">
    {error ? <div className="ex-query-feedback is-error" role="alert"><Icon name="warning" /><div><strong>We couldn’t run that query</strong><p>{error}</p>{failedQuestion && <small>{failedQuestion}</small>}<div className="ex-feedback-actions"><button type="button" onClick={onRetry} disabled={querying}>Try again</button><button type="button" onClick={onEditFailed}>Edit question</button></div></div><button type="button" className="ex-feedback-close" onClick={onDismissError} aria-label="Dismiss query error"><Icon name="close" /></button></div>
      : querying && !hideFeedback ? <div className="ex-query-feedback is-working" role="status"><Icon name="search" /><div><strong>Finding your observations</strong><p>Resolving stations, dates, and recorded data…</p></div><button type="button" className="ex-feedback-action" onClick={onCancel}>Cancel</button></div>
      : notice ? <div className="ex-query-feedback" role="status"><Icon name="info" /><div><p>{notice}</p></div><button type="button" className="ex-feedback-close" onClick={onDismissNotice} aria-label="Dismiss notification"><Icon name="close" /></button></div>
      : completion ? <div className="ex-query-feedback is-ready" role="status"><Icon name="check" /><div><strong>Result ready</strong><p>Query {completion.sequence} · {completion.records.toLocaleString()} matching records</p></div><button type="button" className="ex-feedback-action" onClick={()=>onViewResult(completion.id)}>View result<Icon name="arrow" /></button></div> : null}
    <form className="ex-question-form" onSubmit={event=>{event.preventDefault();ask();}} aria-label={compact ? 'Ask a follow-up question' : 'Explore observations'}>
      {compact && <div className="ex-dock-label"><Icon name="chat" /><span>Keep exploring</span><small>Stations · variables · date ranges</small></div>}
      <label className="ex-sr-only" htmlFor={id}>{compact ? 'Ask a follow-up' : 'Ask your data'}</label><textarea ref={inputRef} id={id} value={question} maxLength={2000} placeholder={compact ? 'Ask a follow-up, or explore something new…' : 'e.g., How much rainfall did each station receive this week?'} onChange={event=>setQuestion(event.target.value)} onKeyDown={event=>{if(event.key==='Enter' && !event.shiftKey && !event.nativeEvent.isComposing){event.preventDefault();ask();}}} aria-invalid={!!error} />
      <div className="ex-composer-actions"><span>{compact ? 'Enter to ask · Shift+Enter for a new line' : 'Enter to run · Shift+Enter for a new line'}</span><button className="ex-button primary" disabled={querying || !overview || !question.trim()}><Icon name={querying ? 'clock' : 'send'} />{querying ? 'Working…' : compact ? 'Ask question' : 'Run query'}</button></div>
    </form>
  </div>;
}
