import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

function AgentChart({ chart }) {
  const container = useRef(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let disposed = false, plotly;
    const element = container.current;
    setError('');
    import('plotly.js-dist-min').then(async module => {
      if (disposed) return;
      plotly = module.default;
      await plotly.react(element, structuredClone(chart.figure.data),
        { ...structuredClone(chart.figure.layout || {}), autosize: true, width: undefined, height: 360 },
        { responsive: true, displaylogo: false });
      if (disposed) plotly.purge(element);
    }).catch(() => { if (!disposed) setError('This chart could not be displayed.'); });
    return () => { disposed = true; if (plotly) plotly.purge(element); };
  }, [chart]);
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(chart.figure, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a'); link.href = url; link.download = 'agent-chart.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <figure className="agent-chart"><figcaption>{chart.title}</figcaption>
    <div ref={container} className="agent-plot" role="img" aria-label={chart.title} />
    {error && <p role="status">{error}</p>}
    <button type="button" className="text-button" onClick={download}>Download chart data</button>
  </figure>;
}

export default function AgentAnswer({ message }) {
  return <div className="agent-answer"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml
    components={{ a: ({ node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
      img: () => null }}>{message.content}</ReactMarkdown>
    {(message.visualizations || []).map((chart, i) => <AgentChart key={i} chart={chart} />)}
  </div>;
}
