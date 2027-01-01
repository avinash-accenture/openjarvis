import { useEffect, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { useAppStore } from '../lib/store';
import { checkHealth } from '../lib/api';
import { loadSaved } from '../lib/lists';

/**
 * Opened with no connection on the start page, and lists are saved on this
 * phone: go straight to them (in a shop, that's what the app is opened for).
 */
export function offlineStart(path: string, reachable: boolean | null, hasSaved: boolean): boolean {
  return reachable === false && hasSaved && (path === '/' || path === '');
}

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const [apiReachable, setApiReachable] = useState<boolean | null>(null);

  useEffect(() => {
    const check = () => checkHealth().then(setApiReachable);
    check();
    const interval = setInterval(check, 30000);
    const onFocus = () => check();
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
    };
  }, []);

  const navigate = useNavigate();
  const path = useLocation().pathname;
  // On Lists the saved copy is shown offline, so say so calmly instead of an error.
  const onLists = path.startsWith('/lists');
  const hasSaved = apiReachable === false && loadSaved() !== null;
  const started = useRef(false);
  useEffect(() => {
    if (apiReachable === null || started.current) return;
    started.current = true;  // only when the app opens, never later
    if (offlineStart(path, apiReachable, hasSaved)) navigate('/lists', { replace: true });
  }, [apiReachable]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="flex flex-col h-full w-full overflow-hidden relative" style={{ paddingTop: '3px' }}>
      <div className="hud-backdrop" aria-hidden="true" />
      <SystemPulse apiReachable={apiReachable} />
      <ApprovalBell />

      {/* Health check banner */}
      {apiReachable === false && onLists && (
        <div className="flex items-center gap-3 px-4 py-2 text-sm shrink-0" role="status"
          style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)' }}>
          <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: '#f59e0b' }} />
          <span>Offline · your saved lists are shown</span>
        </div>
      )}
      {apiReachable === false && !onLists && hasSaved && (
        <div className="flex items-center gap-3 px-4 py-2 text-sm shrink-0" role="status"
          style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)' }}>
          <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: '#f59e0b' }} />
          <span>Offline · your lists are saved on this phone</span>
          <button onClick={() => navigate('/lists')} className="text-sm underline cursor-pointer ml-auto shrink-0"
            style={{ color: 'var(--color-accent)' }}>
            Open Lists
          </button>
        </div>
      )}
      {apiReachable === false && !onLists && !hasSaved && (
        <div
          className="flex items-center gap-3 px-4 py-2 text-sm shrink-0"
          style={{
            background: 'color-mix(in srgb, var(--color-error) 8%, transparent)',
            borderBottom: '1px solid color-mix(in srgb, var(--color-error) 15%, transparent)',
            color: 'var(--color-text)',
          }}
        >
          <span
            className="w-1.5 h-1.5 rounded-full shrink-0"
            style={{ background: 'var(--color-error)' }}
          />
          <span>Cannot reach SHIELD backend</span>
          <button
            onClick={() => navigate('/settings')}
            className="text-sm underline cursor-pointer ml-auto shrink-0"
            style={{ color: 'var(--color-accent)' }}
          >
            Change URL
          </button>
        </div>
      )}

      <div className="flex flex-1 min-h-0 relative z-10">
        <Sidebar />
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 md:hidden"
            onClick={() => useAppStore.getState().setSidebarOpen(false)}
          />
        )}
        <main className="flex-1 flex flex-col min-w-0 h-full relative overflow-hidden" style={{ background: 'transparent' }}>
          {/* On phones, leave room for the floating menu and bell buttons. */}
          <div className="flex-1 flex flex-col min-w-0 min-h-0 relative z-[2] pt-12 md:pt-0">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
