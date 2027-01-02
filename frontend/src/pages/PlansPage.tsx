import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Bell, CalendarPlus, Car, Check, Copy, ExternalLink, Mail, Plane, Plus, RefreshCw, Sun, X } from 'lucide-react';
import { addWish, checkPrices, setBreakBooked, decidePlan, fetchPlans, noteMiles, removeTrip, removeWish, scanTrips, tripToCalendar, tryOtherDates, useDates } from '../lib/api';
import type { BookedTrip, DateOption, FareOption, MilesOption, FarePick, NewWish, ReadyCard, PlanBreak, PlanIdea, PlansResponse, WishlistPlace } from '../lib/api';
import { away, clock, day, eachText, when, money, priceVerdict, SEASON_LABELS, span, stopsText, tripText, windowProgress } from '../lib/plans';
import type { Tone } from '../lib/plans';

const TONE: Record<Tone, { color: string; background: string }> = {
  good: { color: '#fff', background: 'var(--color-success, #1e7e34)' },
  warn: { color: '#fff', background: 'var(--color-warning, #b8860b)' },
  wait: { color: 'var(--color-text)', background: 'var(--color-bg-tertiary, rgba(127,127,127,0.15))' },
  muted: { color: 'var(--color-text-secondary)', background: 'transparent' },
  error: { color: '#fff', background: 'var(--color-error, #c0392b)' },
};
const SHOWN_BREAKS = 4;
const LENGTHS = [
  { label: 'Long weekend', hint: '3–4 days', days: '3-4' },
  { label: 'About a week', hint: '5–7 days', days: '5-7' },
  { label: 'Longer', hint: '7–10 days', days: '7-10' },
];

