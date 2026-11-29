import React, { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '../api';
import { HOTEL_KB, groupKey, MEAL_PLANS, VEHICLE_OPTIONS } from './QuotePreview';

/* Edit a quote that was already generated (opened from Accounts > Client payments > Edit quote).
   Change the travel date, hotels, adults, kids, start / end point, cost ... then:
     Save changes        -> overwrites the quote's row in the Google Sheet (same quote number, no duplicate row)
     Download new PDF    -> rebuilds the PDF from the edited itinerary, with the same quote number. */

const POINTS = ['Srinagar Airport', 'Srinagar Railway Station', 'Jammu Airport', 'Jammu Tawi Railway Station', 'Katra Railway Station', 'Pathankot Railway Station'];
const TIERS = ['Budget', 'Mid-Range', 'Luxury'];
const MON = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
const pad = (n) => String(n).padStart(2, '0');
const FLEX = 'Flexible';

/* "2026-12-02" or "02 Dec 2026" -> "2026-12-02"; anything else ("Flexible", "TBD", "") -> "" */
function toYmd(s) {
  const t = String(s || '').trim();
  let m = t.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (m) return `${m[1]}-${pad(m[2])}-${pad(m[3])}`;
  m = t.match(/(\d{1,2})\s+([A-Za-z]{3})[A-Za-z]*\.?,?\s+(\d{4})/);
  if (m && MON[m[2].toLowerCase()]) return `${m[3]}-${pad(MON[m[2].toLowerCase()])}-${pad(m[1])}`;
  return '';
}

const ALL_HOTELS = () => Object.values(HOTEL_KB).flat();

export default function QuoteEditor({ row, onClose, onSaved, onUnauthorized }) {
  const [loading, setLoading] = useState(true);
  const [legacy, setLegacy]   = useState(false);          // true: this quote was made before itineraries were saved
  const [stays, setStays]     = useState([]);             // [{idx, day, overnight, hotel_id, hotel_name}]
  const [f, setF]             = useState(null);           // the form fields
  const [hotels, setHotels]   = useState({});             // idx -> hotel id
  const [base, setBase]       = useState('');             // JSON snapshot of what is saved, to tell if anything changed
  const [busy, setBusy]       = useState('');             // '' | 'save' | 'pdf'
  const [error, setError]     = useState('');
  const [note, setNote]       = useState('');

  const fromServer = (form, stayList) => {
    const next = { ...form, date: toYmd(form.start_date), flexible: !toYmd(form.start_date) };
    const h = {}; stayList.forEach((s) => { h[s.idx] = s.hotel_id || ''; });
    setF(next); setStays(stayList); setHotels(h);
    setBase(JSON.stringify({ f: next, h }));
  };

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await apiFetch(`/api/admin/payments/quote?name=${encodeURIComponent(row.name)}&quote_no=${encodeURIComponent(row.quote_no)}`);
        if (res.status === 401) { onUnauthorized && onUnauthorized(); return; }
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Could not open this quote.');
        if (!live) return;
        if (data.has_itinerary) { setLegacy(false); fromServer(data.form, data.stays || []); }
        else {
          setLegacy(true);
          const d = toYmd(row.travel_date);
          fromServer({ client_email: row.email || '', start_date: d || FLEX, days: 5, adults: 2, kids: 0, cost: Math.round(row.cost || 0),
            budget_tier: 'Mid-Range', vehicle_type: 'Sedan', meal_plan: 'MAP', start_point: POINTS[0], end_point: POINTS[0] }, []);
        }
      } catch (e) { if (live) setError(e.message); }
      if (live) setLoading(false);
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row.name, row.quote_no]);

  const set = (k, v) => { setF((p) => ({ ...p, [k]: v })); setNote(''); };
  const dirty = useMemo(() => !!f && JSON.stringify({ f, h: hotels }) !== base, [f, hotels, base]);

  /* hotels offered for one night: the ones for that place, plus the one already chosen (it may be a custom hotel) */
  const optionsFor = (s) => {
    const list = [...(HOTEL_KB[groupKey(s.overnight)] || [])];
    if (s.hotel_id && !list.some((h) => h.id === s.hotel_id)) list.unshift({ id: s.hotel_id, name: s.hotel_name || s.hotel_id, place: s.overnight });
    return list;
  };

  const save = async () => {
    if (!f) return false;
    setBusy('save'); setError(''); setNote('');
    try {
      const flat = ALL_HOTELS();
      const details = {};
      stays.forEach((s) => {
        const id = hotels[s.idx];
        if (!id) return;
        const h = flat.find((x) => x.id === id);
        details[id] = h ? { name: h.name, place: h.place } : { name: s.hotel_name || id, place: s.overnight };
      });
      const res = await apiFetch('/api/admin/payments/quote', {
        method: 'POST',
        body: JSON.stringify({
          name: row.name, quote_no: row.quote_no, generated_at: row.generated_at || '',
          client_email: f.client_email, start_date: f.flexible || !f.date ? FLEX : f.date, days: f.days,
          adults: f.adults, kids: f.kids, cost: f.cost, budget_tier: f.budget_tier, vehicle_type: f.vehicle_type,
          meal_plan: f.meal_plan, start_point: f.start_point, end_point: f.end_point,
          hotels: legacy ? undefined : hotels, hotel_details: details,
        }),
      });
      if (res.status === 401) { onUnauthorized && onUnauthorized(); return false; }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not save.');
      onSaved(data.row);
      fromServer(data.form, data.stays || []);
      setLegacy(false);
      setNote(data.was_legacy
        ? 'Saved to the sheet. Pick the hotels below if you want them in the PDF, then save again.'
        : data.itinerary_saved ? 'Saved. The sheet row is updated.' : 'The sheet is updated, but the itinerary could not be stored, so the PDF cannot be rebuilt yet. Try Save again.');
      return !!data.itinerary_saved;
    } catch (e) { setError(e.message); return false; }
    finally { setBusy(''); }
  };

  const downloadPdf = async () => {
    setBusy('pdf'); setError('');
    try {
      const res = await apiFetch('/api/admin/payments/quote/pdf', { method: 'POST', body: JSON.stringify({ name: row.name, quote_no: row.quote_no }) });
      if (res.status === 401) { onUnauthorized && onUnauthorized(); return; }
      if (!(res.headers.get('content-type') || '').includes('application/pdf')) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || 'Could not build the PDF.');
      }
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url; a.download = `Kashmir_Tour_${row.name.replace(/ /g, '_')}.pdf`;
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      setNote('New PDF downloaded.');
    } catch (e) { setError(e.message); }
    finally { setBusy(''); }
  };

  const saveAndDownload = async () => { if (!dirty || (await save())) await downloadPdf(); };

  if (loading) return <div style={S.box}><div style={S.muted}>Opening quote…</div></div>;
  if (!f) return <div style={S.box}>{error && <div style={S.err} role="alert">{error}</div>}<button type="button" style={S.ghost} onClick={onClose}>Close</button></div>;

  return (
    <div style={S.box}>
      <b style={S.title}>Edit quote · {row.quote_no}</b>
      <div style={S.muted}>Saving overwrites this quote's row in the sheet. The quote number stays {row.quote_no}.</div>
      {legacy && (
        <div style={S.warn}>This quote was made before itineraries were stored, so its day-by-day text can't be recovered. Save once; the PDF will then use the standard itinerary with the details you enter here.</div>
      )}

      <div style={S.grid}>
        <Field label="Client">
          <input style={{ ...S.input, background: '#f1f4f7' }} value={row.name} readOnly aria-readonly="true" />
        </Field>
        <Field label="Email">
          <input style={S.input} type="email" inputMode="email" value={f.client_email} onChange={(e) => set('client_email', e.target.value)} placeholder="optional" />
        </Field>

        <Field label="Travel date">
          <input style={S.input} type="date" value={f.date} disabled={f.flexible}
            onChange={(e) => { set('date', e.target.value); }} />
          <label style={S.check}><input type="checkbox" checked={f.flexible} onChange={(e) => set('flexible', e.target.checked)} /> Date not fixed</label>
        </Field>
        <Field label={legacy ? 'Days' : 'Days (fixed)'}>
          <input style={{ ...S.input, ...(legacy ? {} : { background: '#f1f4f7' }) }} type="number" inputMode="numeric" min="1" max="30"
            value={f.days} readOnly={!legacy} onChange={(e) => set('days', e.target.value)} />
        </Field>

        <Field label="Adults"><input style={S.input} type="number" inputMode="numeric" min="1" max="50" value={f.adults} onChange={(e) => set('adults', e.target.value)} /></Field>
        <Field label="Kids"><input style={S.input} type="number" inputMode="numeric" min="0" max="20" value={f.kids} onChange={(e) => set('kids', e.target.value)} /></Field>

        <Field label="Start point">
          <input style={S.input} list="qe-points" value={f.start_point} onChange={(e) => set('start_point', e.target.value)} />
        </Field>
        <Field label="End point">
          <input style={S.input} list="qe-points" value={f.end_point} onChange={(e) => set('end_point', e.target.value)} />
        </Field>

        <Field label="Total cost (₹)"><input style={S.input} type="number" inputMode="numeric" min="1" value={f.cost} onChange={(e) => set('cost', e.target.value)} /></Field>
        <Field label="Budget tier">
          <select style={S.input} value={f.budget_tier} onChange={(e) => set('budget_tier', e.target.value)}>
            {[...new Set([...TIERS, f.budget_tier])].map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </Field>

        <Field label="Vehicle">
          <select style={S.input} value={f.vehicle_type} onChange={(e) => set('vehicle_type', e.target.value)}>
            {[...new Set([...VEHICLE_OPTIONS, f.vehicle_type])].map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
        </Field>
        <Field label="Meal plan">
          <select style={S.input} value={f.meal_plan} onChange={(e) => set('meal_plan', e.target.value)}>
            {MEAL_PLANS.map((m) => <option key={m.code} value={m.code}>{m.code} · {m.desc}</option>)}
          </select>
        </Field>
      </div>
      <datalist id="qe-points">{POINTS.map((p) => <option key={p} value={p} />)}</datalist>

      {!legacy && stays.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <b style={S.sub}>Hotels</b>
          {stays.map((s) => (
            <div key={s.idx} style={S.stay}>
              <span style={S.stayLabel}>Day {s.day} · {s.overnight || 'Stay'}</span>
              <select style={S.input} aria-label={`Hotel for day ${s.day}`} value={hotels[s.idx] || ''}
                onChange={(e) => { setHotels((p) => ({ ...p, [s.idx]: e.target.value })); setNote(''); }}>
                <option value="">Not chosen</option>
                {optionsFor({ ...s, hotel_id: s.hotel_id }).map((h) => <option key={h.id} value={h.id}>{h.name}</option>)}
              </select>
            </div>
          ))}
        </div>
      )}
      {legacy && <div style={{ ...S.muted, marginTop: 8 }}>Hotels can be picked after the first save.</div>}

      {error && <div style={S.err} role="alert">{error}</div>}
      {note && !error && <div style={S.ok}>{note}</div>}

      <div style={S.nav}>
        <button type="button" style={S.ghost} onClick={onClose} disabled={!!busy}>Close</button>
        <button type="button" style={S.primary} onClick={save} disabled={!!busy || (!dirty && !legacy)}>{busy === 'save' ? 'Saving…' : 'Save changes'}</button>
      </div>
      <button type="button" style={{ ...S.pdf, ...((busy || legacy) ? { opacity: 0.6 } : {}) }} onClick={saveAndDownload} disabled={!!busy || (legacy && !dirty)}>
        {busy === 'pdf' ? 'Building PDF…' : dirty ? 'Save & download new PDF' : 'Download new PDF'}
      </button>
    </div>
  );
}

