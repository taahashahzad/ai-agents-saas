import { BrandMark } from '../../components/landing/LandingIcons';
import useDrawer from '../../hooks/useDrawer';
﻿import { useState } from 'react';
import { Link, NavLink, Outlet, useOutletContext } from 'react-router-dom';
import './admin.css';

const links = [
  ['', 'Overview', 'grid'], ['businesses', 'Businesses', 'building'],
  ['usage', 'AI Usage & Costs', 'usage'], ['rag', 'RAG Analytics', 'layers'],
  ['agents', 'Agent Analytics', 'agent'], ['requests', 'Request Logs', 'list'],
  ['performance', 'Performance', 'activity'], ['errors', 'Errors & Alerts', 'warning'],
  ['settings', 'Platform Settings', 'settings'],
];

const icons = {
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  building: 'M4 21V7h7v14m0 0V3h9v18M2 21h20M7 10v2m0 3v2m8-11h2m-2 4h2m-2 4h2',
  usage: 'M3 21h18M6 16v-4m6 4V8m6 8V3',
  layers: 'm12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5',
  agent: 'M12 3v3m-6 1h12a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Zm2 5h.01m8 0h.01M9 16h6',
  list: 'M6 5h15M6 12h15M6 19h15M3 5h.01M3 12h.01M3 19h.01',
  activity: 'M2 12h5l3-7 4 14 3-7h5',
  warning: 'M12 3 2 21h20L12 3Zm0 6v5m0 3h.01',
  settings: 'M4 6h16M4 12h16M4 18h16M8 4v4m8 2v4m-5 2v4',
  calendar: 'M4 6h16v15H4zM7 3v5m10-5v5M4 11h16',
  menu: 'M4 6h16M4 12h16M4 18h16',
};

export function AdminIcon({ name, size = 18 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[name]} /></svg>;
}

function utcDate(date) {
  return date.toISOString().slice(0, 10);
}

function rangeFor(days) {
  const end = new Date();
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - days + 1);
  return { start: utcDate(start), end: utcDate(end) };
}

export function useAdminWindow() {
  return useOutletContext();
}

export default function AdminLayout() {
  const [range, setRange] = useState(() => rangeFor(7));
  const [preset, setPreset] = useState('7');
  const [draft, setDraft] = useState(range);
  const [open, setOpen] = useState(false);
  const drawer = useDrawer('(max-width: 57rem)', open, () => setOpen(false));

  function choosePreset(event) {
    const value = event.target.value;
    setPreset(value);
    if (value === 'custom') setDraft(range);
    else setRange(rangeFor(Number(value)));
  }

  function applyRange(event) {
    event.preventDefault();
    setRange(draft);
  }

  return (
    <div className="admin-shell">
      <a href="#platform-main" className="admin-skip">Skip to content</a>
      <aside ref={drawer} tabIndex={-1} aria-label="Platform navigation" className={open ? 'admin-sidebar admin-sidebar-open' : 'admin-sidebar'}>
        <Link className="admin-brand" to="/admin" onClick={() => setOpen(false)}>
          <span><BrandMark /></span>
          <div><strong>Agentify</strong><small>Platform administration</small></div>
        </Link>
        <button type="button" className="admin-mobile-menu" onClick={() => setOpen(false)}>Close navigation</button>
        <nav aria-label="Platform navigation">
          {links.map(([path, label, icon]) => (
            <NavLink key={path} end={!path} to={path ? '/admin/' + path : '/admin'} onClick={() => setOpen(false)}>
              <AdminIcon name={icon} /> {label}
            </NavLink>
          ))}
        </nav>
        <Link className="admin-back" to="/">Back to business dashboard</Link>
      </aside>
      <div className="admin-body">
        <header className="admin-topbar">
          <button className="admin-mobile-menu admin-control" aria-expanded={open} aria-label="Toggle platform navigation"
            onClick={() => setOpen(!open)}><AdminIcon name="menu" /></button>
          <span className="admin-top-label">System Admin</span>
          <form onSubmit={applyRange} className="admin-date-controls">
            <label className="admin-date-preset">
              <AdminIcon name="calendar" size={17} />
              <span className="sr-only">Reporting date range</span>
              <select className="admin-control" value={preset} onChange={choosePreset}>
                <option value="1">Today</option><option value="7">Last 7 days</option>
                <option value="30">Last 30 days</option><option value="90">Last 90 days</option>
                <option value="custom">Custom range</option>
              </select>
            </label>
            {preset === 'custom' && (
              <>
                <label><span className="sr-only">Start date</span><input className="admin-control" type="date" required
                  value={draft.start} max={draft.end || utcDate(new Date())}
                  onChange={(event) => setDraft({ ...draft, start: event.target.value })} /></label>
                <label><span className="sr-only">End date</span><input className="admin-control" type="date" required
                  value={draft.end} min={draft.start} max={utcDate(new Date())}
                  onChange={(event) => setDraft({ ...draft, end: event.target.value })} /></label>
                <button className="admin-control admin-primary" type="submit">Apply</button>
              </>
            )}
            <span className="admin-timezone" title="All dashboard ranges use Coordinated Universal Time">UTC</span>
          </form>
        </header>
        <main id="platform-main" tabIndex={-1} className="admin-content"><Outlet context={range} /></main>
      </div>
    </div>
  );
}
