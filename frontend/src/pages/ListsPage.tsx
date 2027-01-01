import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Check, Plus, Trash2 } from 'lucide-react';
import {
  addItems, applyChange, changeItem, clearList, deleteList, fetchLists, followLists, isOffline, loadSaved,
  newList, openCount, putItem, queueTick, queuedTicks, quick, removeItem, saveLists, savedWhen, sendQueued, withQueued,
} from '../lib/lists';
import type { ListItem, ListsState } from '../lib/lists';

const EMPTY: ListsState = { seq: 0, lists: [], items: [] };
const SENTENCE = /^(?:add|put|what|which|we|i|cross|tick|remove|clear|do i|show)\b/i;

function remembered(): string {
  try {
    return localStorage.getItem('shield-lists-selected') || '';
  } catch {
    return '';
  }
}

/** Shown while the Mac can't be reached and the saved copy is on screen. */
export function OfflineNote({ savedAt, waiting }: { savedAt: string; waiting: number }) {
  return (
    <div className="text-sm rounded-lg px-3 py-2" role="status"
      style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}>
      Offline: showing your lists from {savedWhen(savedAt)}. You can tick items off;
      {waiting ? ` ${waiting} ${waiting === 1 ? 'tick waits' : 'ticks wait'} to be sent when you're back online.` : ' they’re sent when you’re back online.'}
      {' '}Adding and deleting need a connection.
    </div>
  );
}

