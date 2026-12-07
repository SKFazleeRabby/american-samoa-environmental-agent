// Public HTTP configuration only. Database credentials remain in the Python service.
export const API_BASE = (import.meta.env?.VITE_API_BASE_URL || '').replace(/\/$/, '');

export function reportQuery({ dates, selected }) {
  const params = new URLSearchParams(dates.assessment_date ? { assessment_date: dates.assessment_date } : { start_date: dates.start, end_date: dates.end });
  // null means the backend's active rainfall network. An empty explicit set is invalid.
  if (selected !== null) {
    if (!selected.length) throw new Error('Select at least one station.');
    selected.forEach(code => params.append('station_codes', code));
  }
  return params.toString();
}

export async function request(path, { signal, fetchImpl = fetch, timeoutMs = 60000, method = 'GET', body } = {}) {
  const controller = new AbortController();
  let timedOut = false;
  const cancel = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', cancel, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  try {
    const response = await fetchImpl(`${API_BASE}${path}`, { signal: controller.signal, method,
      headers: { Accept: path.includes('.csv') ? 'text/csv' : 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const detail = typeof body?.detail === 'string' ? body.detail : Array.isArray(body?.detail)
        ? body.detail.map(item => item.msg).join('; ') : null;
      if (response.status === 404 && detail === 'Not Found' && path.startsWith('/api/v1/explorer/')) {
        throw new Error('Data Explorer API is unavailable. Restart the backend to load the Explorer endpoints, then retry.');
      }
      const error = new Error(detail || `The API returned HTTP ${response.status}. Check that the backend is running.`);
      error.status = response.status;
      throw error;
    }
    if (response.status === 204) return null;
    // Consume the body while the timeout and cancellation signal are still active.
    if (path.includes('.csv')) {
      if (!response.headers.get('content-type')?.includes('text/csv')) throw new Error('The API did not return a CSV file.');
      return await response.blob();
    }
    return await response.json().catch(error => {
      if (error.name === 'AbortError') throw error;
      throw new Error('The API returned an invalid response. Check the API URL or development proxy.');
    });
  } catch (error) {
    if (timedOut) throw new Error(path.startsWith('/api/v1/chat')
      ? 'The agent request timed out. The server may still be processing; wait before retrying.'
      : path.startsWith('/api/v1/explorer/')
        ? 'The Data Explorer request timed out. Retry, or specify the station, variable, and dates explicitly (for example, December 2025).'
      : 'The dashboard request timed out. Try fewer stations or retry.');
    if (error.name === 'AbortError') throw error;
    if (error instanceof TypeError) throw new Error(path.startsWith('/api/v1/chat')
      ? 'Cannot reach the AI agent. Check the connection and try again.'
      : 'Cannot reach the dashboard API. Start FastAPI and check the connection settings.');
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}

export async function loadCatalog(options) {
  const stations = await request('/api/v1/stations?status=active&category=all', options);
  if (!Array.isArray(stations)) throw new Error('The station catalog has an unexpected format.');
  return stations;
}

export function validateReport(report) {
  const arrays = [report?.metadata?.station_codes, report?.overview?.metrics, report?.rainfall?.points,
    report?.drought?.area?.spi?.results, report?.stations?.stations, report?.historical?.windows,
    report?.weekly?.weeks, report?.alerts?.insights, report?.data_status?.updates];
  if (!arrays.every(Array.isArray)) throw new Error('The dashboard response does not match the API contract.');
  return report;
}

export async function loadReport(filters, options) {
  return validateReport(await request(`/api/v1/dashboard?${reportQuery(filters)}`, options));
}

export async function loadCurrentConditions(filters, options) {
  const result = await request(`/api/v1/dashboard/current?${reportQuery(filters)}`, options);
  if (!Array.isArray(result?.metadata?.station_codes) || !Array.isArray(result?.metrics)) {
    throw new Error('The current conditions response does not match the API contract.');
  }
  return result;
}

export function loadStationCsv(filters, options) {
  return request(`/api/v1/dashboard/stations.csv?${reportQuery(filters)}`, options);
}