const Field = ({ label, children }) => (
  <label style={S.field}><span style={S.label}>{label}</span>{children}</label>
);

const INK = '#1e3a4f', MUTED = '#5a6578', LINE = '#dde3ea', GOLD = '#b8956b';
const S = {
  box: { borderTop: `1px solid ${LINE}`, marginTop: 10, paddingTop: 10 },
  title: { display: 'block', fontFamily: 'Georgia, serif', fontSize: '1rem', marginBottom: 2 },
  muted: { color: MUTED, fontSize: 12.5, lineHeight: 1.4, marginBottom: 8 },
  warn: { background: '#fff6e0', color: '#8a5a00', borderRadius: 8, padding: '8px 10px', fontSize: 12.5, lineHeight: 1.4, marginBottom: 8 },
  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(150px,1fr))', gap: 8 },
  field: { display: 'block', minWidth: 0 },
  label: { display: 'block', fontSize: 12.5, fontWeight: 600, marginBottom: 3, color: INK },
  input: { width: '100%', boxSizing: 'border-box', font: 'inherit', fontSize: 16, color: INK, background: '#fff', border: `1px solid ${LINE}`, borderRadius: 8, padding: '6px 10px', minHeight: 42 },
  check: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, marginTop: 4, color: MUTED },
  sub: { display: 'block', fontSize: 13, marginBottom: 4, color: INK },
  stay: { display: 'grid', gridTemplateColumns: 'minmax(90px,1fr) 2fr', gap: 8, alignItems: 'center', marginBottom: 6 },
  stayLabel: { fontSize: 13, color: INK, fontWeight: 600 },
  nav: { display: 'flex', gap: 8, marginTop: 10 },
  primary: { flex: 1, font: 'inherit', fontWeight: 600, borderRadius: 9, padding: '6px 14px', minHeight: 42, cursor: 'pointer', background: GOLD, border: `1px solid ${GOLD}`, color: '#fff' },
  ghost: { flex: '0 0 auto', font: 'inherit', fontWeight: 600, borderRadius: 9, padding: '6px 14px', minHeight: 42, cursor: 'pointer', background: '#fff', border: `1px solid ${LINE}`, color: INK },
  pdf: { width: '100%', marginTop: 8, font: 'inherit', fontWeight: 700, borderRadius: 9, padding: '6px 14px', minHeight: 42, cursor: 'pointer', background: '#152a3a', border: '1px solid #152a3a', color: '#fff' },
  err: { background: '#fee4e2', color: '#b42318', borderRadius: 8, padding: '10px 12px', marginTop: 10 },
  ok: { color: '#14703b', fontSize: 13, fontWeight: 600, marginTop: 10 },
};
