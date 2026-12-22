import { useState } from 'react';
import { AlertTriangle, Calendar, CheckCircle, Clock, Mail, Bell, XCircle, HelpCircle, UserPen } from 'lucide-react';
import { approveShieldAction, cancelShieldAction } from '../lib/api';
import type { ShieldAction } from '../lib/api';

const ICONS: Record<string, typeof Mail> = {
  email_draft: Mail,
  email_send: Mail,
  calendar_create: Calendar,
  calendar_update: Calendar,
  reminder_create: Bell,
  about_change: UserPen,
};

const STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: 'Waiting for you', color: 'var(--color-warning)' },
  executing: { label: 'Running…', color: 'var(--color-accent)' },
  done: { label: 'Done', color: 'var(--color-success, #16a34a)' },
  failed: { label: 'Failed — nothing happened', color: 'var(--color-error)' },
  unknown: { label: 'Interrupted — check before retrying', color: 'var(--color-error)' },
  cancelled: { label: 'Cancelled', color: 'var(--color-text-secondary)' },
  expired: { label: 'Expired', color: 'var(--color-text-secondary)' },
};

function when(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function Row({ label, value }: { label: string; value?: string }) {
  if (!value) return null;
  return (
    <div className="flex gap-2 text-xs">
      <span className="w-16 shrink-0" style={{ color: 'var(--color-text-secondary)' }}>{label}</span>
      <span className="break-words min-w-0" style={{ color: 'var(--color-text)' }}>{value}</span>
    </div>
  );
}

function Details({ action }: { action: ShieldAction }) {
  const p = action.payload || {};
  if (action.kind === 'email_draft' || action.kind === 'email_send') {
    return (
      <div className="flex flex-col gap-1">
        <Row label="To" value={(p.to || []).join(', ')} />
        <Row label="Cc" value={(p.cc || []).join(', ')} />
        <Row label="Subject" value={p.subject || '(no subject)'} />
        <pre
          className="mt-1 text-xs whitespace-pre-wrap break-words rounded-lg p-2 max-h-48 overflow-y-auto"
          style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)', fontFamily: 'inherit' }}
        >
          {p.body}
        </pre>
      </div>
    );
  }
  if (action.kind === 'calendar_create') {
    return (
      <div className="flex flex-col gap-1">
        <Row label="Title" value={p.title} />
        <Row label="Starts" value={p.all_day ? `${when(p.start)} (all day)` : when(p.start)} />
        <Row label="Ends" value={p.all_day ? '' : when(p.end)} />
        <Row label="Where" value={p.location} />
        <Row label="Calendar" value={p.calendar} />
        <Row label="Notes" value={p.notes} />
      </div>
    );
  }
  if (action.kind === 'calendar_update') {
    const changes = p.changes || {};
    const before = p.before || {};
    const show = (k: string, v: string) => (k === 'start' || k === 'end' ? when(v) : v);
    return (
      <div className="flex flex-col gap-1">
        <Row label="Event" value={`${p.target?.title || ''} — ${when(p.target?.start)}`} />
        {Object.keys(changes).map((k) => (
          <Row key={k} label={k} value={before[k] !== undefined ? `${show(k, before[k])} → ${show(k, changes[k])}` : show(k, changes[k])} />
        ))}
      </div>
    );
  }
  if (action.kind === 'reminder_create') {
    return (
      <div className="flex flex-col gap-1">
        <Row label="Reminder" value={p.title} />
        <Row label="Due" value={when(p.due)} />
        <Row label="List" value={p.list} />
        <Row label="Notes" value={p.notes} />
      </div>
    );
  }
  if (action.kind === 'about_change') {
    return (
      <div className="flex flex-col gap-1">
        <Row label="Change" value={p.description} />
        <div className="text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>
          {p.remove ? 'Taken out of about-me.toml (a backup is kept):' : 'Added to the end of about-me.toml (a backup is kept):'}
        </div>
        <pre
          className="text-xs whitespace-pre-wrap break-words rounded-lg p-2"
          style={{
            background: 'var(--color-bg-tertiary)',
            color: 'var(--color-text)',
            textDecoration: p.remove ? 'line-through' : undefined,
          }}
        >
          {p.remove || p.block}
        </pre>
      </div>
    );
  }
  return <pre className="text-xs whitespace-pre-wrap">{JSON.stringify(p, null, 2)}</pre>;
}

