import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { useNavigate } from 'react-router';
import { fetchShieldActions } from '../lib/api';
import type { ShieldAction } from '../lib/api';
import { ActionCard } from './ActionCard';

/** Actions waiting for your approval. Opens by itself when a new one arrives. */
export function ApprovalBell() {
  const [actions, setActions] = useState<ShieldAction[]>([]);
  const [open, setOpen] = useState(false);
  const known = useRef<Set<string>>(new Set());
  const first = useRef(true);
  const containerRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      const items = await fetchShieldActions('open');
      const fresh = items.some((a) => !known.current.has(a.id));
      items.forEach((a) => known.current.add(a.id));
      setActions(items);
      if (fresh && !first.current) setOpen(true);
      first.current = false;
    } catch {
      // server not reachable yet
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 4000);
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  const update = (changed: ShieldAction) => {
    setActions((prev) => prev.map((a) => (a.id === changed.id ? changed : a)));
    // Finished cards stay visible briefly so the result can be read.
    setTimeout(load, 6000);
  };

  const waiting = actions.filter((a) => a.status === 'pending' || a.status === 'failed').length;

  return (
    <div ref={containerRef} className="fixed top-2 right-3 z-40">
      <button
        onClick={() => setOpen((o) => !o)}
        className="relative p-2 rounded-lg transition-colors cursor-pointer"
        title="Actions waiting for your approval"
        aria-label={`Actions waiting for approval: ${waiting}`}
        style={{
          color: waiting > 0 ? 'var(--color-text)' : 'var(--color-text-secondary)',
          background: open ? 'var(--color-bg-tertiary)' : waiting > 0 ? 'color-mix(in srgb, var(--color-warning) 12%, transparent)' : 'transparent',
        }}
      >
        <Bell size={17} />
        {waiting > 0 && (
          <span
            className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 flex items-center justify-center rounded-full text-[10px] font-bold px-1 leading-none"
            style={{ background: 'var(--color-warning)', color: '#fff' }}
          >
            {waiting > 99 ? '99+' : waiting}
          </span>
        )}
      </button>

      {open && (
        <div
          className="absolute right-0 top-full mt-1 rounded-xl shadow-2xl overflow-hidden flex flex-col"
          style={{
            width: 'min(380px, calc(100vw - 24px))',
            maxHeight: '75vh',
            background: 'var(--color-bg)',
            border: '1px solid var(--color-border)',
          }}
        >
          <div className="flex items-center justify-between px-4 py-3 shrink-0" style={{ borderBottom: '1px solid var(--color-border)' }}>
            <span className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Waiting for your approval</span>
            <button
              className="text-xs cursor-pointer"
              style={{ color: 'var(--color-accent)' }}
              onClick={() => {
                setOpen(false);
                navigate('/actions');
              }}
            >
              All actions
            </button>
          </div>
          <div className="overflow-y-auto flex-1 p-3 flex flex-col gap-3">
            {actions.length === 0 ? (
              <div className="text-xs text-center py-6" style={{ color: 'var(--color-text-secondary)' }}>
                Nothing to approve. When you ask SHIELD to send an email, add an event or set a reminder, it waits here for you.
              </div>
            ) : (
              actions.map((a) => <ActionCard key={a.id} action={a} onChange={update} />)
            )}
          </div>
        </div>
      )}
    </div>
  );
}
