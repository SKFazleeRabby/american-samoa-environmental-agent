export const isNumber = value => typeof value === 'number' && Number.isFinite(value);
export const number = (value, digits = 1) => isNumber(value)
  ? new Intl.NumberFormat('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value) : '—';

export function completedLocalDate(now = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    year: 'numeric', month: '2-digit', day: '2-digit', timeZone: 'Pacific/Pago_Pago',
  }).formatToParts(now).map(p => [p.type, p.value]));
  const day = new Date(`${parts.year}-${parts.month}-${parts.day}T12:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}

export function rangeDates(days, end = completedLocalDate()) {
  const start = new Date(`${end}T12:00:00Z`);
  start.setUTCDate(start.getUTCDate() - days + 1);
  return { start: start.toISOString().slice(0, 10), end };
}

export const dateLabel = value => value ? new Intl.DateTimeFormat('en-US', {
  month: 'short', day: 'numeric', timeZone: 'UTC',
}).format(new Date(`${value}T12:00:00Z`)) : '—';

export function timestamp(value) {
  if (!value || !Number.isFinite(Date.parse(value))) return 'Not available';
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Pacific/Pago_Pago' }).format(new Date(value));
}

export const statusLabel = value => ({ incomplete_rainfall_data: 'Incomplete rainfall window',
  insufficient_history: 'Insufficient baseline history', gamma_fit_unavailable: 'SPI fit unavailable',
  ok: 'Available', partial: 'Partial coverage', provisional: 'Provisional estimate', unavailable: 'Not available',
})[value] || (value || 'Not available').replaceAll('_', ' ');

export const categoryColor = category => ({ D0: '#f2dfa1', D1: '#f4c46e', D2: '#eea46c', D3: '#e89991', D4: '#d79aa8', None: '#aed39c' })[category] || '#91a6b8';

export function stationRows(report) {
  const assessments = new Map((report?.drought?.stations || []).map(s => [s.station_code, s]));
  return (report?.stations?.stations || []).map(row => {
    const spi = assessments.get(row.station.code)?.spi.results.find(s => s.timescale_months === 3);
    return { ...row, spi, color: categoryColor(spi?.spi_usdm_category) };
  });
}

export function updatesByVariable(updates = []) {
  const byCode = new Map();
  for (const row of updates) {
    const previous = byCode.get(row.variable_code);
    if (!previous || Date.parse(row.latest_observed_at) > Date.parse(previous.latest_observed_at)) byCode.set(row.variable_code, row);
  }
  return [...byCode.values()].sort((a, b) => a.variable_code.localeCompare(b.variable_code));
}

// Null points break paths; they are never plotted as zero or connected across a gap.
export function lineSegments(values, width, height, max, left = 35, top = 12) {
  const segments = [];
  let current = [];
  values.forEach((value, i) => {
    if (!isNumber(value)) { if (current.length) segments.push(current); current = []; return; }
    const x = left + (values.length === 1 ? width / 2 : i * width / (values.length - 1));
    const y = top + height - value / max * height;
    current.push({ x, y, value });
  });
  if (current.length) segments.push(current);
  return segments;
}

export function mapCoordinates(stations) {
  const usable = stations.filter(s => isNumber(s.latitude) && isNumber(s.longitude) && Math.abs(s.latitude) <= 90 && Math.abs(s.longitude) <= 180);
  if (!usable.length) return [];
  const lon = usable.map(s => s.longitude), lat = usable.map(s => s.latitude);
  const lonMin = Math.min(...lon) - .015, lonMax = Math.max(...lon) + .015;
  const latMin = Math.min(...lat) - .015, latMax = Math.max(...lat) + .015;
  return usable.map(s => ({ ...s, x: 45 + (s.longitude - lonMin) / (lonMax - lonMin) * 510,
    y: 30 + (latMax - s.latitude) / (latMax - latMin) * 190 }));
}


export function assessmentDates(day, now = new Date()) {
  let selected;
  if (day) selected = new Date(`${day}T12:00:00Z`);
  else {
    selected = new Date(now);
    selected.setUTCHours(12, 0, 0, 0);
    selected.setUTCDate(selected.getUTCDate() - (selected.getUTCDay() + 5) % 7);
    if (selected > now) selected.setUTCDate(selected.getUTCDate() - 7);
  }
  if (!Number.isFinite(selected.getTime()) || selected.getUTCDay() !== 2 || selected > now) throw new Error('Choose a Tuesday whose 12:00 UTC cutoff has passed.');
  const iso = offset => new Date(selected.getTime() + offset * 86400000).toISOString().slice(0, 10);
  return { start: iso(-7), end: iso(-1), assessment_date: iso(0) };
}


export function localToday(now = new Date()) {
  const day = new Date(`${completedLocalDate(now)}T12:00:00Z`);
  day.setUTCDate(day.getUTCDate() + 1);
  return day.toISOString().slice(0, 10);
}

export function assessmentInRange(dates, now = new Date()) {
  const last = new Date(`${dates.end}T12:00:00Z`);
  last.setUTCDate(last.getUTCDate() - (last.getUTCDay() + 5) % 7);
  const latest = assessmentDates(undefined, now).assessment_date;
  const day = [last.toISOString().slice(0, 10), latest].sort()[0];
  return day >= dates.start ? day : null;
}