const card = { border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' };
const muted = { color: 'var(--color-text-secondary)' };
const text = { color: 'var(--color-text)' };

function Pill({ label, tone, title }: { label: string; tone: Tone; title?: string }) {
  return (
    <span title={title} className="text-xs font-semibold px-2 py-0.5 rounded-full whitespace-nowrap"
      style={{ ...TONE[tone], border: tone === 'muted' ? '1px solid var(--color-border)' : 'none' }}>
      {label}
    </span>
  );
}

function OptionRow({ label, option, seats, lead, note }: {
  label: string; option: FareOption; seats: number | null; lead?: boolean; note?: string;
}) {
  const each = eachText(option.price, seats);
  const sub = [note, each, tripText(option)].filter(Boolean).join(' · ');
  return (
    <div className="flex flex-col">
      <div className="flex items-baseline gap-2">
        <span className={`text-xs flex-1 min-w-0 ${lead ? 'font-medium' : ''}`} style={lead ? text : muted}>{label}</span>
        <span className={lead ? 'text-lg font-semibold' : 'text-sm font-medium'} style={text}>{money(option.price)}</span>
      </div>
      {sub && <span className="text-xs" style={muted}>{sub}</span>}
    </div>
  );
}

/** The best price first, then each preferred airline; one row per option, nonstop first. */
export function PickRows({ picks, seats }: { picks: FarePick[]; seats: number | null }) {
  const [best, ...rest] = picks;
  const rows: React.ReactNode[] = [];
  const asOption = (p: FarePick) => p as unknown as FareOption;
  if (best?.price != null) {
    rows.push(<OptionRow key="best" lead seats={seats} option={asOption(best)}
      label={best.stops === 0 ? `Nonstop · ${best.airline}` : `No nonstop · ${stopsText(best.stops)} · ${best.airline}`} />);
    if (best.cheaper) {
      rows.push(<OptionRow key="best-cheaper" seats={seats} option={best.cheaper}
        label={`${stopsText(best.cheaper.stops)} · ${best.cheaper.airline}`} note={`${money(best.price - best.cheaper.price)} less`} />);
    }
  }
  for (const p of rest) {
    if (p.price == null) {
      rows.push(<div key={p.who} className="text-xs" style={muted}>{p.who}: no flights on these dates</div>);
      continue;
    }
    rows.push(<OptionRow key={p.who} seats={seats} option={asOption(p)}
      label={p.stops === 0 ? `${p.who} · nonstop` : `${p.who} · ${stopsText(p.stops)} · no nonstop`} />);
    if (p.cheaper) {
      rows.push(<OptionRow key={`${p.who}-cheaper`} seats={seats} option={p.cheaper}
        label={`${p.who} · ${stopsText(p.cheaper.stops)}`} note={`${money(p.price - p.cheaper.price)} less`} />);
    }
  }
  return <>{rows}</>;
}

export function DateOptions({ options, onUse, busy }: { options: DateOption[]; busy: boolean; onUse: (depart: string, ret: string) => void }) {
  const current = options.find((o) => o.current);
  return (
    <div className="flex flex-col gap-1.5 rounded-lg p-2.5" style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)' }} aria-label="Other dates">
      <span className="text-xs font-medium" style={text}>Other dates inside the break</span>
      {options.map((o) => {
        const diff = current?.price != null && o.price != null && !o.current ? o.price - current.price : null;
        return (
          <div key={o.depart + o.return} className="flex items-center gap-2 text-xs">
            <div className="flex-1 min-w-0" style={muted}>
              <span style={text}>{day(o.depart, true)} – {day(o.return, true)}</span> · {o.days} days
              {o.error ? ` · ${o.error}` : o.price != null ? ` · ${money(o.price)} ${stopsText(o.stops)}${o.airline ? ` · ${o.airline}` : ''}` : ''}
              {diff != null && diff !== 0 && (
                <span style={{ color: diff < 0 ? 'var(--color-success, #1e7e34)' : 'var(--color-text-secondary)', fontWeight: diff < 0 ? 600 : 400 }}>
                  {' '}· {money(Math.abs(diff))} {diff < 0 ? 'less' : 'more'}
                </span>
              )}
            </div>
            {o.current ? (
              <span className="text-xs shrink-0" style={muted}>Watching</span>
            ) : !o.error && o.price != null && (
              <button disabled={busy} onClick={() => onUse(o.depart, o.return)} className="text-xs shrink-0 cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
                Watch these
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

const VERDICT: Record<string, string> = { miles: 'Use miles', cash: 'Pay cash', either: 'Either is fine' };

export function MilesRow({ row, busy, onNote }: { row: MilesOption; busy: boolean; onNote?: (miles: number, taxes: number) => void }) {
  const [editing, setEditing] = useState(false);
  const [miles, setMiles] = useState(row.miles_each ? String(row.miles_each) : '');
  const [taxes, setTaxes] = useState(row.taxes_each ? String(row.taxes_each) : '5.60');
  const input = { ...text, background: 'var(--color-bg)', border: '1px solid var(--color-border)' };
  const n = Number(miles.replace(/[,\s]/g, ''));
  return (
    <div className="flex flex-col gap-1 text-xs">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="font-medium" style={text}>{row.airline}</span>
        {row.miles != null ? (
          <span style={muted}>
            {row.miles.toLocaleString()} miles + ${(row.taxes ?? 0).toFixed(2)} for all {row.seats}
            {row.cash != null && ` vs ${money(row.cash)} cash`}
            {row.cents != null && ` · ${row.cents.toFixed(1)}¢ a mile`}
          </span>
        ) : (
          <span style={muted}>{row.cash != null ? `Cash ${money(row.cash)} for all ${row.seats}` : 'No cash price yet'} · miles not noted</span>
        )}
        {row.verdict && (
          <span className="rounded-full px-2 py-0.5 font-medium" style={{
            background: row.verdict === 'miles' ? 'color-mix(in srgb, var(--color-success, #1e7e34) 14%, transparent)' : 'var(--color-bg)',
            color: row.verdict === 'miles' ? 'var(--color-success, #1e7e34)' : 'var(--color-text-secondary)', border: '1px solid var(--color-border)',
          }}>{VERDICT[row.verdict]}</span>
        )}
      </div>
      <div className="flex items-center gap-3">
        <a href={row.link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1" style={{ color: 'var(--color-accent)' }}>
          Search {row.program} awards <ExternalLink size={11} aria-hidden />
        </a>
        {onNote && !editing && (
          <button onClick={() => setEditing(true)} className="cursor-pointer" style={{ color: 'var(--color-accent)' }}>
            {row.miles != null ? 'Change' : 'Note the miles price'}
          </button>
        )}
      </div>
      {editing && onNote && (
        <form className="flex items-end gap-2 flex-wrap" onSubmit={(e) => {
          e.preventDefault();
          if (!Number.isFinite(n) || n < 0) return;
          onNote(Math.round(n), Number(taxes) || 0);
          setEditing(false);
        }}>
          <label className="flex flex-col gap-0.5" style={muted}>Miles per person, round trip
            <input value={miles} onChange={(e) => setMiles(e.target.value)} inputMode="numeric" placeholder="e.g. 25000"
              className="rounded-lg px-2 py-1 text-xs w-32" style={input} />
          </label>
          <label className="flex flex-col gap-0.5" style={muted}>Taxes per person ($)
            <input value={taxes} onChange={(e) => setTaxes(e.target.value)} inputMode="decimal" className="rounded-lg px-2 py-1 text-xs w-24" style={input} />
          </label>
          <button type="submit" disabled={busy} className="rounded-lg px-2.5 py-1 cursor-pointer disabled:opacity-50" style={{ background: 'var(--color-accent)', color: '#fff' }}>Save</button>
          <button type="button" onClick={() => setEditing(false)} className="cursor-pointer" style={muted}>Cancel</button>
        </form>
      )}
    </div>
  );
}

export function MilesBox({ rows, busy, onNote }: { rows: MilesOption[]; busy: boolean; onNote?: (airline: 'united' | 'american', miles: number, taxes: number) => void }) {
  return (
    <div className="flex flex-col gap-2 rounded-lg p-2.5" style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)' }} aria-label="Pay with miles">
      <span className="text-xs font-medium" style={text}>Pay with miles?</span>
      {rows.map((r) => <MilesRow key={r.key} row={r} busy={busy} onNote={onNote ? (m, t) => onNote(r.key, m, t) : undefined} />)}
      <span className="text-xs" style={muted}>Search on the airline's site (signed in there), then note the miles it shows. Above 1.3¢ a mile is a good use of miles; under 1¢, pay cash.</span>
    </div>
  );
}

export function IdeaRow({ idea, pricesOn, onUndo, onTryDates, onUseDates, onNoteMiles, onCheck, busy = false }: {
  idea: PlanIdea; pricesOn: boolean; onUndo?: () => void; busy?: boolean; onCheck?: () => void;
  onTryDates?: () => void; onUseDates?: (depart: string, ret: string) => void;
  onNoteMiles?: (airline: 'united' | 'american', miles: number, taxes: number) => void;
}) {
  const v = idea.booked ? { label: 'Booked', tone: 'good' as Tone, hint: 'You booked this trip' } : priceVerdict(idea.advice, idea.flies, pricesOn);
  const a = idea.advice;
  const picks = a?.picks ?? []; // an older server sends none
  const Icon = idea.flies ? Plane : Car;
  return (
    <li className="flex flex-col gap-1 py-2.5" style={{ borderTop: '1px solid var(--color-border)' }}>
      <div className="flex items-start gap-2">
        <Icon size={16} className="mt-0.5 shrink-0" style={muted} aria-hidden />
        <div className="flex-1 min-w-0">
          <div className="text-sm font-medium" style={text}>{idea.place}</div>
          <div className="text-xs" style={muted}>
            {idea.days} days · {day(idea.depart)} – {day(idea.return)}
            {idea.flies ? ` · fly to ${idea.airports.join('/')}` : ' · drive'}
          </div>
        </div>
        <Pill label={v.label} tone={v.tone} title={v.hint} />
      </div>
      {a && picks.length > 0 && (
        <div className="pl-6 flex flex-col gap-2" aria-label={`Prices for ${idea.place}`}>
          <span className="text-xs" style={muted}>Round trip, price for everyone · times are the flight out</span>
          <PickRows picks={picks} seats={a.seats} />
          {a.typical_low != null && a.typical_high != null && (
            <span className="text-xs" style={muted}>Usually {money(a.typical_low)} – {money(a.typical_high)} for everyone on these dates</span>
          )}
          {a.lowest != null && a.price != null && a.lowest < a.price && (
            <span className="text-xs" style={muted}>Lowest seen: {money(a.lowest)}</span>
          )}
        </div>
      )}
      {a && picks.length === 0 && <p className="pl-6 text-xs" style={muted}>{v.hint}</p>}
      {idea.issues.map((issue) => (
        <p key={issue} className="pl-6 text-xs flex gap-1.5" style={{ color: 'var(--color-warning, #b8860b)' }}>
          <AlertTriangle size={13} className="mt-px shrink-0" aria-hidden /> {issue}
        </p>
      ))}
      {!idea.booked && idea.flies && pricesOn && idea.watch && onCheck && (
        <div className="pl-6">
          <button disabled={busy} onClick={onCheck} className="text-xs inline-flex items-center gap-1 cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
            <RefreshCw size={11} aria-hidden /> Check price now <span style={muted}>(1 search)</span>
          </button>
        </div>
      )}
      {!idea.booked && idea.flies && pricesOn && idea.watch && onTryDates && (
        <div className="pl-6 flex flex-col gap-1.5">
          {(idea.dates ?? []).length > 0 && onUseDates && <DateOptions options={idea.dates!} busy={busy} onUse={onUseDates} />}
          <button disabled={busy} onClick={onTryDates} className="text-xs w-fit cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
            {(idea.dates ?? []).length > 0 ? 'Check these dates again' : 'Try other dates'} <span style={muted}>(up to 4 searches)</span>
          </button>
          {idea.chosen_dates && <span className="text-xs" style={muted}>You picked these dates.</span>}
        </div>
      )}
      {!idea.booked && idea.flies && (idea.miles ?? []).length > 0 && (
        <div className="pl-6"><MilesBox rows={idea.miles!} busy={busy} onNote={onNoteMiles} /></div>
      )}
      {idea.booked && onUndo && (
        <button onClick={onUndo} className="pl-6 text-xs w-fit cursor-pointer" style={muted}>Not booked after all? Resume price checks</button>
      )}
      {idea.link && (
        <a href={idea.link} target="_blank" rel="noreferrer" className="pl-6 text-xs inline-flex items-center gap-1 w-fit"
          style={{ color: 'var(--color-accent)' }}>
          See flights <ExternalLink size={12} aria-hidden />
        </a>
      )}
    </li>
  );
}

function BookingWindow({ plan, today }: { plan: PlanBreak; today: string }) {
  if (!plan.ideas.some((i) => i.flies) || plan.now) return null;
  const closed = plan.book_by < today;
  const progress = windowProgress(today, plan.book_from, plan.book_by);
  const before = today < plan.book_from;
  return (
    <div className="flex flex-col gap-1">
      <div className="text-xs" style={muted}>
        {closed ? `Booking window closed ${day(plan.book_by)}: book soon` : `Best time to book: ${day(plan.book_from)} – ${day(plan.book_by)}`}
        {before && !closed ? ' · not open yet' : ''}
      </div>
      {!closed && (
        <div className="h-1.5 rounded-full relative" role="img" aria-label="Where today is in the booking window"
          style={{ background: 'var(--color-bg-tertiary, rgba(127,127,127,0.2))' }}>
          {!before && progress != null && (
            <div className="h-1.5 rounded-full" style={{ width: `${Math.max(4, progress * 100)}%`, background: 'var(--color-accent)' }} />
          )}
        </div>
      )}
    </div>
  );
}

export function TripCard({ trip, busy, onCalendar, onRemove }: {
  trip: BookedTrip; busy: boolean; onCalendar: () => Promise<number>; onRemove: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [added, setAdded] = useState<number | null>(null);
  const [confirm, setConfirm] = useState(false);
  const cancelled = trip.status !== 'booked';
  const next = trip.reminders.filter((r) => !r.past);
  const flights = trip.legs.reduce((n, leg) => n + leg.length, 0);
  return (
    <section aria-label={`Trip to ${trip.place || trip.destination}`} className="rounded-xl p-4 flex flex-col gap-3" style={card}>
      <div className="flex items-start gap-2">
        <div className="flex-1 min-w-0">
          <div className="text-xs font-semibold uppercase tracking-wide" style={muted}>Your trip</div>
          <h2 className="text-base font-semibold" style={text}>{trip.place || trip.destination}{trip.airline ? ` · ${trip.airline}` : ''}</h2>
          {trip.start && <p className="text-xs" style={muted}>{span(trip.start, trip.end || trip.start)}</p>}
        </div>
        <Pill label={cancelled ? 'Cancellation email' : 'Booked'} tone={cancelled ? 'warn' : 'good'} />
      </div>
      {trip.code && (
        <div className="flex items-center gap-2">
          <span className="text-xs" style={muted}>Confirmation</span>
          <span className="text-base font-mono font-semibold tracking-widest" style={text}>{trip.code}</span>
          <button aria-label="Copy confirmation code" className="p-1 rounded cursor-pointer" style={muted}
            onClick={() => { void navigator.clipboard?.writeText(trip.code); setCopied(true); }}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
          </button>
        </div>
      )}
      {trip.legs.map((leg, n) => (
        <div key={n} className="flex flex-col gap-1">
          <span className="text-xs font-medium" style={muted}>{trip.legs.length === 2 ? (n === 0 ? 'Out' : 'Back') : `Journey ${n + 1}`} · {day(leg[0].depart, true)}</span>
          {leg.map((f) => (
            <div key={f.number + f.depart} className="flex items-baseline gap-2 text-sm" style={text}>
              <Plane size={13} className="shrink-0 self-center" style={muted} aria-hidden />
              <span className="font-medium w-16 shrink-0">{f.number}</span>
              <span>{f.origin} {clock(f.depart)} → {f.dest}{f.arrive ? ` ${clock(f.arrive)}` : ''}</span>
            </div>
          ))}
        </div>
      ))}
      {trip.note && <p className="text-xs" style={{ color: 'var(--color-warning, #b8860b)' }}>{trip.note}</p>}
      {next.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs" style={muted} aria-label="Reminders">
          {next.slice(0, 3).map((r) => (
            <li key={r.kind + r.at} className="flex gap-1.5">
              <Bell size={13} className="mt-px shrink-0" aria-hidden />
              <span><span style={text}>{r.kind === 'leave' ? `Leave by ${clock(r.at)}` : `Check-in opens ${when(r.at)}`}</span>{r.kind === 'leave' ? ` · ${r.text.split(': ')[1] ?? ''}` : ''}</span>
            </li>
          ))}
        </ul>
      )}
      {trip.forecast.length > 0 && (
        <div className="flex flex-col gap-0.5 text-xs" style={muted} aria-label="Forecast">
          <span className="flex items-center gap-1.5" style={text}><Sun size={13} aria-hidden /> Forecast at {trip.destination}</span>
          {trip.forecast.map((f) => <span key={f} className="pl-5">{f}</span>)}
        </div>
      )}
      <div className="flex flex-wrap gap-2 pt-2" style={{ borderTop: '1px solid var(--color-border)' }}>
        {flights > 0 && (added === null ? (
          <button disabled={busy} onClick={() => void onCalendar().then(setAdded)} className="text-sm px-3 py-1.5 rounded-lg cursor-pointer inline-flex items-center gap-1.5 disabled:opacity-50"
            style={{ border: '1px solid var(--color-accent)', color: 'var(--color-accent)' }}>
            <CalendarPlus size={14} aria-hidden /> Add to calendar
          </button>
        ) : (
          <a href="/actions" className="text-sm px-3 py-1.5 inline-flex items-center gap-1.5" style={{ color: 'var(--color-accent)' }}>
            {added} entr{added === 1 ? 'y' : 'ies'} waiting for your approval in Actions
          </a>
        ))}
        {confirm ? (
          <span className="flex gap-1 ml-auto">
            <button onClick={onRemove} disabled={busy} className="text-xs px-2 py-1 rounded-md cursor-pointer" style={{ background: 'var(--color-error, #c0392b)', color: '#fff' }}>Remove trip</button>
            <button onClick={() => setConfirm(false)} className="text-xs px-2 py-1 cursor-pointer" style={muted}>Keep</button>
          </span>
        ) : (
          <button onClick={() => setConfirm(true)} className="text-xs ml-auto cursor-pointer" style={muted}>Remove</button>
        )}
      </div>
      <p className="text-xs -mt-1" style={muted}>
        {trip.source === 'mail' ? `Read from ${trip.airline || 'the airline'}'s email on your Mac.` : 'Added by hand.'} Check details against the airline before you travel.
      </p>
    </section>
  );
}

const READY_TONE: Record<ReadyCard['tone'], { label: string; tone: Tone }> = {
  good: { label: 'Good price', tone: 'good' },
  closing: { label: 'Book soon', tone: 'warn' },
  window: { label: 'Good time to book', tone: 'good' },
};

export function ReadyBookCard({ ready, busy, onDecide }: {
  ready: ReadyCard; busy: boolean; onDecide: (state: 'booked' | 'dismissed') => void;
}) {
  const t = READY_TONE[ready.tone] ?? READY_TONE.good;
  const c = ready.choice;
  const sub = [eachText(c.price, ready.seats), tripText(c)].filter(Boolean).join(' · ');
  return (
    <section aria-label={`Ready to book: ${ready.place}`} className="rounded-xl p-4 flex flex-col gap-3"
      style={{ ...card, border: '2px solid var(--color-accent)' }}>
      <div className="flex items-start gap-2">
        <div className="flex-1 min-w-0">
          <div className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--color-accent)' }}>Ready to book</div>
          <h2 className="text-base font-semibold" style={text}>{ready.place} · {ready.break_name}</h2>
          <p className="text-xs" style={muted}>{span(ready.depart, ready.return)} · round trip</p>
        </div>
        <Pill label={t.label} tone={t.tone} />
      </div>
      <div className="flex flex-col">
        <div className="flex items-baseline gap-2">
          <span className="text-sm font-medium flex-1 min-w-0" style={text}>{ready.label}</span>
          <span className="text-xl font-semibold" style={text}>{money(c.price)}</span>
        </div>
        <span className="text-xs" style={muted}>for everyone{sub ? ` · ${sub}` : ''}</span>
      </div>
      <p className="text-sm" style={text}>{ready.why} <span style={muted}>Book by {day(ready.book_by)}.</span></p>
      {ready.others.length > 0 && (
        <ul className="text-xs flex flex-col gap-0.5" style={muted} aria-label="Other options">
          {ready.others.map((o) => <li key={o}>{o}</li>)}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        {ready.links.map((l, n) => (
          <a key={l.url} href={l.url} target="_blank" rel="noreferrer"
            className="text-sm px-3 py-2 rounded-lg inline-flex items-center gap-1.5"
            style={n === 0 ? { background: 'var(--color-accent)', color: '#fff' } : { border: '1px solid var(--color-accent)', color: 'var(--color-accent)' }}>
            {l.label} <ExternalLink size={13} aria-hidden />
          </a>
        ))}
      </div>
      <details className="text-xs" style={muted}>
        <summary className="cursor-pointer" style={text}>Before you pay ({ready.checklist.length})</summary>
        <ul className="mt-2 flex flex-col gap-1.5">
          {ready.checklist.map((item) => (
            <li key={item} className="flex gap-1.5"><Check size={13} className="mt-px shrink-0" aria-hidden /> {item}</li>
          ))}
        </ul>
      </details>
      <div className="flex gap-2 pt-1" style={{ borderTop: '1px solid var(--color-border)' }}>
        <button onClick={() => onDecide('booked')} disabled={busy} className="text-sm px-3 py-1.5 rounded-lg cursor-pointer font-medium disabled:opacity-50 mt-2"
          style={{ background: 'var(--color-success, #1e7e34)', color: '#fff' }}>
          I booked it
        </button>
        <button onClick={() => onDecide('dismissed')} disabled={busy} className="text-sm px-3 py-1.5 rounded-lg cursor-pointer disabled:opacity-50 mt-2" style={muted}>
          Not now
        </button>
      </div>
      <p className="text-xs -mt-1" style={muted}>SHIELD doesn't book or pay: you do, on the airline's site or Google Flights. "Not now" hides this until the price drops further.</p>
    </section>
  );
}

export function BreakCard({ plan, today, pricesOn, onAddFor, onUndo, onTryDates, onUseDates, onNoteMiles, onCheck, onSetBooked, busy = false }: {
  plan: PlanBreak; today: string; pricesOn: boolean; onAddFor: (kind: string) => void; onUndo?: (watch: string) => void;
  onTryDates?: (watch: string) => void; onUseDates?: (watch: string, depart: string, ret: string) => void; busy?: boolean;
  onNoteMiles?: (watch: string, airline: 'united' | 'american', miles: number, taxes: number) => void;
  onCheck?: (watch: string) => void;
  onSetBooked?: (key: string, place: string) => void;
}) {
  const own = plan.trip && plan.preferred?.length === 2 ? plan.preferred : null;
  return (
    <section aria-label={plan.name} className="rounded-xl p-4 flex flex-col gap-2" style={card}>
      <div className="flex items-start gap-2">
        <div className="flex-1 min-w-0">
          <h2 className="text-base font-semibold" style={text}>{plan.name}</h2>
          <p className="text-xs mt-0.5" style={muted}>
            {own ? `Your dates: ${span(own[0], own[1])}` : `${span(plan.start, plan.end)} · ${plan.days} days${plan.estimated ? ' · end estimated' : ''}`}
          </p>
        </div>
        {plan.booked ? <Pill label="Booked" tone="good" /> : <Pill label={away(plan.days_away, plan.now)} tone={plan.now ? 'good' : 'muted'} />}
      </div>
      {plan.booked ? (
        <div className="flex items-center gap-2 text-sm">
          <Check size={15} aria-hidden style={{ color: 'var(--color-success, #1e7e34)' }} />
          <span className="flex-1" style={text}>
            {plan.booked}<span style={muted}> · {away(plan.days_away, plan.now)} · no more price checks for this {plan.trip ? 'trip' : 'break'}</span>
          </span>
          {onSetBooked && (
            <button disabled={busy} onClick={() => onSetBooked(plan.key, '')} className="text-xs cursor-pointer disabled:opacity-50" style={muted}>Undo</button>
          )}
        </div>
      ) : <BookingWindow plan={plan} today={today} />}
      {plan.booked && plan.ideas.length === 0 ? null : plan.ideas.length > 0 ? (
        <ul aria-label={`Ideas for ${plan.name}`}>
          {plan.ideas.map((idea) => <IdeaRow key={idea.place} idea={idea} pricesOn={pricesOn} busy={busy}
            onUndo={idea.watch && onUndo ? () => onUndo(idea.watch!) : undefined}
            onTryDates={idea.watch && onTryDates ? () => onTryDates(idea.watch!) : undefined}
            onUseDates={idea.watch && onUseDates ? (d, r) => onUseDates(idea.watch!, d, r) : undefined}
            onNoteMiles={idea.watch && onNoteMiles ? (a, m, t) => onNoteMiles(idea.watch!, a, m, t) : undefined}
            onCheck={idea.watch && onCheck ? () => onCheck(idea.watch!) : undefined} />)}
        </ul>
      ) : (
        <div className="flex items-center gap-2 text-sm pt-1" style={muted}>
          <span className="flex-1">Nothing on your wishlist fits this break yet.</span>
          <button onClick={() => onAddFor(plan.kind)} className="text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
            style={{ color: 'var(--color-accent)' }}>
            <Plus size={13} aria-hidden /> Add a place
          </button>
          {onSetBooked && (
            <button disabled={busy} onClick={() => {
              const place = window.prompt('Booked where? (e.g. Las Vegas)', '');
              if (place && place.trim()) onSetBooked(plan.key, place.trim());
            }} className="text-xs font-medium cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
              Already booked
            </button>
          )}
        </div>
      )}
    </section>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick} className="text-xs px-2.5 py-1 rounded-full cursor-pointer"
      style={{
        border: `1px solid ${on ? 'var(--color-accent)' : 'var(--color-border)'}`,
        background: on ? 'var(--color-accent)' : 'transparent',
        color: on ? '#fff' : 'var(--color-text-secondary)',
      }}>
      {children}
    </button>
  );
}

export function WishForm({ seasons, initialSeason, busy, onAdd, onCancel }: {
  seasons: string[]; initialSeason: string; busy: boolean; onAdd: (w: NewWish) => void; onCancel: () => void;
}) {
  const [place, setPlace] = useState('');
  const [airport, setAirport] = useState('');
  const [days, setDays] = useState('5-7');
  const [chosen, setChosen] = useState<string[]>(initialSeason ? [initialSeason] : []);
  const [country, setCountry] = useState('');
  const [own, setOwn] = useState(false);
  const [from, setFrom] = useState('');
  const [until, setUntil] = useState('');
  const [flex, setFlex] = useState(0);
  const badDates = own && (!from || !until || until < from);
  const placeRef = useRef<HTMLInputElement>(null);
  useEffect(() => { placeRef.current?.focus(); }, []);
  const toggle = (s: string) => setChosen((c) => (c.includes(s) ? c.filter((x) => x !== s) : [...c, s]));
  const codes = airport.split(/[\s,/]+/).map((c) => c.trim().toUpperCase()).filter(Boolean);
  const badCode = codes.find((c) => !/^[A-Z]{3}$/.test(c));
  const input = { ...text, background: 'var(--color-bg)', border: '1px solid var(--color-border)' };
  return (
    <form aria-label="Add a place" className="rounded-xl p-4 flex flex-col gap-3" style={card}
      onSubmit={(e) => {
        e.preventDefault();
        if (!place.trim() || badCode || badDates) return;
        onAdd(own
          ? { place: place.trim(), airport: codes, days: '', season: [], country: country.trim(), notes: '', dates: `${from} to ${until}`, flex }
          : { place: place.trim(), airport: codes, days, season: chosen, country: country.trim(), notes: '' });
      }}>
      <label className="flex flex-col gap-1 text-xs" style={muted}>
        Place
        <input ref={placeRef} value={place} onChange={(e) => setPlace(e.target.value)} placeholder="e.g. Orlando"
          className="rounded-lg px-3 py-2 text-sm" style={input} />
      </label>
      <label className="flex flex-col gap-1 text-xs" style={muted}>
        Airport code there (leave empty for a drive)
        <input value={airport} onChange={(e) => setAirport(e.target.value)} placeholder="e.g. MCO"
          className="rounded-lg px-3 py-2 text-sm uppercase" style={input} autoCapitalize="characters" />
        {badCode && <span style={{ color: 'var(--color-error, #c0392b)' }}>Use 3-letter codes like MCO ({badCode})</span>}
      </label>
      <div className="flex gap-2 flex-wrap" role="group" aria-label="When">
        <Chip on={!own} onClick={() => setOwn(false)}>On a school break</Chip>
        <Chip on={own} onClick={() => setOwn(true)}>My own dates</Chip>
      </div>
      {own ? (
        <div className="flex flex-col gap-2">
          <div className="flex gap-2 flex-wrap">
            <label className="flex flex-col gap-1 text-xs" style={muted}>Fly out
              <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="rounded-lg px-3 py-2 text-sm" style={input} />
            </label>
            <label className="flex flex-col gap-1 text-xs" style={muted}>Fly back
              <input type="date" value={until} min={from || undefined} onChange={(e) => setUntil(e.target.value)} className="rounded-lg px-3 py-2 text-sm" style={input} />
            </label>
          </div>
          <div className="flex flex-col gap-1.5">
            <span className="text-xs" style={muted}>Could you move it by a day or two if that's cheaper?</span>
            <div className="flex gap-2 flex-wrap">
              {[0, 1, 2].map((f) => <Chip key={f} on={flex === f} onClick={() => setFlex(f)}>{f === 0 ? 'Exact dates' : `± ${f} day${f > 1 ? 's' : ''}`}</Chip>)}
            </div>
          </div>
          {own && from && until && until < from && <span className="text-xs" style={{ color: 'var(--color-error, #c0392b)' }}>The flight back is before the flight out.</span>}
        </div>
      ) : (<>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs" style={muted}>How long</span>
        <div className="flex gap-2 flex-wrap">
          {LENGTHS.map((l) => (
            <Chip key={l.days} on={days === l.days} onClick={() => setDays(l.days)}>{l.label} · {l.hint}</Chip>
          ))}
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs" style={muted}>Which breaks (none = any)</span>
        <div className="flex gap-2 flex-wrap">
          {seasons.filter((s) => s !== 'any').map((s) => (
            <Chip key={s} on={chosen.includes(s)} onClick={() => toggle(s)}>{SEASON_LABELS[s] ?? s}</Chip>
          ))}
        </div>
      </div>
      </>)}
      <label className="flex flex-col gap-1 text-xs" style={muted}>
        Country (leave empty for the US)
        <input value={country} onChange={(e) => setCountry(e.target.value)} placeholder="e.g. Mexico"
          className="rounded-lg px-3 py-2 text-sm" style={input} />
      </label>
      <div className="flex gap-2 justify-end">
        <button type="button" onClick={onCancel} className="text-sm px-3 py-1.5 rounded-lg cursor-pointer" style={muted}>Cancel</button>
        <button type="submit" disabled={busy || !place.trim() || !!badCode || badDates} className="text-sm px-3 py-1.5 rounded-lg cursor-pointer disabled:opacity-50"
          style={{ background: 'var(--color-accent)', color: '#fff' }}>
          {busy ? 'Adding…' : 'Add to wishlist'}
        </button>
      </div>
    </form>
  );
}

function WishRow({ wish, busy, onRemove }: { wish: WishlistPlace; busy: boolean; onRemove: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const length = wish.min_days === wish.max_days ? `${wish.min_days}` : `${wish.min_days}–${wish.max_days}`;
  const seasons = wish.dates?.length === 2 ? `${span(wish.dates[0], wish.dates[1])}${wish.flex ? ` (± ${wish.flex})` : ''}`
    : wish.seasons.length ? wish.seasons.map((s) => SEASON_LABELS[s] ?? s).join(', ') : 'Any break';
  return (
    <li className="flex items-center gap-2 py-2" style={{ borderTop: '1px solid var(--color-border)' }}>
      {wish.airports.length ? <Plane size={15} style={muted} aria-hidden /> : <Car size={15} style={muted} aria-hidden />}
      <div className="flex-1 min-w-0">
        <div className="text-sm" style={text}>{wish.place}{wish.country && wish.country.toUpperCase() !== 'US' ? `, ${wish.country}` : ''}</div>
        <div className="text-xs" style={muted}>
          {length} days · {wish.airports.length ? wish.airports.join('/') : 'drive'} · {seasons}
        </div>
      </div>
      {confirm ? (
        <span className="flex gap-1">
          <button onClick={onRemove} disabled={busy} className="text-xs px-2 py-1 rounded-md cursor-pointer"
            style={{ background: 'var(--color-error, #c0392b)', color: '#fff' }}>Remove</button>
          <button onClick={() => setConfirm(false)} className="text-xs px-2 py-1 cursor-pointer" style={muted}>Keep</button>
        </span>
      ) : (
        <button onClick={() => setConfirm(true)} aria-label={`Remove ${wish.place}`} className="p-1.5 rounded-md cursor-pointer" style={muted}>
          <X size={15} />
        </button>
      )}
    </li>
  );
}

export function PlansPage() {
  const [data, setData] = useState<PlansResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [showAll, setShowAll] = useState(false);
  const [scanNote, setScanNote] = useState('');
  const [checkNote, setCheckNote] = useState('');
  const [adding, setAdding] = useState<string | null>(null); // the season to preselect, '' for none
  const wishlistRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setData(await fetchPlans());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const change = async (run: () => Promise<PlansResponse>) => {
    setBusy(true);
    setError('');
    try {
      setData(await run());
      setAdding(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const startAdding = (kind: string) => {
    setAdding(data?.seasons.includes(kind) ? kind : '');
    setTimeout(() => wishlistRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 0);
  };

  const plans = data?.plans ?? [];
  const shown = showAll ? plans : plans.slice(0, SHOWN_BREAKS);
  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-4xl mx-auto px-4 py-8 flex flex-col gap-5">
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-semibold" style={text}>Plans</h1>
            <p className="text-sm mt-1" style={muted}>
              School breaks from your calendar, trip ideas from your wishlist, and when to book.
            </p>
          </div>
          <button onClick={() => void load()} aria-label="Refresh" className="p-2 rounded-lg cursor-pointer shrink-0"
            style={{ color: 'var(--color-text-secondary)', background: 'var(--color-bg-secondary)' }}>
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>

        {error && <p className="text-sm" style={{ color: 'var(--color-error, #c0392b)' }}>{error}</p>}

        {data && (
          <p className="text-xs flex flex-wrap gap-x-3 gap-y-1" style={muted} aria-label="Travel settings">
            <span>From {data.airports.length ? data.airports.join(', ') : 'no home airport yet'}</span>
            <span>{data.travellers.text}</span>
            {data.airlines.length > 0 && <span>Prefers {data.airlines.join(', ')}</span>}
            <span>{data.prices_on ? `Price checks on · ${data.used}/${data.budget} this month` : 'Price checks off'}</span>
            <button onClick={() => void change(async () => {
              const r = await scanTrips();
              setScanNote(r.scan.found ? `Found ${r.scan.found} new or changed trip${r.scan.found === 1 ? '' : 's'}.` : 'No new bookings in your airline emails.');
              return r;
            })} disabled={busy} className="inline-flex items-center gap-1 cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
              <Mail size={12} aria-hidden /> Check mail for bookings
            </button>
            {scanNote && <span>{scanNote}</span>}
            {data.prices_on && (
              <button onClick={() => void change(async () => {
                const r = await checkPrices();
                const c = r.check;
                setCheckNote(`Checked ${c.checked} trip${c.checked === 1 ? '' : 's'}${c.errors ? ` (${c.errors} failed)` : ''}${c.later ? ` · ${c.later} too far ahead, checked later` : ''} · ${c.used}/${c.budget} searches this month.`);
                return r;
              })} disabled={busy} className="inline-flex items-center gap-1 cursor-pointer disabled:opacity-50" style={{ color: 'var(--color-accent)' }}>
                <RefreshCw size={12} aria-hidden /> {busy ? 'Checking…' : 'Check all prices now'}
              </button>
            )}
            {checkNote && <span role="status">{checkNote}</span>}
          </p>
        )}

        {data && !data.school_calendar && (
          <section className="rounded-xl p-4 text-sm" style={{ ...card, ...text }}>
            SHIELD doesn't know the school calendar yet. On your Mac, add the school's calendar to about-me:
            {' '}<code>calendar = "&lt;its name in the Calendar app&gt;"</code> on the school.
          </section>
        )}

        {data && data.school_calendar && plans.length === 0 && (
          <section className="rounded-xl p-4 text-sm" style={{ ...card, ...muted }}>
            No breaks of 3 days or more on the school calendar in the next 13 months.
          </section>
        )}

        {(data?.trips ?? []).length > 0 && (
          <div className="grid gap-4 md:grid-cols-2">
            {data!.trips!.map((t) => (
              <TripCard key={t.id} trip={t} busy={busy}
                onCalendar={async () => {
                  setError('');
                  try { return (await tripToCalendar(t.id)).count; } catch (e) { setError(e instanceof Error ? e.message : String(e)); throw e; }
                }}
                onRemove={() => void change(() => removeTrip(t.id))} />
            ))}
          </div>
        )}

        {(data?.ready ?? []).map((r) => (
          <ReadyBookCard key={r.watch} ready={r} busy={busy} onDecide={(state) => void change(() => decidePlan(r.watch, state))} />
        ))}

        {shown.length > 0 && (
          <div className="grid gap-4 md:grid-cols-2">
            {shown.map((p) => <BreakCard key={p.key} plan={p} today={data!.today} pricesOn={data!.prices_on} onAddFor={startAdding}
              onUndo={(w) => void change(() => decidePlan(w, 'undo'))} busy={busy}
              onTryDates={(w) => void change(() => tryOtherDates(w))}
              onUseDates={(w, d, r) => void change(() => useDates(w, d, r))}
              onNoteMiles={(w, a, m, t) => void change(() => noteMiles(w, a, m, t))}
              onSetBooked={(key, place) => void change(() => setBreakBooked(key, place))}
              onCheck={(w) => void change(async () => {
                const r = await checkPrices(w);
                setCheckNote(r.check.error ? `Couldn't get a price: ${r.check.error}` : `Price checked · ${r.check.used}/${r.check.budget} searches this month.`);
                return r;
              })} />)}
          </div>
        )}
        {plans.length > SHOWN_BREAKS && (
          <button onClick={() => setShowAll(!showAll)} className="text-sm self-start cursor-pointer -mt-2" style={{ color: 'var(--color-accent)' }}>
            {showAll ? 'Show fewer' : `Show ${plans.length - SHOWN_BREAKS} more break${plans.length - SHOWN_BREAKS === 1 ? '' : 's'}`}
          </button>
        )}

        {data && (
          <div ref={wishlistRef} className="flex flex-col gap-3 mt-2">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold flex-1" style={text}>Wishlist</h2>
              {adding === null && (
                <button onClick={() => setAdding('')} className="text-sm inline-flex items-center gap-1 cursor-pointer" style={{ color: 'var(--color-accent)' }}>
                  <Plus size={15} aria-hidden /> Add a place
                </button>
              )}
            </div>
            {adding !== null && (
              <WishForm key={adding} seasons={data.seasons} initialSeason={adding} busy={busy}
                onAdd={(w) => void change(() => addWish(w))} onCancel={() => setAdding(null)} />
            )}
            {data.wishlist.length > 0 ? (
              <ul className="rounded-xl px-4 py-1" style={card} aria-label="Wishlist places">
                {data.wishlist.map((w) => (
                  <WishRow key={w.place} wish={w} busy={busy} onRemove={() => void change(() => removeWish(w.place))} />
                ))}
              </ul>
            ) : adding === null && (
              <p className="text-sm" style={muted}>No places yet. Add somewhere you'd like to go, and SHIELD matches it to each break.</p>
            )}
          </div>
        )}

        {data && <p className="text-xs" style={muted}>{data.note}</p>}
      </div>
    </div>
  );
}
