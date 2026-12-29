import { useCallback, useEffect, useState } from 'react';
import { Check, ChevronDown, ChevronUp, FileCheck, Minus, RefreshCw } from 'lucide-react';
import { fetchGreenCard, markGreenCardItem } from '../lib/api';
import type { GreenCardItem, GreenCardPerson, GreenCardPetition, GreenCardResponse } from '../lib/api';
import { cutoffLabel, finalVerdict, isDone, shortMonth, verdict, who } from '../lib/greencard';
import type { Verdict } from '../lib/greencard';

const TONE: Record<Verdict['tone'], string> = {
  good: 'var(--color-success, #1e7e34)',
  wait: 'var(--color-text-secondary)',
  off: 'var(--color-warning)',
  unknown: 'var(--color-text-secondary)',
};
const SHOWN_STEPS = 6;

const card = { border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' };
const muted = { color: 'var(--color-text-secondary)' };
const text = { color: 'var(--color-text)' };

export function PetitionCard({ petition }: { petition: GreenCardPetition }) {
  const [open, setOpen] = useState(false);
  const [final, setFinal] = useState(false);
  const p = petition;
  const history = final ? p.final_timeline ?? [] : p.timeline;
  const steps = open ? history : history.slice(-SHOWN_STEPS);
  const outlook = final ? p.final_projection : p.projection;
  const missing = !p.priority_date || !p.category;
  return (
    <section aria-label={`Where ${who(p.whose)} stand${p.whose === 'me' ? '' : 's'}`} className="rounded-xl p-4 flex flex-col gap-3" style={card}>
      <div>
        <h2 className="text-base font-semibold" style={text}>{p.subject || 'I-140'}</h2>
        <p className="text-xs mt-0.5" style={muted}>
          {who(p.whose)} · {missing ? 'needs its priority date and category' : `priority date ${cutoffLabel(p.priority_date)}`}
          {p.country && ` · chargeability ${p.country}`}
        </p>
      </div>
      {missing && (
        <p className="text-sm" style={text}>
          On your Mac: <code>shield records edit {p.id} priority_date=YYYY-MM-DD category=EB-2</code>
        </p>
      )}
      {p.standing.length > 0 && (
        <ul className="flex flex-col gap-1.5" aria-label="This month and next">
          {p.standing.map((s) => {
            const v = verdict(s);
            const f = finalVerdict(s);
            return (
              <li key={s.month} className="flex flex-col gap-0.5 text-sm" style={text}>
                <span className="font-medium">{s.month}</span>
                <span className="flex items-baseline gap-2 text-xs">
                  <span style={muted}>File · {s.chart} · cutoff {cutoffLabel(s.cutoff)}</span>
                  <span className="font-semibold ml-auto whitespace-nowrap" style={{ color: TONE[v.tone] }}>{v.label}</span>
                </span>
                <span className="flex items-baseline gap-2 text-xs">
                  <span style={muted}>
                    Approval · Final Action Dates · {s.final_cutoff ? `cutoff ${cutoffLabel(s.final_cutoff)}` : (s.final_status || 'not read yet')}
                  </span>
                  <span className="font-semibold ml-auto whitespace-nowrap" style={{ color: TONE[f.tone] }}>{f.label}</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {!missing && p.standing.length === 0 && (
        <p className="text-sm" style={muted}>The Visa Bulletin hasn't been read on your Mac yet. It's checked every 6 hours, or run <code>shield chief refresh</code>.</p>
      )}
      {outlook?.text && <p className="text-sm" style={text}>{outlook.text}</p>}
      {(p.timeline.length > 0 || (p.final_timeline?.length ?? 0) > 0) && (
        <div>
          <div className="flex items-center gap-2 mb-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide flex-1" style={muted}>
              {final ? 'Final Action Dates by month' : 'Filing cutoff by month'}
            </h3>
            <div role="group" aria-label="Which chart" className="flex rounded-md overflow-hidden text-xs" style={{ border: '1px solid var(--color-border)' }}>
              {([['Filing', false], ['Final action', true]] as const).map(([label, value]) => (
                <button key={label} aria-pressed={final === value} onClick={() => { setFinal(value); setOpen(false); }}
                  className="px-2 py-0.5 cursor-pointer"
                  style={{ background: final === value ? 'var(--color-accent)' : 'transparent', color: final === value ? '#fff' : 'var(--color-text-secondary)' }}>
                  {label}
                </button>
              ))}
            </div>
          </div>
          {history.length === 0 && <p className="text-xs" style={muted}>No months read yet.</p>}
          <ul className="flex flex-col gap-1" aria-label={final ? 'Final Action Dates by month' : 'Filing cutoff by month'}>
            {steps.map((st) => (
              <li key={st.month} className="grid grid-cols-[4.5rem_6rem_1fr] gap-2 text-xs" style={text}>
                <span title={st.month}>{shortMonth(st.month)}</span>
                <span className="font-medium">{cutoffLabel(st.cutoff)}</span>
                <span style={muted}>{st.moved}</span>
              </li>
            ))}
          </ul>
          {history.length > SHOWN_STEPS && (
            <button className="mt-1.5 text-xs flex items-center gap-1 cursor-pointer" style={{ color: 'var(--color-accent)' }}
              onClick={() => setOpen(!open)} aria-expanded={open}>
              {open ? <><ChevronUp size={13} /> Fewer months</> : <><ChevronDown size={13} /> {history.length - SHOWN_STEPS} earlier months</>}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

function ItemRow({ item, busy, onMark }: { item: GreenCardItem; busy: boolean; onMark: (status: 'ready' | 'todo' | 'not needed') => void }) {
  const done = isDone(item.status);
  const locked = item.status === 'on file';
  const Icon = item.status === 'not needed' ? Minus : locked ? FileCheck : Check;
  return (
    <li className="flex gap-2.5 text-sm" style={text}>
      <button
        role="checkbox"
        aria-checked={done}
        aria-label={item.text}
        disabled={busy || locked}
        onClick={() => onMark(done ? 'todo' : 'ready')}
        className="mt-0.5 w-5 h-5 shrink-0 rounded flex items-center justify-center cursor-pointer disabled:cursor-default"
        style={{ border: `1.5px solid ${done ? 'var(--color-accent)' : 'var(--color-border)'}`, background: done ? 'var(--color-accent)' : 'transparent', color: '#fff' }}
      >
        {done && <Icon size={13} />}
      </button>
      <span className="min-w-0 flex-1">
        <span style={{ textDecoration: item.status === 'not needed' ? 'line-through' : undefined, color: done ? 'var(--color-text-secondary)' : undefined }}>
          {item.text}{item.optional && !/if applicable/i.test(item.text) && ' (if applicable)'}
        </span>
        {item.why && <span className="block text-xs" style={muted}>{item.why}</span>}
        {item.status === 'todo' && item.prepare && <span className="block text-xs" style={muted}>Prepare: {item.prepare}</span>}
      </span>
      {item.status === 'todo' && item.optional && (
        <button className="text-xs shrink-0 self-start cursor-pointer" style={{ color: 'var(--color-accent)' }} disabled={busy}
          onClick={() => onMark('not needed')}>
          Not needed
        </button>
      )}
    </li>
  );
}

export function ChecklistCard({ person, busy = '', onMark = () => {} }: {
  person: GreenCardPerson; busy?: string; onMark?: (whose: string, item: string, status: 'ready' | 'todo' | 'not needed') => void;
}) {
  const pct = person.total ? Math.round((person.ready / person.total) * 100) : 0;
  return (
    <section aria-label={`Checklist for ${who(person.whose)}`} className="rounded-xl p-4 flex flex-col gap-3" style={card}>
      <div>
        <h2 className="text-base font-semibold" style={text}>{who(person.whose)}</h2>
        <p className="text-xs mt-0.5" style={muted}>
          {person.role === 'principal' ? 'Principal applicant' : 'Family member'} · {person.ready} of {person.total} ready
        </p>
        <div className="h-1.5 rounded-full mt-2 overflow-hidden" style={{ background: 'var(--color-bg-tertiary)' }}
          role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${who(person.whose)}: ${pct}% ready`}>
          <div className="h-full rounded-full" style={{ width: `${pct}%`, background: 'var(--color-accent)' }} />
        </div>
      </div>
      <ul className="flex flex-col gap-2.5">
        {person.items.map((item) => (
          <ItemRow key={item.id} item={item} busy={busy === `${person.whose}/${item.id}`}
            onMark={(status) => onMark(person.whose, item.id, status)} />
        ))}
      </ul>
    </section>
  );
}

export function GreenCardPage() {
  const [data, setData] = useState<GreenCardResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setData(await fetchGreenCard(24));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const mark = async (whose: string, item: string, status: 'ready' | 'todo' | 'not needed') => {
    setBusy(`${whose}/${item}`);
    setError('');
    try {
      const fresh = await markGreenCardItem(whose, item, status);
      setData({ ...fresh, petitions: data?.petitions ?? fresh.petitions });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-4xl mx-auto px-4 py-8 flex flex-col gap-5">
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-semibold" style={text}>Green card</h1>
            <p className="text-sm mt-1" style={muted}>
              Your I-140, the Visa Bulletin chart USCIS designates for filing, and what to prepare for the I-485.
              Read on your Mac from records and USCIS's official pages.
            </p>
          </div>
          <button onClick={() => void load()} aria-label="Refresh" className="p-2 rounded-lg cursor-pointer shrink-0"
            style={{ color: 'var(--color-text-secondary)', background: 'var(--color-bg-secondary)' }}>
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>

        {error && <p className="text-sm" style={{ color: 'var(--color-error, #c0392b)' }}>{error}</p>}

        {data && data.petitions.length === 0 && (
          <section className="rounded-xl p-4 text-sm" style={{ ...card, ...text }}>
            No I-140 in records yet. On your Mac:{' '}
            <code>shield records add i140 --whose me --category EB-2 --priority-date YYYY-MM-DD --country &lt;country of birth&gt;</code>
          </section>
        )}

        {data && data.petitions.length > 0 && (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              {data.petitions.map((p) => <PetitionCard key={p.id} petition={p} />)}
            </div>
            <p className="text-xs -mt-2" style={muted}>
              {data.checked_at ? `Checked ${data.checked_at.slice(0, 16).replace('T', ' ')}. ` : ''}{data.rules.when}
            </p>
          </>
        )}

        {data && data.people.length > 0 && (
          <>
            <h2 className="text-base font-semibold mt-2" style={text}>I-485 checklist</h2>
            <div className="grid gap-4 md:grid-cols-2">
              {data.people.map((person) => <ChecklistCard key={person.whose} person={person} busy={busy} onMark={mark} />)}
            </div>
            {data.not_filing.length > 0 && (
              <p className="text-xs" style={muted}>
                Not filing (US citizen{data.not_filing.length > 1 ? 's' : ''}): {data.not_filing.map(who).join(', ')}.
              </p>
            )}
            <p className="text-xs" style={muted}>{data.rules.checklist}</p>
          </>
        )}

        {data && <p className="text-xs" style={muted}>{data.note}</p>}
      </div>
    </div>
  );
}
