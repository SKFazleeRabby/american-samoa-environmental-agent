import { request } from './api.js';

export function exportSelection(scope) {
  const { start_date, end_date, station_codes, variable_codes, resolution = 'daily' } = scope;
  return { start_date, end_date, station_codes, variable_codes, resolution,
    ...(scope.statistic ? {statistic:scope.statistic} : {}) };
}

const post = (path, body, options) => request(`/api/v1/explorer/${path}`, { ...options, method: 'POST', body });
export async function loadExplorerOverview({ dates, ...options } = {}) {
  const data = await request(`/api/v1/explorer/overview${dates ? '?' + new URLSearchParams({start_date:dates.start,end_date:dates.end}) : ''}`, options);
  if (![data?.stations, data?.variables, data?.summaries, data?.reporting_station_codes].every(Array.isArray)) throw new Error('The explorer overview has an unexpected format.');
  return data;
}
export async function exploreData(question, context, selectedStation, options) {
  const result = await post('query', { question, context: context || null, selected_station: selectedStation || null }, options);
  if (![result?.summary_table, result?.chart_data, result?.data?.rows, result?.variables, result?.stations].every(Array.isArray) || !result.scope) throw new Error('The exploration response has an unexpected format.');
  return result;
}
export const loadExplorerPage = (scope, page, pageSize, options) => post('records', { ...exportSelection(scope), page, page_size: pageSize }, options);
export const previewExplorerExport = (scope, options) => post('export/preview', exportSelection(scope), options);
export const downloadExplorerData = (scope, options) => post('export.csv', exportSelection(scope), options);

export function saveExplorerCsv(blob, scope) {
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  link.href = url; link.download = `observations_${scope.start_date}_${scope.end_date}_${scope.resolution || 'daily'}.csv`;
  document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
