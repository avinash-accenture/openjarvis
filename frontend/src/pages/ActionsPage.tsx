import { useCallback, useEffect, useState } from 'react';
import { fetchShieldActions } from '../lib/api';
import type { ShieldAction } from '../lib/api';
import { ActionCard } from '../components/ActionCard';

export function ActionsPage() {
  const [open, setOpen] = useState<ShieldAction[]>([]);
  const [history, setHistory] = useState<ShieldAction[]>([]);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const [o, h] = await Promise.all([fetchShieldActions('open'), fetchShieldActions('closed')]);
      setOpen(o);
      setHistory(h);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [load]);

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-4 py-8 flex flex-col gap-6">
        <div>
          <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>Actions</h1>
          <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            SHIELD can prepare emails, calendar changes and reminders, but nothing happens until you approve it here.
            Saying “yes” in the chat does not approve anything.
          </p>
        </div>
        {error && <div className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</div>}

        <section className="flex flex-col gap-3">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Waiting for you ({open.length})</h2>
          {open.length === 0 ? (
            <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>Nothing to approve.</div>
          ) : (
            open.map((a) => <ActionCard key={a.id} action={a} onChange={() => load()} />)
          )}
        </section>

        <section className="flex flex-col gap-3">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Recent</h2>
          {history.length === 0 ? (
            <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>No finished actions yet.</div>
          ) : (
            history.map((a) => <ActionCard key={a.id} action={a} />)
          )}
        </section>
      </div>
    </div>
  );
}
