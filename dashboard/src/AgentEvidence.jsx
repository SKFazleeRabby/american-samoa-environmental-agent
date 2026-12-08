import React, {lazy, Suspense, useState} from 'react';
import {sourceHref,groupEvidence} from './chatProgress.js';
import {evidenceFacts,evidenceStatus} from './evidencePresentation.js';
const DataPreview = lazy(() => import('./EvidenceDataPreview.jsx'));
const Icon = ({name}) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;

function EvidenceItem({item}) {
  const [open,setOpen] = useState(false);
  const href = sourceHref(item);
  const facts = evidenceFacts(item);
  return <details className="evidence-item" onToggle={event=>setOpen(event.currentTarget.open)}>
    <summary><span className="evidence-kind-icon"><Icon name={item.kind === 'data' ? 'layers' : item.kind === 'document' ? 'file' : 'search'} /></span>
      <span className="evidence-item-heading"><strong>{item.title}</strong><span>{facts.length ? facts.join(' · ') : item.kind === 'data' ? 'Recorded query output' : 'Retrieved reference'}</span></span>
      <span className={`evidence-status ${item.verification === 'citation_verified' ? 'verified' : ''}`}>{evidenceStatus(item)}</span><Icon name="chevron" /></summary>
    {open && <div className="evidence-item-body">
      {href && <a className="evidence-source-link" href={href} target="_blank" rel="noopener noreferrer"><Icon name="arrow" />Open {item.pdf_page ? `source · PDF page ${item.pdf_page}` : 'source'}<small>{new URL(href).hostname}</small></a>}
      {item.finding && <p>{item.finding}</p>}{item.quote && <blockquote>{item.quote}</blockquote>}
      {!!Object.keys(item.selection || {}).length && <dl>{Object.entries(item.selection).map(([key,value])=><React.Fragment key={key}><dt>{key.replaceAll('_',' ')}</dt><dd>{value == null ? 'Not specified' : Array.isArray(value) ? value.join(', ') : String(value)}</dd></React.Fragment>)}</dl>}
      {item.preview != null && <Suspense fallback={<p role="status">Loading data preview…</p>}><DataPreview value={item.preview} /></Suspense>}
      {item.truncated && <p className="evidence-limit"><Icon name="info" />This is a limited preview of the tool result.</p>}
      {item.version_note && <p>{item.version_note}</p>}
    </div>}
  </details>;
}

export default function AgentEvidence({items = []}) {
  const [open,setOpen] = useState(false);
  const [filter,setFilter] = useState('all');
  const [search,setSearch] = useState('');
  if (!items.length) return null;
  const {primary,retrieved} = groupEvidence(items);
  const kinds = [...new Set(primary.map(item=>item.kind))];
  const shown = primary.filter(item=>(filter === 'all' || item.kind === filter) &&
    `${item.title} ${item.finding || ''} ${item.url || ''} ${evidenceFacts(item).join(' ')}`.toLowerCase().includes(search.toLowerCase()));
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(items,null,2)],{type:'application/json'}));
    const link = document.createElement('a'); link.href=url; link.download='answer-evidence.json'; link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <details className="agent-evidence" onToggle={event=>{if(event.target === event.currentTarget)setOpen(event.currentTarget.open);}}>
    <summary><span className="evidence-summary-icon"><Icon name="layers" /></span><span><strong>Evidence &amp; sources</strong><small>{primary.length} data/cited {primary.length === 1 ? 'source' : 'sources'}{retrieved.length ? ` · ${retrieved.length} other retrieved` : ''}</small></span><Icon name="chevron" /></summary>
    {open && <div className="evidence-content">
      <p>Inspect the data and references behind this answer. Source retrieval alone does not verify a claim.</p>
      {(kinds.length > 1 || primary.length > 4) && <div className="evidence-controls">{kinds.length > 1 && <div className="evidence-filters" aria-label="Filter evidence">{['all',...kinds].map(kind=><button type="button" key={kind} aria-pressed={filter===kind} onClick={()=>setFilter(kind)}>{({all:'All',data:'Data',document:'Documents',web:'Web'})[kind]}</button>)}</div>}{primary.length > 4 && <input aria-label="Search evidence" placeholder="Find a source or station…" value={search} onChange={event=>setSearch(event.target.value)} />}</div>}
      {shown.map(item=><EvidenceItem key={item.id} item={item} />)}
      {!shown.length && <p>No matching evidence.</p>}
      {retrieved.length > 0 && <details className="other-evidence"><summary>Other retrieved material ({retrieved.length}) · not necessarily used</summary>{retrieved.map(item=><EvidenceItem key={item.id} item={item} />)}</details>}
      <div className="evidence-footer"><span>Downloads contain the collected previews, which may be limited.</span><button type="button" onClick={download}><Icon name="download" />Download JSON</button></div>
    </div>}
  </details>;
}
