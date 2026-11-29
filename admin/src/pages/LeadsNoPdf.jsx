import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { apiFetch } from '../api';

/* Leads that have no PDF yet. "Add lead (no PDF)" saves name, phone, hot / warm / cold and the date to call back
   into the "Leads" tab of your Google Sheet. Quotes that already have hot / warm / cold / dead are copied to the
   same tab automatically (and "Copy existing quotes to Leads sheet" does it for the old ones). */

const LEAD = ['hot', 'warm', 'cold', 'dead'];
const LEAD_COLOR = { hot: '#c62828', warm: '#c26a1b', cold: '#2c6e9b', dead: '#6b7686' };
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const inDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return ymd(d); };
const QUICK = [['Today', 0], ['Tomorrow', 1], ['+3 days', 3], ['+7 days', 7]];
const isDue = (r) => !!r.follow_up_date && r.follow_up_date <= ymd(new Date()) && r.lead_status !== 'dead';
const byDate = (a, b) => (a.follow_up_date || '9999') < (b.follow_up_date || '9999') ? -1 : (a.follow_up_date || '9999') > (b.follow_up_date || '9999') ? 1 : 0;

export default function LeadsNoPdf({ quotes, onUnauthorized }) {
  const [leads, setLeads]   = useState(null);
  const [open, setOpen]     = useState(false);      // the add form
  const [list, setList]     = useState(false);      // the list of leads still waiting for a PDF
  const [form, setForm]     = useState({ name: '', phone: '', notes: '', lead_status: 'hot', follow_up_date: inDays(1) });
  const [busy, setBusy]     = useState(false);
  const [msg, setMsg]       = useState('');
  const [error, setError]   = useState('');
  const [syncing, setSyncing] = useState('');

  const call = useCallback(async (path, opts) => {
    const res = await apiFetch(path, opts);
    if (res.status === 401) { onUnauthorized && onUnauthorized(); throw new Error('Please log in again.'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || 'Could not reach the sheet.');
    return data;
  }, [onUnauthorized]);

  const load = useCallback(async () => {
    try { setLeads((await call('/api/admin/payments/leads')).rows || []); }
    catch (e) { setError(e.message); setLeads((l) => l || []); }
  }, [call]);
  useEffect(() => { load(); }, [load]);

  const waiting = useMemo(() => (leads || []).filter((r) => !r.pdf_sent).sort(byDate), [leads]);
  const dueCount = waiting.filter(isDue).length;
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const add = async () => {
    setBusy(true); setError(''); setMsg('');
    try {
      const data = await call('/api/admin/payments/leads', { method: 'POST', body: JSON.stringify(form) });
      setMsg(`${data.updated ? 'Updated' : 'Saved'} ${form.name.trim()} in the Leads sheet (${form.lead_status}${form.follow_up_date ? ', follow up ' + form.follow_up_date : ''}).`);
      setForm({ name: '', phone: '', notes: '', lead_status: 'hot', follow_up_date: inDays(1) });
      setOpen(false); setList(true);
      load();
    } catch (e) { setError(e.message); }
    setBusy(false);
  };

  const change = async (r, patch) => {
    setLeads((prev) => prev.map((x) => (x.id === r.id ? { ...x, ...patch } : x)));
    setError('');
    try { await call('/api/admin/payments/leads', { method: 'POST', body: JSON.stringify({ id: r.id, ...patch }) }); }
    catch (e) { setError(e.message); load(); }
  };

  const remove = async (r) => {
    if (!window.confirm(`Remove ${r.name} from the Leads sheet?`)) return;
    setError('');
    try { await call('/api/admin/payments/leads/delete', { method: 'POST', body: JSON.stringify({ id: r.id }) }); setLeads((p) => p.filter((x) => x.id !== r.id)); }
    catch (e) { setError(e.message); }
  };

  /* Old quotes that already have a status / date: send them to the Leads tab a few at a time. */
  const syncOld = async () => {
    const items = (quotes || []).filter((r) => r.lead_status || r.follow_up_date)
      .map((r) => ({ name: r.name, quote_no: r.quote_no, lead_status: r.lead_status || '', follow_up_date: r.follow_up_date || '' }));
    if (!items.length) { setMsg('No quotes have a hot / warm / cold / dead status yet.'); return; }
    setError(''); setMsg('');
    let added = 0, updated = 0, problems = [];
    try {
      for (let i = 0; i < items.length; i += 10) {
        setSyncing(`Copying ${Math.min(i + 10, items.length)} of ${items.length}…`);
        const d = await call('/api/admin/payments/leads/sync', { method: 'POST', body: JSON.stringify({ items: items.slice(i, i + 10) }) });
        added += d.added; updated += d.updated; problems = problems.concat(d.errors || []);
      }
      setMsg(`Leads sheet is up to date: ${added} added, ${updated} updated.`);
      if (problems.length) setError(problems.slice(0, 3).join(' · '));
      load();
    } catch (e) { setError(`${e.message} (${added + updated} copied before it stopped; tap again to continue.)`); }
    setSyncing('');
  };

  return (
    <div style={S.box}>
      <div style={S.row}>
        <button type="button" style={S.add} onClick={() => { setOpen((v) => !v); setMsg(''); }} aria-expanded={open}>
          {open ? 'Close' : '+ Add lead (no PDF)'}
        </button>
        <button type="button" style={S.ghost} onClick={() => setList((v) => !v)} aria-expanded={list}>
          PDF pending{leads ? ` (${waiting.length})` : ''}{dueCount ? ` · ${dueCount} due` : ''}
        </button>
      </div>

      {open && (
        <div style={S.form}>
          <label style={S.label} htmlFor="nl-name">Name</label>
          <input id="nl-name" style={S.input} value={form.name} autoFocus onChange={(e) => set('name', e.target.value)} placeholder="Client name" />
          <label style={S.label} htmlFor="nl-phone">Phone / WhatsApp</label>
          <input id="nl-phone" style={S.input} type="tel" inputMode="tel" value={form.phone} onChange={(e) => set('phone', e.target.value)} placeholder="+91 …" />
          <label style={S.label} htmlFor="nl-notes">What they want</label>
          <input id="nl-notes" style={S.input} value={form.notes} onChange={(e) => set('notes', e.target.value)} placeholder="e.g. Gulmarg + Pahalgam, 4 pax, 12–16 Dec" />
          <div style={S.two}>
            <div>
              <label style={S.label} htmlFor="nl-status">Lead</label>
              <select id="nl-status" style={{ ...S.input, fontWeight: 700, textTransform: 'capitalize', color: LEAD_COLOR[form.lead_status] }}
                value={form.lead_status} onChange={(e) => set('lead_status', e.target.value)}>
                {LEAD.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
            <div>
              <label style={S.label} htmlFor="nl-date">Follow up on</label>
              <input id="nl-date" style={S.input} type="date" value={form.follow_up_date} onChange={(e) => set('follow_up_date', e.target.value)} />
            </div>
          </div>
          <div style={S.quick}>
            {QUICK.map(([label, n]) => <button key={label} type="button" style={S.mini} onClick={() => set('follow_up_date', inDays(n))}>{label}</button>)}
          </div>
          <button type="button" style={S.save} disabled={busy || !form.name.trim()} onClick={add}>{busy ? 'Saving…' : 'Save lead to sheet'}</button>
        </div>
      )}

      {msg && <div style={S.ok}>{msg}</div>}
      {error && <div style={S.err} role="alert">{error}</div>}

      {list && (
        <div>
          {leads === null && <div style={S.empty}>Reading the Leads sheet…</div>}
          {leads && !waiting.length && <div style={S.empty}>No leads waiting for a PDF.</div>}
          {waiting.map((r) => (
            <div key={r.id} style={{ ...S.card, ...(isDue(r) ? S.due : {}) }}>
              <div style={S.top}>
                <div style={{ minWidth: 0 }}>
                  <b style={S.name}>{r.name}</b>
                  {r.phone && <a href={`tel:${r.phone.replace(/[^\d+]/g, '')}`} style={S.phone}>{r.phone}</a>}
                </div>
                <button type="button" style={S.x} onClick={() => remove(r)} aria-label={`Remove ${r.name}`}>Remove</button>
              </div>
              {r.notes && <small style={S.notes}>{r.notes}</small>}
              <div style={S.two}>
                <select value={r.lead_status || ''} onChange={(e) => change(r, { lead_status: e.target.value })} aria-label={`Lead status for ${r.name}`}
                  style={{ ...S.input, fontWeight: 700, textTransform: 'capitalize', ...(r.lead_status ? { borderColor: LEAD_COLOR[r.lead_status], color: LEAD_COLOR[r.lead_status] } : {}) }}>
                  <option value="">Not set</option>
                  {LEAD.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
                <input type="date" style={S.input} value={r.follow_up_date || ''} onChange={(e) => change(r, { follow_up_date: e.target.value })} aria-label={`Follow-up date for ${r.name}`} />
              </div>
              <div style={S.quick}>
                {isDue(r) && <b style={S.dueTag}>{r.follow_up_date === ymd(new Date()) ? 'CALL TODAY' : 'OVERDUE'}</b>}
                {QUICK.map(([label, n]) => <button key={label} type="button" style={S.mini} onClick={() => change(r, { follow_up_date: inDays(n) })}>{label}</button>)}
              </div>
            </div>
          ))}
        </div>
      )}

      <button type="button" style={S.sync} disabled={!!syncing} onClick={syncOld}
        title="Sends every quote that has hot / warm / cold / dead to the Leads tab. Safe to repeat.">
        {syncing || 'Copy existing quotes with a lead status to Leads sheet'}
      </button>
    </div>
  );
}

const INK = '#1e3a4f', MUTED = '#5a6578', LINE = '#dde3ea', GOLD = '#b8956b';
const S = {
  box: { marginBottom: 10 },
  row: { display: 'flex', gap: 6, marginBottom: 8, flexWrap: 'wrap' },
  add: { flex: '1 1 auto', font: 'inherit', fontWeight: 700, borderRadius: 9, padding: '6px 14px', minHeight: 42, cursor: 'pointer', background: '#c62828', border: '1px solid #c62828', color: '#fff' },
  ghost: { flex: '1 1 auto', font: 'inherit', fontWeight: 600, borderRadius: 9, padding: '6px 14px', minHeight: 42, cursor: 'pointer', background: '#fff', border: `1px solid ${LINE}`, color: INK },
  form: { background: '#fff', border: `1px solid ${LINE}`, borderRadius: 12, padding: 12, marginBottom: 8, color: INK },
  label: { display: 'block', fontSize: 13, fontWeight: 600, margin: '6px 0 4px' },
  input: { width: '100%', boxSizing: 'border-box', font: 'inherit', fontSize: 16, color: INK, background: '#fff', border: `1px solid ${LINE}`, borderRadius: 8, padding: '6px 10px', minHeight: 42 },
  two: { display: 'grid', gridTemplateColumns: '1fr 1.3fr', gap: 8, marginTop: 4 },
  quick: { display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', margin: '8px 0 4px' },
  mini: { font: 'inherit', fontSize: 13, fontWeight: 600, padding: '4px 10px', minHeight: 32, borderRadius: 99, border: `1px solid ${LINE}`, background: '#fff', color: INK, cursor: 'pointer' },
  save: { width: '100%', font: 'inherit', fontWeight: 700, borderRadius: 9, padding: '6px 14px', minHeight: 44, marginTop: 8, cursor: 'pointer', background: GOLD, border: `1px solid ${GOLD}`, color: '#fff' },
  card: { background: '#fff', border: `1px solid ${LINE}`, borderRadius: 12, padding: 12, marginBottom: 8, color: INK },
  due: { borderColor: '#c62828', background: '#fdf0ef' },
  dueTag: { color: '#c62828', fontSize: 12, letterSpacing: '.04em' },
  top: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 },
  name: { display: 'block', fontFamily: 'Georgia, serif', fontSize: '1rem', overflowWrap: 'anywhere' },
  phone: { display: 'block', color: '#2c6e9b', fontSize: 13, marginTop: 1 },
  notes: { display: 'block', color: MUTED, fontSize: 12.5, margin: '4px 0' },
  x: { font: 'inherit', fontSize: 12, border: 0, background: 'transparent', color: MUTED, textDecoration: 'underline', cursor: 'pointer', minHeight: 32 },
  sync: { width: '100%', font: 'inherit', fontSize: 13, fontWeight: 600, borderRadius: 9, padding: '4px 12px', minHeight: 36, cursor: 'pointer', background: '#fff', border: `1px dashed ${LINE}`, color: MUTED },
  ok: { color: '#14703b', fontSize: 13, fontWeight: 600, margin: '0 0 8px' },
  err: { background: '#fee4e2', color: '#b42318', borderRadius: 8, padding: '10px 12px', marginBottom: 8, fontSize: 13 },
  empty: { textAlign: 'center', color: MUTED, padding: '12px 0' },
};
