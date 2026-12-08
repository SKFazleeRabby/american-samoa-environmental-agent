import React, {useState} from 'react';

export default function EvidenceDataPreview({value}) {
  const [page,setPage] = useState(0);
  const rows = Array.isArray(value) ? value : Array.isArray(value?.rows) ? value.rows : null;
  if (rows?.length && rows.every(row=>row && typeof row === 'object' && !Array.isArray(row))) {
    const allColumns = [...new Set(rows.flatMap(row=>Object.keys(row)))];
    const columns = allColumns.slice(0,12);
    const pages = Math.ceil(rows.length / 8);
    return <div className="evidence-data"><div className="agent-evidence-table" tabIndex={0} role="region" aria-label="Evidence data preview"><table><thead><tr>{columns.map(key=><th key={key}>{key.replaceAll('_',' ')}</th>)}</tr></thead><tbody>{rows.slice(page*8,(page+1)*8).map((row,i)=><tr key={i}>{columns.map(key=><td key={key}>{row[key] == null ? '—' : typeof row[key] === 'object' ? JSON.stringify(row[key]) : String(row[key])}</td>)}</tr>)}</tbody></table></div><div className="evidence-pagination"><span>{rows.length} preview rows{allColumns.length > 12 ? ' · first 12 fields shown' : ''}</span>{pages > 1 && <span><button type="button" disabled={page===0} onClick={()=>setPage(page-1)} aria-label="Previous evidence page">Previous</button>{page+1} / {pages}<button type="button" disabled={page+1===pages} onClick={()=>setPage(page+1)} aria-label="Next evidence page">Next</button></span>}</div></div>;
  }
  return <details className="evidence-raw"><summary>Inspect returned data</summary><pre>{JSON.stringify(value,null,2)}</pre></details>;
}
