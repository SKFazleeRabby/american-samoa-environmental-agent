export const SAVED_QUERY_KEY = 'drought-explorer-saved-queries-v1';

export function explorerErrorMessage(message) {
  const text = String(message || 'The query could not be completed. Please try again.');
  // Keep the actionable validation instruction without Python/Pydantic diagnostics.
  const valueError = text.match(/Value error,\s*([^\n]+?)(?=\s*\[type=|\n|$)/);
  if (valueError) return valueError[1].trim();
  if (/validation errors? for ExplorerScope/i.test(text)) return 'Check your stations, variables, and dates, then try again.';
  return text;
}

function validScope(scope) {
  const validDate = date => typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date)) && new Date(date).toISOString().slice(0,10) === date;
  return scope && validDate(scope.start_date) && validDate(scope.end_date) && scope.start_date <= scope.end_date && (Date.parse(scope.end_date)-Date.parse(scope.start_date))/86400000 < 366
    && Array.isArray(scope.station_codes) && scope.station_codes.length > 0 && scope.station_codes.length <= 50 && scope.station_codes.every(code=>typeof code === 'string')
    && Array.isArray(scope.variable_codes) && scope.variable_codes.length > 0 && scope.variable_codes.length <= 10 && scope.variable_codes.every(code=>typeof code === 'string');
}

export function readSavedQueries(storage) {
  const value = JSON.parse(storage.getItem(SAVED_QUERY_KEY) || '[]');
  if (!Array.isArray(value)) return [];
  return value.filter(item => typeof item?.question === 'string' && item.question.length <= 2000 && validScope(item.scope)).slice(0,20);
}

export function saveQuery(storage, items, item) {
  const key = value => JSON.stringify([value.question,value.scope]);
  const next = [{question:item.question,scope:item.scope},...items.filter(value=>key(value)!==key(item))].slice(0,20);
  storage.setItem(SAVED_QUERY_KEY,JSON.stringify(next));
  return next;
}

export function queryShareUrl(href, question, scope) {
  const url = new URL(href);
  url.searchParams.set('explorerQuery',question);
  url.searchParams.set('explorerScope',JSON.stringify(scope));
  url.hash = 'explorer';
  return url.toString();
}

export function readSharedQuery(search) {
  try {
    const params = new URLSearchParams(search), question = params.get('explorerQuery');
    const scope = JSON.parse(params.get('explorerScope') || 'null');
    if (!question || question.length > 2000 || !validScope(scope)) return null;
    return { question, scope };
  } catch { return null; }
}

export function explorerQueryContext(previous) {
  // Only successful chat turns and restored queries provide chat context.
  // The overview date selector is deliberately absent from this API.
  return previous || null;
}

export function rainfallAnswer(result) {
  if (result.variables.length !== 1 || result.variables[0].code !== 'precipitation') return null;
  const rows = result.summary_table.filter(row=>row.variable_code === 'precipitation' && typeof row.value === 'number' && Number.isFinite(row.value));
  if (!rows.length || rows.some(row=>row.aggregation !== 'sum' || row.unit !== rows[0].unit)) return null;
  return {value:rows.reduce((total,row)=>total+row.value,0),unit:rows[0].unit,stations:rows.length};
}

export function explorerChartView(result, variableCode) {
  const variable = result.variables.find(item => item.code === variableCode) || result.variables[0];
  return {...result,
    variables: [variable, ...result.variables.filter(item => item.code !== variable.code)],
    chart_data: result.chart_data.filter(point => point.variable_code
      ? point.variable_code === variable.code
      : variable.code === result.variables[0].code),
  };
}
