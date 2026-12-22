import { useCallback, useEffect, useState } from 'react';
import { CalendarDays, ChevronDown, ChevronUp, Mail, RefreshCw, Sparkles, SquareCheck } from 'lucide-react';
import { fetchAreas } from '../lib/api';
import type { AreasResponse, LifeArea } from '../lib/api';
import { dayLabel, title, upcoming } from '../lib/areas';
import type { UpcomingItem } from '../lib/areas';

const SHOWN = 4;

const KIND_ICON: Record<UpcomingItem['kind'], typeof CalendarDays> = {
  special: Sparkles,
  duty: SquareCheck,
  event: CalendarDays,
};

function Count({ n, label }: { n: number; label: string }) {
  if (!n) return null;
  return (
    <span className="text-[11px] rounded-full px-2 py-0.5 whitespace-nowrap" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }}>
      {n} {label}
    </span>
  );
}

export function AreaCard({ area, today }: { area: LifeArea; today: string }) {
  const [open, setOpen] = useState(false);
  const items = upcoming(area);
  const unread = area.mail.filter((m) => m.unread).length;
  const shownItems = open ? items : items.slice(0, SHOWN);
  const shownMail = open ? area.mail : area.mail.slice(0, 2);
  const more = items.length - shownItems.length + area.mail.length - shownMail.length;
  return (
    <section
      aria-label={title(area.area)}
      className="rounded-xl p-4 flex flex-col gap-3"
      style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' }}
    >
      <div>
        <h2 className="text-base font-semibold" style={{ color: 'var(--color-text)' }}>{title(area.area)}</h2>
        <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
          {area.members.length ? area.members.join(', ') : area.description}
        </p>
        <div className="flex flex-wrap gap-1.5 mt-2">
          <Count n={area.special_days.length} label={area.special_days.length === 1 ? 'special day' : 'special days'} />
          <Count n={area.responsibilities.length} label="to do" />
          <Count n={area.events.length} label={area.events.length === 1 ? 'event' : 'events'} />
          <Count n={area.mail.length} label={unread ? `email${area.mail.length === 1 ? '' : 's'}, ${unread} unread` : area.mail.length === 1 ? 'email' : 'emails'} />
        </div>
      </div>

      {shownItems.length > 0 && (
        <ul className="flex flex-col gap-1.5" aria-label={`Coming up in ${area.area}`}>
          {shownItems.map((item, i) => {
            const Icon = KIND_ICON[item.kind];
            return (
              <li key={`${item.day}-${i}`} className="flex gap-2 text-sm" style={{ color: 'var(--color-text)' }}>
                <Icon size={14} className="mt-0.5 shrink-0" style={{ color: item.kind === 'special' ? 'var(--color-warning)' : 'var(--color-accent)' }} />
                <span className="shrink-0 w-[5.5rem] text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
                  {dayLabel(item.day, today)}{item.time && ` ${item.time}`}
                </span>
                <span className="min-w-0 break-words">{item.text}</span>
              </li>
            );
          })}
        </ul>
      )}

      {shownMail.length > 0 && (
        <ul className="flex flex-col gap-1.5" aria-label={`Recent mail in ${area.area}`}>
          {shownMail.map((m) => (
            <li key={m.message_id} className="flex gap-2 text-sm" style={{ color: 'var(--color-text)' }}>
              <Mail size={14} className="mt-0.5 shrink-0" style={{ color: 'var(--color-text-secondary)' }} />
              <span className="shrink-0 w-[5.5rem] text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
                {dayLabel(m.received.slice(0, 10), today)}
              </span>
              <span className="min-w-0 break-words">
                <span style={{ fontWeight: m.unread ? 600 : 400 }}>{m.subject || '(no subject)'}</span>
                <span style={{ color: 'var(--color-text-secondary)' }}> · {m.who}</span>
              </span>
            </li>
          ))}
        </ul>
      )}

      {(more > 0 || open) && (
        <button
          className="self-start text-xs flex items-center gap-1 cursor-pointer"
          style={{ color: 'var(--color-accent)' }}
          onClick={() => setOpen(!open)}
          aria-expanded={open}
        >
          {open ? <><ChevronUp size={13} /> Show less</> : <><ChevronDown size={13} /> {more} more</>}
        </button>
      )}
      {area.problems.map((p) => (
        <p key={p} className="text-xs" style={{ color: 'var(--color-warning)' }}>{p}</p>
      ))}
    </section>
  );
}

export function AreasPage() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<AreasResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setData(await fetchAreas(days));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => { void load(); }, [load]);

  const busy = data?.areas.filter((a) => !a.empty) ?? [];
  const quiet = data?.areas.filter((a) => a.empty) ?? [];

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-4xl mx-auto px-4 py-8 flex flex-col gap-5">
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>Areas</h1>
            <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
              Each part of life in one place: special days, what you're handling, linked events and recent mail.
              Read on your Mac from about-me, Calendar and Mail.
            </p>
          </div>
          <button
            onClick={() => void load()}
            aria-label="Refresh"
            className="p-2 rounded-lg cursor-pointer shrink-0"
            style={{ color: 'var(--color-text-secondary)', background: 'var(--color-bg-secondary)' }}
          >
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>

        <div className="flex gap-1.5" role="group" aria-label="How far ahead">
          {[7, 14, 30].map((n) => (
            <button
              key={n}
              onClick={() => setDays(n)}
              aria-pressed={days === n}
              className="text-xs rounded-full px-3 py-1.5 cursor-pointer"
              style={days === n
                ? { background: 'var(--color-accent)', color: '#fff' }
                : { background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
            >
              Next {n} days
            </button>
          ))}
        </div>

        {error && <p className="text-sm" style={{ color: 'var(--color-error, #c0392b)' }}>Couldn't load areas: {error}</p>}

        {data && !data.about_me && (
          <p className="text-sm rounded-xl p-4" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)' }}>
            Areas come from your about-me file. Run <code>shield about init</code> on the Mac, fill in who's who and what you're
            responsible for, and this page fills itself.
          </p>
        )}

        {data && data.about_me && busy.length === 0 && (
          <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>Nothing in any area for the next {data.days} days.</p>
        )}

        <div className="grid gap-4 grid-cols-1 md:grid-cols-2">
          {busy.map((area) => <AreaCard key={area.area} area={area} today={data!.today} />)}
        </div>

        {data && data.about_me && quiet.length > 0 && (
          <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
            Nothing coming up in {quiet.map((a) => a.area).join(', ')}.
          </p>
        )}
      </div>
    </div>
  );
}
