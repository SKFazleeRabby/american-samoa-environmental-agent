import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { droughtReferences, USDM_URL } from './dashboardPresentation.js';

export default function InfoTip({ label, children }) {
  const id = useId(), anchor = useRef(null), panel = useRef(null), timer = useRef(null);
  const [open,setOpen] = useState(false), [position,setPosition] = useState({left:16,top:16});
  const show = () => { clearTimeout(timer.current); setOpen(true); };
  const leave = () => { clearTimeout(timer.current); timer.current = setTimeout(() => setOpen(false),180); };
  useLayoutEffect(() => {
    if (!open) return;
    const button = anchor.current.getBoundingClientRect(), box = panel.current.getBoundingClientRect();
    const left = Math.max(12,Math.min(button.right - box.width,window.innerWidth - box.width - 12));
    const top = button.bottom + box.height + 10 <= window.innerHeight ? button.bottom + 8 : Math.max(12,button.top - box.height - 8);
    setPosition({left,top});
  },[open]);
  useEffect(() => {
    if (!open) return;
    const outside = event => { if (!anchor.current?.contains(event.target) && !panel.current?.contains(event.target)) setOpen(false); };
    const escape = event => { if (event.key === 'Escape') { setOpen(false); event.stopPropagation(); } };
    document.addEventListener('pointerdown',outside); document.addEventListener('keydown',escape,true);
    return () => { document.removeEventListener('pointerdown',outside); document.removeEventListener('keydown',escape,true); };
  },[open]);
  useEffect(() => () => clearTimeout(timer.current),[]);
  return <span className="info-tip-anchor" onMouseEnter={show} onMouseLeave={leave}>
    <button ref={anchor} type="button" className="info-tip-button" aria-label={label} aria-describedby={open ? id : undefined} aria-expanded={open} onFocus={show} onBlur={leave} onClick={() => { clearTimeout(timer.current); setOpen(true); }}><svg aria-hidden="true"><use href="#info" /></svg></button>
    {open && createPortal(<div ref={panel} id={id} role="tooltip" className="dashboard-tooltip" style={position} onMouseEnter={show} onMouseLeave={leave} onFocus={show} onBlur={leave}><strong className="tooltip-title">{label}</strong>{children}</div>,document.body)}
  </span>;
}

export function DroughtReferenceTip({ method }) {
  return <InfoTip label={`USDM ${method === 'spi' ? 'SPI' : 'percentile'} reference`}><table className="reference-table"><thead><tr><th>Category</th><th>Condition</th><th>{method === 'spi' ? 'SPI' : 'Percentile'}</th></tr></thead><tbody>{droughtReferences.map(row => <tr key={row.code}><th>{row.code === 'None' ? 'None' : row.code}</th><td>{row.name}</td><td>{row[method]}</td></tr>)}</tbody></table><p>USDM indicator reference ranges. This dashboard shows provisional indicator equivalents; official USDM assessments combine multiple indicators and local evidence.</p><a href={USDM_URL} target="_blank" rel="noreferrer">U.S. Drought Monitor classification reference</a></InfoTip>;
}
