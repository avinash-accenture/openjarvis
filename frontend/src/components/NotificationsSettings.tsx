import { useCallback, useEffect, useState } from 'react';
import { Bell, BellOff, Send } from 'lucide-react';
import { overview, sendTest, turnOff, turnOn, unsupportedReason } from '../lib/notifications';
import type { NotificationOverview } from '../lib/notifications';

const button = 'flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer disabled:opacity-40';

export function NotificationsSettings() {
  const [info, setInfo] = useState<NotificationOverview | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const blocked = unsupportedReason();

  const load = useCallback(async () => {
    try {
      setInfo(await overview());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await fn();
      setMessage(done);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const on = Boolean(info?.this_device);
  const what = info
    ? [info.settings.approvals && 'something waits for your approval', info.settings.briefing && 'the morning briefing is ready (or fails)']
        .filter(Boolean)
        .join(' and ')
    : '';

  return (
    <div className="rounded-xl p-5" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
      <h3 className="text-sm font-semibold mb-1" style={{ color: 'var(--color-text)' }}>Notifications</h3>
      <p className="text-xs mb-4" style={{ color: 'var(--color-text-tertiary)' }}>
        {what ? `Sam tells this device when ${what}. ` : ''}
        Messages are encrypted for this device; Apple’s push service carries them but can’t read them.
      </p>
      {blocked ? (
        <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>{blocked}</p>
      ) : info?.problem ? (
        <p className="text-sm" style={{ color: 'var(--color-error)' }}>{info.problem}</p>
      ) : (
        <div className="flex flex-wrap gap-2 items-center">
          {on ? (
            <button className={button} disabled={busy} onClick={() => run(turnOff, 'Notifications are off on this device.')} style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}>
              <BellOff size={12} /> Turn off on this device
            </button>
          ) : (
            <button className={button} disabled={busy || !info?.public_key} onClick={() => run(() => turnOn(info!.public_key), 'Notifications are on. Try “Send a test”.')} style={{ background: 'var(--color-accent)', color: '#fff' }}>
              <Bell size={12} /> Turn on for this device
            </button>
          )}
          {(info?.devices.length ?? 0) > 0 && (
            <button
              className={button}
              disabled={busy}
              onClick={() =>
                run(async () => {
                  const { results } = await sendTest();
                  const failed = results.filter((r) => !r.ok);
                  if (failed.length) throw new Error(failed.map((r) => `${r.name}: ${r.error}`).join('; '));
                }, 'Test sent.')
              }
              style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
            >
              <Send size={12} /> Send a test
            </button>
          )}
        </div>
      )}
      {(info?.devices.length ?? 0) > 0 && (
        <div className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
          On for: {info!.devices.map((d) => d.name + (d.last_error ? ` (last error: ${d.last_error})` : '')).join(', ')}
        </div>
      )}
      {message && <div className="text-xs mt-2" style={{ color: 'var(--color-text)' }}>{message}</div>}
      {error && <div className="text-xs mt-2" style={{ color: 'var(--color-error)' }}>{error}</div>}
    </div>
  );
}
