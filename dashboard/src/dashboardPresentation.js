import { isNumber } from './data.js';

export const USDM_URL = 'https://droughtmonitor.unl.edu/About/AbouttheData/DroughtClassification.aspx';
export const droughtReferences = [
  { code:'None', name:'Normal or wet', percentile:'>30%', spi:'≥ −0.49', color:'#538b43' },
  { code:'D0', name:'Abnormally dry', percentile:'>20–30%', spi:'−0.79 to −0.50', color:'#a78316' },
  { code:'D1', name:'Moderate drought', percentile:'>10–20%', spi:'−1.29 to −0.80', color:'#ba741f' },
  { code:'D2', name:'Severe drought', percentile:'>5–10%', spi:'−1.59 to −1.30', color:'#c45b27' },
  { code:'D3', name:'Extreme drought', percentile:'>2–5%', spi:'−1.99 to −1.60', color:'#b93d35' },
  { code:'D4', name:'Exceptional drought', percentile:'0–2%', spi:'≤ −2.00', color:'#8c2947' },
];

export function percentileCondition(percentile) {
  if (!isNumber(percentile) || percentile < 0 || percentile > 100) return null;
  return droughtReferences[percentile <= 2 ? 5 : percentile <= 5 ? 4 : percentile <= 10 ? 3 : percentile <= 20 ? 2 : percentile <= 30 ? 1 : 0];
}

export function sortedRainfallEntries(historical) {
  const daily = historical?.comparison?.comparison_basis === 'mean_available_daily_rainfall';
  const entries = (historical?.windows || []).map(window => ({ label:String(window.year), value:daily ? window.analysis_mean_mm_per_day : window.rainfall_mm, current:false }));
  const current = daily ? historical?.comparison?.analysis_mean_mm_per_day : historical?.comparison?.observed_rainfall_mm;
  // Missing baseline years are excluded explicitly, never converted into zero.
  if (isNumber(current)) entries.push({ label:'Current', value:current, current:true });
  return entries.filter(entry => isNumber(entry.value)).sort((a,b) => a.value - b.value || Number(b.current) - Number(a.current) || a.label.localeCompare(b.label));
}

export function stationBaselineRows(report) {
  const names = new Map((report?.stations?.stations || []).map(row => [row.station.code,row.station.name]));
  return (report?.drought?.stations || []).map(station => {
    const comparison = station.historical_comparison;
    const observed = comparison?.analysis_mean_mm_per_day;
    const baseline = comparison?.historical_mean_mm_per_day;
    const comparable = isNumber(observed) && isNumber(baseline) && baseline > 0 && comparison.historical_windows >= 2;
    return { code:station.station_code, name:names.get(station.station_code) || station.station_code,
      observed, baseline, change:comparable ? (observed / baseline - 1) * 100 : null,
      below:comparable ? observed < baseline : null, comparison };
  }).sort((a,b) => (a.change ?? Infinity) - (b.change ?? Infinity) || a.name.localeCompare(b.name));
}

export function assessmentStationOptions(catalog, codes) {
  const network = new Set(codes);
  return catalog.filter(station => network.has(station.code) && !station.analysis_excluded);
}

export function dateRangeError({ start, end }, today) {
  if (!start || !end) return 'Choose both a start date and an end date.';
  if (start > end) return 'End date must be on or after start date.';
  if (start < '1900-01-01' || end > today) return 'Choose dates between January 1, 1900 and today in Samoa.';
  if ((Date.parse(end) - Date.parse(start)) / 86400000 >= 366) return 'Choose a range of 366 days or less.';
  return '';
}

export function monthDays(month) {
  const first = new Date(`${month}-01T12:00:00Z`);
  const count = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  return { offset:(first.getUTCDay() + 6) % 7, days:Array.from({length:count},(_,index) => `${month}-${String(index+1).padStart(2,'0')}`) };
}

export function shiftMonth(month, offset) {
  const date = new Date(`${month}-01T12:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() + offset);
  return date.toISOString().slice(0,7);
}
