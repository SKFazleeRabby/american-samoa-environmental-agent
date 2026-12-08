import React from 'react';

export default function PageLoading({label = 'Preparing your chat', compact = false}) {
  return <div className={`page-loading ${compact ? 'compact' : ''}`} role="status" aria-live="polite" aria-busy="true">
    <span className="loading-caption"><svg aria-hidden="true"><use href="#pip" /></svg>{label}</span>
    <div className="loading-skeleton" aria-hidden="true"><span /><span /><span /><div><span /><span /></div></div>
  </div>;
}
