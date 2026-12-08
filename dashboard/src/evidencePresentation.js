export function evidenceFacts(item) {
  const selection = item.selection || {};
  const facts = [];
  const start = selection.start_date || selection.start;
  const end = selection.end_date || selection.end;
  if (start || end) facts.push([start,end].filter(Boolean).map(String).join(' → '));
  const stations = selection.station_codes || selection.station_code;
  if (stations) facts.push(Array.isArray(stations) ? stations.join(', ') : String(stations));
  const variables = selection.variable_codes || selection.variable_code;
  if (variables) facts.push(Array.isArray(variables) ? variables.join(', ') : String(variables));
  const rows = Array.isArray(item.preview) ? item.preview : item.preview?.rows;
  if (Array.isArray(rows)) facts.push(`${rows.length} preview ${rows.length === 1 ? 'row' : 'rows'}`);
  if (item.pdf_page) facts.push(`PDF page ${item.pdf_page}`);
  return facts;
}

export function evidenceStatus(item) {
  if (item.verification === 'citation_verified') return 'Quote verified';
  if (item.kind === 'data') return 'Data tool result';
  if (item.cited) return 'Cited source';
  return 'Retrieved only';
}
