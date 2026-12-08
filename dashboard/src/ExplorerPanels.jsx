import React from 'react';
import { dateLabel, number } from './data.js';
import InfoTip from './InfoTip.jsx';
import ExplorerComposer from './ExplorerComposer.jsx';

const Icon = ({name}) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;
export const explorerExamples = [
  {icon:'chart',label:'Weekly rainfall at each station',question:'Compare rainfall this week'},
  {icon:'thermometer',label:'Compare temperatures',question:'Compare temperature this week'},
  {icon:'humidity',label:'Temperature vs. humidity',question:'Show the relationship between temperature and humidity'},
  {icon:'warning',label:'Check reporting coverage',question:'Which stations have incomplete reporting coverage this week?'},
];

export function ExplorerTopBar() {
  return <header className="ex-reference-header"><div><Icon name="pin" /><span>American Samoa</span><small>Station observation workspace</small></div><InfoTip label="About Data Explorer"><p>Explore database observations, inspect charts and tables, and download complete query results. Open AI Analyst for drought assessment and research.</p></InfoTip></header>;
}

export function WeeklyGlance({overview}) {
  const summaries = Object.fromEntries((overview?.summaries || []).map(row=>[row.variable_code,row]));
  const active = overview?.stations.filter(station=>station.status === 'active') || [];
  const cards = [
    {code:'precipitation',label:'Station rainfall total',icon:'rain',tone:'rain'},
    {code:'air_temp',label:'Temperature (avg)',icon:'thermometer',tone:'temperature'},
    {code:'relative_humidity',label:'Relative humidity (avg)',icon:'humidity',tone:'humidity'},
    {code:'soil_moisture',label:'Soil moisture (avg)',icon:'soil',tone:'soil'},
  ];
  return <section className="ex-week-glance" aria-label="Selected period at a glance"><div className="ex-week-intro"><Icon name="calendar" /><div><h2>Period at a Glance</h2><p>{overview ? `${dateLabel(overview.start_date)} – ${dateLabel(overview.week_end)}, ${overview.week_end.slice(0,4)}` : 'Loading current week…'}</p><small>Pacific/Pago_Pago{overview?.completed_days ? ` · through ${dateLabel(overview.end_date)}` : ''}</small></div></div>
    {cards.map(card=>{const value=summaries[card.code];return <article className={`ex-week-metric ${card.tone}`} key={card.code}><span className="ex-weather-icon"><Icon name={card.icon} /></span><div><p>{card.label}<InfoTip label={`${card.label} coverage`}><p>{value ? `${number(value.coverage_percent,1)}% record coverage · ${value.observed_days}/${value.expected_days} supported station-days` : 'Selected-period observations are loading.'}</p><p>{card.code === 'precipitation' ? 'Sum of observed rainfall across stations, not island-average rainfall. Partial totals do not estimate missing rainfall.' : 'Mean of available station observations; contributors and coverage can vary.'}</p></InfoTip></p><strong>{value ? number(value.value,1) : '…'} <small>{value?.unit || ''}</small></strong><span>{value ? `${number(value.coverage_percent,0)}% records${value.status === 'partial' ? ' · partial' : ''}` : 'Loading observations'}</span></div></article>;})}
    <article className="ex-week-metric stations"><span className="ex-weather-icon"><Icon name="layers" /></span><div><p>Reporting stations<InfoTip label="Selected-period station reporting"><p>Stations with at least one usable observation in the selected period, out of the active Explorer catalog. Weather and stream stations are included.</p></InfoTip></p><strong>{overview ? overview.reporting_station_codes.length : '…'} <small>/ {overview ? active.length : '—'}</small></strong><span>Reporting / active</span></div></article>
  </section>;
}

export function AskPanel({question,setQuestion,prompt,ask,querying,overview,contextText,panelRef,feedback,docked}) {
  return <section ref={panelRef} className="ex-ask-panel" aria-label="Ask a question" inert={docked || undefined} aria-hidden={docked || undefined}><div className="ex-ask-main"><div className="ex-section-title"><Icon name="chat" /><div><h2>Ask a question</h2><p>Explore observations in natural language. Get summaries, comparisons, and visualizations.</p></div></div><ExplorerComposer question={question} setQuestion={setQuestion} inputRef={prompt} ask={ask} querying={querying} overview={overview} {...feedback} /></div><div className="ex-example-row"><strong>Try an example:</strong>{explorerExamples.map(item=><button key={item.label} className="ex-example-chip" disabled={querying || !overview} onClick={()=>ask(item.question)}><Icon name={item.icon} />{item.label}</button>)}</div><div className="ex-ask-footer"><span>{contextText}</span><a href="#analyst">Drought indices &amp; historical analysis: AI Analyst</a></div></section>;
}
