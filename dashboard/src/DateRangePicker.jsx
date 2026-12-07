import React, { useRef, useState } from 'react';
import { dateLabel, localToday } from './data.js';
import { dateRangeError, monthDays, shiftMonth } from './dashboardPresentation.js';

const monthNames = Array.from({length:12},(_,index) => new Intl.DateTimeFormat('en-US',{month:'long',timeZone:'UTC'}).format(new Date(Date.UTC(2024,index,1))));
const fullDate = date => new Intl.DateTimeFormat('en-US',{dateStyle:'full',timeZone:'UTC'}).format(new Date(`${date}T12:00:00Z`));

function CalendarMonth({ side, month, setMonth, draft, choose, today }) {
  const { offset,days } = monthDays(month), grid = useRef(null);
  const [focused,setFocused] = useState(null);
  const year = Number(month.slice(0,4)), selected = draft[side];
  function move(event,date) {
    const delta = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7}[event.key];
    if (!delta) return;
    event.preventDefault();
    const next = new Date(`${date}T12:00:00Z`); next.setUTCDate(next.getUTCDate()+delta);
    const iso = next.toISOString().slice(0,10);
    if (iso < '1900-01-01' || iso > today) return;
    setFocused(iso); if (!iso.startsWith(month)) setMonth(iso.slice(0,7));
    requestAnimationFrame(() => grid.current?.querySelector(`[data-date="${iso}"]`)?.focus());
  }
  const focusDate = focused?.startsWith(month) ? focused : selected?.startsWith(month) ? selected : days.find(day => day <= today);
  return <section className="range-calendar" aria-label={`${side === 'start' ? 'Start' : 'End'} date calendar`}>
    <div className="calendar-month-controls"><button type="button" className="icon-button" aria-label={`Previous month for ${side} date`} disabled={month <= '1900-01'} onClick={() => setMonth(shiftMonth(month,-1))}><svg className="previous-chevron"><use href="#chevron" /></svg></button><div><label><span className="sr-only">Month for {side} date</span><select value={month.slice(5)} onChange={event => setMonth(`${year}-${event.target.value}`)}>{monthNames.map((name,index) => <option key={name} value={String(index+1).padStart(2,'0')}>{name}</option>)}</select></label><label><span className="sr-only">Year for {side} date</span><select value={year} onChange={event => setMonth(`${event.target.value}-${month.slice(5)}`)}>{Array.from({length:Number(today.slice(0,4))-1899},(_,index) => 1900+index).map(value => <option key={value}>{value}</option>)}</select></label></div><button type="button" className="icon-button" aria-label={`Next month for ${side} date`} disabled={month >= today.slice(0,7)} onClick={() => setMonth(shiftMonth(month,1))}><svg className="next-chevron"><use href="#chevron" /></svg></button></div>
    <div className="calendar-weekdays" aria-hidden="true">{['M','T','W','T','F','S','S'].map((day,index) => <span key={index}>{day}</span>)}</div>
    <div className="calendar-days" ref={grid}>{Array.from({length:offset},(_,index) => <span key={`empty-${index}`} />)}{days.map(date => <button key={date} type="button" data-date={date} aria-label={`${side === 'start' ? 'Start' : 'End'} ${fullDate(date)}`} aria-pressed={date === selected} className={`${date === draft.start || date === draft.end ? 'range-endpoint' : ''} ${draft.start && draft.end && date > draft.start && date < draft.end ? 'in-range' : ''}`} disabled={date > today} tabIndex={date === focusDate ? 0 : -1} onFocus={() => setFocused(date)} onKeyDown={event => move(event,date)} onClick={() => choose(side,date)}>{Number(date.slice(-2))}</button>)}</div>
  </section>;
}

export default function DateRangePicker({ value,onChange,idPrefix = '',disabled = false,maxDate }) {
  const prefix = idPrefix ? `${idPrefix}-` : '';
  const dialog = useRef(null), [draft,setDraft] = useState(value), [startMonth,setStartMonth] = useState(value.start.slice(0,7)), [endMonth,setEndMonth] = useState(value.end.slice(0,7)), [error,setError] = useState('');
  const today = maxDate || localToday();
  function open() { setDraft(value); setStartMonth(value.start.slice(0,7)); setEndMonth(value.end.slice(0,7)); setError(''); dialog.current.showModal(); }
  function choose(side,date) { setError(''); setDraft(previous => side === 'start' ? {start:date,end:previous.end && date <= previous.end ? previous.end : ''} : {start:previous.start && date >= previous.start ? previous.start : '',end:date}); }
  function apply() { const message = dateRangeError(draft,today); if (message) return setError(message); onChange(draft); dialog.current.close(); }
  return <><button className="control" id={`${prefix}date-button`} onClick={open} disabled={disabled} aria-haspopup="dialog"><svg aria-hidden="true"><use href="#calendar" /></svg><span id={`${prefix}date-label`}>{dateLabel(value.start)} – {dateLabel(value.end)}, {value.end.slice(0,4)}</span><svg aria-hidden="true"><use href="#chevron" /></svg></button>
    <dialog ref={dialog} id={`${prefix}date-dialog`} className="range-picker-dialog" aria-labelledby={`${prefix}date-dialog-title`} onClick={event => { if (event.target === dialog.current) { const rect = dialog.current.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.current.close(); } }}>
      <div className="range-picker-heading"><div><h2 id={`${prefix}date-dialog-title`}>Choose your reporting dates</h2><p>Select a start date on the left and an end date on the right.</p></div><button type="button" className="icon-button" aria-label="Close date picker" onClick={() => dialog.current.close()}><svg><use href="#close" /></svg></button></div>
      <div className="range-date-labels"><div><span>START DATE</span><strong>{draft.start ? dateLabel(draft.start) + ', ' + draft.start.slice(0,4) : 'Choose a start date'}</strong></div><div><span>END DATE</span><strong>{draft.end ? dateLabel(draft.end) + ', ' + draft.end.slice(0,4) : 'Choose an end date'}</strong></div></div>
      <div className="range-calendars"><CalendarMonth side="start" month={startMonth} setMonth={setStartMonth} draft={draft} choose={choose} today={today} /><CalendarMonth side="end" month={endMonth} setMonth={setEndMonth} draft={draft} choose={choose} today={today} /></div>
      <p className="range-date-error" role="alert">{error}</p><div className="range-picker-footer"><p>Up to 366 days · Samoa local dates</p><div><button type="button" className="control" onClick={() => dialog.current.close()}>Cancel</button><button type="button" className="primary-button" onClick={apply}>Apply dates</button></div></div>
    </dialog>
  </>;
}