function ItemRow({ item, onToggle, onDelete }: { item: ListItem; onToggle: () => void; onDelete: () => void }) {
  const who = item.done ? (item.done_by && item.done_by !== 'you' ? `ticked by ${item.done_by}` : '') : (item.added_by && item.added_by !== 'you' ? `added by ${item.added_by}` : '');
  return (
    <div className="flex items-center gap-3 py-2.5 px-1" style={{ borderBottom: '1px solid var(--color-border)' }}>
      <button
        onClick={onToggle}
        aria-label={item.done ? `Untick ${item.text}` : `Tick off ${item.text}`}
        className="w-6 h-6 rounded-full flex items-center justify-center shrink-0 cursor-pointer"
        style={{ border: `2px solid ${item.done ? 'var(--color-accent)' : 'var(--color-border)'}`, background: item.done ? 'var(--color-accent)' : 'transparent' }}
      >
        {item.done && <Check size={14} color="#fff" />}
      </button>
      <div className="flex-1 min-w-0">
        <div className="text-[15px] break-words" style={{ color: item.done ? 'var(--color-text-secondary)' : 'var(--color-text)', textDecoration: item.done ? 'line-through' : 'none' }}>{item.text}</div>
        {who && <div className="text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>{who}</div>}
      </div>
      <button onClick={onDelete} aria-label={`Delete ${item.text}`} className="p-1.5 rounded-md cursor-pointer shrink-0" style={{ color: 'var(--color-text-secondary)' }}>
        <Trash2 size={14} />
      </button>
    </div>
  );
}

export function ListsPage({ standalone = false }: { standalone?: boolean }) {
  const [state, setState] = useState<ListsState>(EMPTY);
  const [selected, setSelected] = useState<string>(remembered());
  const [status, setStatus] = useState<'connecting' | 'live' | 'reconnecting'>('connecting');
  const [draft, setDraft] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [listsOnly, setListsOnly] = useState(false);
  // When the Mac can't be reached: the time of the saved copy on screen.
  const [offlineSince, setOfflineSince] = useState('');
  const [waiting, setWaiting] = useState(() => queuedTicks().length);
  const inputRef = useRef<HTMLInputElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const abort = new AbortController();
    // Back online after the stream dropped: send what was ticked meanwhile.
    const flush = async () => {
      if (!queuedTicks().length) return;
      const sent = await sendQueued(stateRef.current);
      sent.forEach((item) => setState((s) => putItem(s, item)));
      setWaiting(queuedTicks().length);
    };
    const wentOffline = () => { const copy = loadSaved(); if (copy) setOfflineSince(copy.savedAt); };
    window.addEventListener('offline', wentOffline);
    const saved = loadSaved();
    if (saved) {
      // Show the last copy at once; the Mac's answer replaces it.
      setState(withQueued(saved.state));
      setListsOnly(saved.listsOnly);
    }
    let wake: () => void = () => undefined;
    const online = () => wake();
    window.addEventListener('online', online);
    (async () => {
      let wait = 3000;
      while (!abort.signal.aborted) {
        try {
          const first = await fetchLists();
          const fresh: ListsState = { seq: first.seq, lists: first.lists, items: first.items };
          setListsOnly(first.lists_only);
          saveLists(fresh, first.lists_only);  // saved at once, not only once the live stream connects
          setState(withQueued(fresh));
          setOfflineSince('');
          setError('');
          const sent = await sendQueued(fresh);
          sent.forEach((item) => setState((s) => putItem(s, item)));
          setWaiting(queuedTicks().length);
          await followLists(
            first.seq,
            (event) => setState((s) => (event.type === 'snapshot' ? withQueued(event.state) : applyChange(s, event.change))),
            (st) => {
              setStatus(st);
              if (st === 'live') { setOfflineSince(''); void flush(); }
              else if (typeof navigator !== 'undefined' && navigator.onLine === false) wentOffline();
            },
            abort.signal,
          );
          return;
        } catch (e) {
          if (abort.signal.aborted) return;
          const copy = loadSaved();
          if (isOffline(e) && copy) {
            setOfflineSince(copy.savedAt);
            setStatus('reconnecting');
          } else if (isOffline(e)) {
            setError('Can’t reach SHIELD, and no lists are saved on this phone yet. Open Lists once while online.');
            setStatus('reconnecting');
          } else {
            setError(e instanceof Error ? e.message : String(e));
            return;
          }
        }
        await new Promise<void>((r) => { const t = setTimeout(r, wait); wake = () => { clearTimeout(t); r(); }; });
        wait = Math.min(wait * 2, 30000);
      }
    })();
    return () => { abort.abort(); wake(); window.removeEventListener('online', online); window.removeEventListener('offline', wentOffline); };
  }, []);

  // Keep the saved copy current while connected (never overwrite it with the offline view).
  useEffect(() => {
    if (status === 'live' && !offlineSince && state.seq > 0) saveLists(state, listsOnly);
  }, [state, status, offlineSince, listsOnly]);

  const current = useMemo(() => {
    if (state.lists.some((l) => l.name === selected)) return selected;
    return state.lists.find((l) => openCount(state, l.name) > 0)?.name || state.lists[0]?.name || '';
  }, [state, selected]);

  const choose = (name: string) => {
    setSelected(name);
    try { localStorage.setItem('shield-lists-selected', name); } catch {}
  };

  const run = useCallback(async (fn: () => Promise<unknown>) => {
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const submit = async () => {
    const text = draft.trim();
    if (!text) return;
    setDraft('');
    setMessage('');
    await run(async () => {
      if (SENTENCE.test(text)) {
        const reply = await quick(text);
        setMessage(reply.text);
        if (!reply.handled) setDraft(text);
        return;
      }
      const result = await addItems(current, text);
      result.added.forEach((item) => setState((s) => putItem(s, item)));
      if (result.already.length) setMessage(`${result.already.map((i) => i.text).join(', ')} already on the list.`);
    });
    inputRef.current?.focus();
  };

  const toggle = (item: ListItem) =>
    run(async () => {
      // Show the tick at once; the server's answer (same version) confirms it.
      setState((s) => putItem(s, { ...item, done: !item.done, version: item.version + 1 }));
      const later = () => { queueTick(item.id, !item.done); setWaiting(queuedTicks().length); };
      if (offlineSince) return later();
      try {
        const fresh = await changeItem(item.id, { done: !item.done });
        setState((s) => putItem(s, fresh));
      } catch (e) {
        if (!isOffline(e)) throw e;
        later();
      }
    });

  const needsConnection = (fn: () => Promise<unknown>) => () => {
    if (offlineSince) { setMessage('Deleting needs a connection. It’ll work once you’re back online.'); return; }
    return run(fn);
  };

  const items = state.items.filter((i) => i.list === current);
  const open = items.filter((i) => !i.done).sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id - b.id);
  const done = items.filter((i) => i.done).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const info = state.lists.find((l) => l.name === current);
  const field = { background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' };
  const dot = status === 'live' ? '#22c55e' : status === 'reconnecting' ? '#f59e0b' : 'var(--color-text-secondary)';

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-4 py-6 flex flex-col gap-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>{standalone ? 'SHIELD Lists' : 'Lists'}</h1>
            <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
              {listsOnly
                ? 'Shared shopping lists. Changes show up on everyone’s phone at once.'
                : 'Say “add milk to Costco” or ask Sam “what do I need from Costco?”. Shared live with everyone you let in; kept on your Mac.'}
            </p>
          </div>
          <span className="flex items-center gap-1.5 text-xs shrink-0 mt-1" style={{ color: 'var(--color-text-secondary)' }} aria-live="polite">
            <span className="w-2 h-2 rounded-full" style={{ background: dot }} />
            {offlineSince ? 'Offline' : status === 'live' ? 'Live' : status === 'reconnecting' ? 'Reconnecting…' : 'Connecting…'}
          </span>
        </div>

        <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1" role="tablist">
          {state.lists.map((l) => {
            const count = openCount(state, l.name);
            const active = l.name === current;
            return (
              <button
                key={l.id}
                role="tab"
                aria-selected={active}
                onClick={() => choose(l.name)}
                className="text-sm rounded-full px-3.5 py-1.5 whitespace-nowrap cursor-pointer shrink-0"
                style={{ background: active ? 'var(--color-accent)' : 'var(--color-bg-secondary)', color: active ? '#fff' : 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                {l.name}{count ? ` · ${count}` : ''}
              </button>
            );
          })}
          <button
            disabled={!!offlineSince}
            onClick={() => {
              const name = window.prompt('Name of the new list (a shop, or anything)');
              if (name?.trim()) run(async () => { const made = await newList(name.trim()); choose(made.name); });
            }}
            className="text-sm rounded-full px-3 py-1.5 whitespace-nowrap cursor-pointer shrink-0 flex items-center gap-1"
            style={{ background: 'transparent', color: 'var(--color-text-secondary)', border: '1px dashed var(--color-border)' }}
          >
            <Plus size={14} /> New list
          </button>
        </div>

        {offlineSince && <OfflineNote savedAt={offlineSince} waiting={waiting} />}

        {current && !offlineSince && (
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <input
              ref={inputRef}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={`Add to ${current} (milk, eggs…)`}
              enterKeyHint="done"
              autoCapitalize="none"
              className="flex-1 min-w-0 text-[15px] rounded-lg px-3 py-2.5"
              style={field}
            />
            <button type="submit" disabled={!draft.trim()} className="text-sm font-semibold rounded-lg px-4 cursor-pointer disabled:opacity-40" style={{ background: 'var(--color-accent)', color: '#fff' }}>Add</button>
          </form>
        )}
        {message && <div className="text-sm" style={{ color: 'var(--color-text)' }}>{message}</div>}
        {error && <div className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</div>}

        <div>
          {open.length === 0 && done.length === 0 && current && (
            <div className="text-sm py-4" style={{ color: 'var(--color-text-secondary)' }}>Nothing on the {current} list.</div>
          )}
          {open.map((item) => (
            <ItemRow key={item.id} item={item} onToggle={() => toggle(item)} onDelete={needsConnection(() => removeItem(item.id))} />
          ))}
          {done.length > 0 && (
            <>
              <div className="flex items-center justify-between mt-5 mb-1">
                <span className="text-xs font-medium uppercase tracking-wide" style={{ color: 'var(--color-text-secondary)' }}>In the cart · {done.length}</span>
                <button onClick={needsConnection(() => clearList(current, true))} className="text-xs rounded-lg px-2.5 py-1 cursor-pointer" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}>Clear ticked</button>
              </div>
              {done.map((item) => (
                <ItemRow key={item.id} item={item} onToggle={() => toggle(item)} onDelete={needsConnection(() => removeItem(item.id))} />
              ))}
            </>
          )}
        </div>

        {info && !info.is_store && !listsOnly && !offlineSince && (
          <button
            onClick={() => { if (window.confirm(`Delete the ${current} list and everything on it?`)) run(() => deleteList(current)); }}
            className="self-start text-xs cursor-pointer mt-4"
            style={{ color: 'var(--color-text-secondary)' }}
          >
            Delete this list
          </button>
        )}
      </div>
    </div>
  );
}
