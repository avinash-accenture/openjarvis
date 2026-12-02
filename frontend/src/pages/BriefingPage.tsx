import { useCallback, useEffect, useState } from 'react';
import { CheckCircle, Clock, Play, XCircle } from 'lucide-react';
import { BriefingCard } from '../components/Chat/BriefingCard';
import { fetchBriefingStatus, runBriefingNow, setBriefingTime } from '../lib/api';
import type { BriefingStatus } from '../lib/api';

function when(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

export function BriefingPage() {
  const [status, setStatus] = useState<BriefingStatus | null>(null);
  const [time, setTime] = useState('09:10');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const s = await fetchBriefingStatus();
      setStatus(s);
      setTime(s.time);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 15000);
    return () => clearInterval(id);
  }, [load]);

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setMessage('');
    try {
      await fn();
      setMessage(done);
      load();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const last = status?.last;
  const card = { border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' };

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-4 py-8 flex flex-col gap-6">
        <div>
          <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>Daily briefing</h1>
          <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Your calendar, birthdays and important mail, read to you in Serena’s voice. Built from your data on the Mac.
          </p>
        </div>

        <BriefingCard />

        <section className="rounded-xl p-4 flex flex-col gap-3" style={card}>
          <div className="flex items-center gap-2 text-sm" style={{ color: 'var(--color-text)' }}>
            <Clock size={15} style={{ color: 'var(--color-accent)' }} />
            {status?.scheduled ? 'Runs every day at' : 'Not scheduled yet. Set a time:'}
            <input
              type="time"
              value={time}
              onChange={(e) => setTime(e.target.value)}
              className="rounded-md px-2 py-1 text-sm"
              style={{ background: 'var(--color-bg)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
            />
            <button
              disabled={busy || time === status?.time && !!status?.scheduled}
              onClick={() => act(() => setBriefingTime(time), `Briefing set for ${time} every day.`)}
              className="text-xs font-semibold rounded-lg px-3 py-1.5 cursor-pointer disabled:opacity-40"
              style={{ background: 'var(--color-accent)', color: '#fff' }}
            >
              Save
            </button>
          </div>
          {last && (
            <div className="flex items-start gap-2 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
              {last.ok ? <CheckCircle size={14} style={{ color: 'var(--color-success, #16a34a)' }} /> : <XCircle size={14} style={{ color: 'var(--color-error)' }} />}
              <span>
                Last run {when(last.finished || last.started)}: {last.ok ? 'OK' : 'failed'}
                {last.word_count ? ` · ${last.word_count} words` : ''}
                {!last.ok && last.problems?.length ? ` — ${last.problems.join('; ')}` : ''}
              </span>
            </div>
          )}
          <button
            disabled={busy}
            onClick={() => act(runBriefingNow, 'Making a new briefing. It takes a few minutes; the Mac shows a notification when it’s ready.')}
            className="self-start flex items-center gap-1.5 text-xs font-semibold rounded-lg px-3 py-2 cursor-pointer disabled:opacity-40"
            style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
          >
            <Play size={13} /> Make a new briefing now
          </button>
          {message && <div className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{message}</div>}
        </section>
      </div>
    </div>
  );
}