/** One proposed action with its full content, warnings and the decision buttons. */
export function ActionCard({ action, onChange }: { action: ShieldAction; onChange?: (a: ShieldAction) => void }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const Icon = ICONS[action.kind] || HelpCircle;
  const status = STATUS[action.status] || { label: action.status, color: 'var(--color-text-secondary)' };
  const open = action.status === 'pending' || action.status === 'failed';
  const verb = action.kind === 'email_send' ? 'Send' : action.kind === 'email_draft' ? 'Open draft' : 'Approve';

  const decide = async (approve: boolean) => {
    setBusy(true);
    setProblem('');
    try {
      const updated = approve ? await approveShieldAction(action) : await cancelShieldAction(action.id);
      onChange?.(updated);
      setConfirming(false);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl p-3 flex flex-col gap-2" style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' }}>
      <div className="flex items-start gap-2">
        <Icon size={16} className="mt-0.5 shrink-0" style={{ color: 'var(--color-accent)' }} />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>{action.label}</div>
          <div className="text-[11px]" style={{ color: status.color }}>{status.label} · {action.id}</div>
        </div>
      </div>

      <Details action={action} />

      {action.warnings?.length > 0 && (
        <div className="flex flex-col gap-1 rounded-lg p-2" style={{ background: 'color-mix(in srgb, var(--color-warning) 12%, transparent)' }}>
          {action.warnings.map((w) => (
            <div key={w} className="flex gap-1.5 text-xs" style={{ color: 'var(--color-text)' }}>
              <AlertTriangle size={13} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {action.provenance?.question && (
        <div className="text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>
          You asked: “{action.provenance.question}”
        </div>
      )}
      {action.result && <div className="text-xs flex gap-1.5" style={{ color: 'var(--color-text)' }}><CheckCircle size={13} className="mt-0.5" /> {action.result}</div>}
      {action.error && <div className="text-xs" style={{ color: 'var(--color-error)' }}>{action.error}</div>}
      {problem && <div className="text-xs" style={{ color: 'var(--color-error)' }}>{problem}</div>}

      {open && !confirming && (
        <div className="flex gap-2">
          <button
            disabled={busy}
            onClick={() => setConfirming(true)}
            className="flex-1 text-xs font-semibold rounded-lg py-2 cursor-pointer"
            style={{ background: 'var(--color-accent)', color: '#fff' }}
          >
            {action.status === 'failed' ? `Try again: ${verb}` : verb}
          </button>
          <button
            disabled={busy}
            onClick={() => decide(false)}
            className="flex-1 text-xs font-semibold rounded-lg py-2 cursor-pointer flex items-center justify-center gap-1"
            style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
          >
            <XCircle size={13} /> Cancel
          </button>
        </div>
      )}
      {open && confirming && (
        <div className="flex flex-col gap-2">
          <div className="text-xs font-medium" style={{ color: 'var(--color-text)' }}>
            {action.kind === 'email_send' ? 'Send this email now? It cannot be unsent.' : 'Carry this out now?'}
          </div>
          <div className="flex gap-2">
            <button
              disabled={busy}
              onClick={() => decide(true)}
              className="flex-1 text-xs font-semibold rounded-lg py-2 cursor-pointer"
              style={{ background: 'var(--color-accent)', color: '#fff' }}
            >
              {busy ? 'Working…' : `Yes, ${verb.toLowerCase()}`}
            </button>
            <button
              disabled={busy}
              onClick={() => setConfirming(false)}
              className="flex-1 text-xs font-semibold rounded-lg py-2 cursor-pointer"
              style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
            >
              Back
            </button>
          </div>
        </div>
      )}
      {action.status === 'pending' && (
        <div className="text-[10px] flex items-center gap-1" style={{ color: 'var(--color-text-secondary)' }}>
          <Clock size={10} /> Expires {when(action.expires_at)}
        </div>
      )}
    </div>
  );
}
