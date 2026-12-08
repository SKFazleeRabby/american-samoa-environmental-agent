import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import AgentEvidence from './AgentEvidence.jsx';

function AgentChart({ chart }) {
  const container = useRef(null);
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let disposed = false, plotly;
    const element = container.current;
    setError('');
    setReady(false);
    const render = () => import('plotly.js-dist-min').then(async module => {
      if (disposed) return;
      plotly = module.default;
      await plotly.react(element, structuredClone(chart.figure.data),
        { ...structuredClone(chart.figure.layout || {}), autosize: true, width: undefined, height: 360 },
        { responsive: true, displaylogo: false });
      if (disposed) plotly.purge(element);
      else setReady(true);
    }).catch(() => { if (!disposed) setError('This chart could not be displayed.'); });
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { observer.disconnect(); render(); }
    }, {rootMargin:'200px'});
    observer.observe(element);
    return () => { disposed = true; observer.disconnect(); if (plotly) plotly.purge(element); };
  }, [chart]);
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(chart.figure, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a'); link.href = url; link.download = 'agent-chart.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <figure className="agent-chart"><figcaption>{chart.title}</figcaption>
    <div className="agent-chart-surface"><div ref={container} className="agent-plot" role="img" aria-label={chart.title} />
      {!ready && !error && <div className="chart-loading" role="status"><span className="chart-skeleton" />Preparing chart…</div>}</div>
    {error && <p role="status">{error}</p>}
    <button type="button" className="text-button" onClick={download}>Download chart data</button>
  </figure>;
}

export default function AgentAnswer({ message, showEvidence = true }) {
  return <div className="agent-answer"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml
    components={{ a: ({ node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
      img: () => null }}>{message.content}</ReactMarkdown>
    {(message.visualizations || []).map((chart, i) => <AgentChart key={i} chart={chart} />)}
    {showEvidence && <AgentEvidence items={message.evidence} />}
  </div>;
}
