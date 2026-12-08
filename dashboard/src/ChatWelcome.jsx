import React from 'react';
import PipMascot from './PipMascot.jsx';
const Icon = ({name}) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;
const starters = [
  { icon: 'drop', color: 'blue', label: 'Drought assessment', detail: 'Start with the island, then explore each station.', prompt: 'Analyze drought conditions island-wide, then compare active stations using SPI-3, SPI-6, SPI-12, rainfall percentiles, and dry spells. Explain the data coverage.' },
  { icon: 'trend', color: 'teal', label: 'Compare stations', detail: 'Find patterns across our monitoring network.', prompt: 'Compare rainfall across active stations for the last 30 completed days. Which areas need attention, and how complete are the observations?' },
  { icon: 'sun', color: 'amber', label: 'Drought history', detail: 'Put today’s conditions into perspective.', prompt: 'When was the last major drought in American Samoa? Find research and historical reports, and cite your sources.' },
  { icon: 'humidity', color: 'purple', label: 'Other variables', detail: 'Explore soil moisture, temperature, and more.', prompt: 'Explore soil moisture and temperature at our active stations. Describe recent patterns and suggest useful visualizations.' },
];

export default function ChatWelcome({onPrompt, onExplorer}) {
  return <div className="chat-welcome"><div className="pip-introduction"><PipMascot /><div><span>Meet Pip</span><small>Your environmental AI analyst</small></div></div><h1>Turn observations<br />into <em>insight.</em></h1><p className="welcome-description">Explore the patterns behind rainfall, stations, and drought.<br className="desktop-break" /> Ask a question. Follow the data.</p><div className="starter-heading">Where would you like to start?<span>Choose a question to make it your own</span></div><div className="starter-grid" aria-label="Example questions">{starters.map(s => <button className={`starter-card starter-${s.color}`} key={s.label} onClick={() => { onPrompt(s.prompt); }}><span className={`starter-icon ${s.color}`}><Icon name={s.icon} /></span><span className="starter-copy"><strong>{s.label}</strong><span>{s.detail}</span></span><span className="starter-add"><Icon name="arrow" /></span></button>)}</div><button className="analyst-explorer-link" onClick={onExplorer}><Icon name="stations" />Prefer to browse the records?<strong>Open Data Explorer<Icon name="arrow" /></strong></button></div>;
}
