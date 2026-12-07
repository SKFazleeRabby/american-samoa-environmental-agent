import { useEffect, useState } from 'react';
import { loadCatalog, loadCurrentConditions, loadReport } from './api.js';

export function useDashboard({ dates, selected, revision }) {
  const [report, setReport] = useState(null);
  const [preview, setPreview] = useState(null);
  const [catalog, setCatalog] = useState([]);
  const [assessmentCodes, setAssessmentCodes] = useState([]);
  const [error, setError] = useState('');
  const [catalogError, setCatalogError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    loadCatalog({ signal: controller.signal }).then(rows => {
      if (current) { setCatalog(rows); setCatalogError(''); }
    }).catch(e => { if (current && e.name !== 'AbortError') setCatalogError(e.message); });
    return () => { current = false; controller.abort(); };
  }, [revision]);

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setLoading(true); setReport(null); setPreview(null); setError('');
    // Coalesce rapid filter changes and avoid a duplicate StrictMode development request.
    const timer = setTimeout(() => {
      // Show current measurements while historical panels finish. The full
      // report remains authoritative, including for exports and errors.
      loadCurrentConditions({ dates, selected }, { signal: controller.signal })
        .then(data => { if (current) { setPreview(data); if (selected === null) setAssessmentCodes(data.metadata.station_codes); } })
        .catch(() => {}); // Older servers can still supply the complete report.
      loadReport({ dates, selected }, { signal: controller.signal }).then(data => {
        if (current) { setReport(data); if (selected === null) setAssessmentCodes(data.metadata.station_codes); }
      }).catch(e => { if (current && e.name !== 'AbortError') setError(e.message); })
        .finally(() => { if (current) setLoading(false); });
    }, 180);
    return () => { current = false; clearTimeout(timer); controller.abort(); };
  }, [dates.start, dates.end, selected, revision]);

  return { report, preview, catalog, assessmentCodes, loading, error, catalogError };
}
