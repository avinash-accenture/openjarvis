import { useCallback, useEffect, useState } from 'react';
import { Check, Pencil, Pin, PinOff, Trash2, AlertTriangle } from 'lucide-react';
import { acceptMemory, addMemory, deleteMemory, editMemory, fetchMemories } from '../lib/api';
import type { ShieldMemory } from '../lib/api';

function day(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

const SOURCE: Record<string, string> = {
  you: 'You told SHIELD',
  assistant: 'SHIELD noticed',
  email: 'From an email',
};

function MemoryRow({ memory, onChange }: { memory: ShieldMemory; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(memory.text);
  const [problem, setProblem] = useState('');
  const run = async (fn: () => Promise<unknown>) => {
    setProblem('');
    try {
      await fn();
      setEditing(false);
      onChange();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  };
  const suggested = memory.status !== 'active';
  const btn = 'p-1.5 rounded-md cursor-pointer';
  return (
    <div className="rounded-xl p-3 flex flex-col gap-2" style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' }}>
      {editing ? (
        <div className="flex flex-col gap-2">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={2}
            className="text-sm rounded-lg p-2 w-full"
            style={{ background: 'var(--color-bg)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
          />
          <div className="flex gap-2">
            <button className="text-xs font-semibold rounded-lg px-3 py-1.5 cursor-pointer" style={{ background: 'var(--color-accent)', color: '#fff' }} onClick={() => run(() => editMemory(memory.id, { text }))}>Save</button>
            <button className="text-xs rounded-lg px-3 py-1.5 cursor-pointer" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }} onClick={() => { setEditing(false); setText(memory.text); }}>Cancel</button>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-2">
          <div className="flex-1 min-w-0">
            <div className="text-sm break-words" style={{ color: 'var(--color-text)' }}>{memory.text}</div>
            <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>
              {memory.ref} · {memory.category} · {SOURCE[memory.source] || memory.source} · {day(memory.updated_at || memory.created_at)}
              {memory.pinned && ' · used in every conversation'}
              {memory.sensitive && ' · sensitive (only when you ask)'}
              {memory.versions?.length > 0 && ` · changed ${memory.versions.length}×`}
            </div>
          </div>
          <div className="flex gap-0.5 shrink-0" style={{ color: 'var(--color-text-secondary)' }}>
            <button className={btn} title={memory.pinned ? 'Stop using in every conversation' : 'Use in every conversation'} onClick={() => run(() => editMemory(memory.id, { pinned: !memory.pinned }))}>
              {memory.pinned ? <PinOff size={14} /> : <Pin size={14} />}
            </button>
            <button className={btn} title="Edit" onClick={() => setEditing(true)}><Pencil size={14} /></button>
            <button className={btn} title="Forget" onClick={() => run(() => deleteMemory(memory.id))}><Trash2 size={14} /></button>
          </div>
        </div>
      )}
      {suggested && (
        <div className="flex flex-col gap-2 rounded-lg p-2" style={{ background: 'color-mix(in srgb, var(--color-warning) 12%, transparent)' }}>
          <div className="flex gap-1.5 text-xs" style={{ color: 'var(--color-text)' }}>
            <AlertTriangle size={13} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
            <span>
              {memory.source === 'email'
                ? 'Suggested after SHIELD read an email. Email can’t create trusted memories; keep it only if it’s true.'
                : 'SHIELD suggested this. It isn’t used until you keep it.'}
              {memory.provenance?.question && <> You asked: “{memory.provenance.question}”</>}
            </span>
          </div>
          <div className="flex gap-2">
            <button className="flex-1 text-xs font-semibold rounded-lg py-1.5 cursor-pointer flex items-center justify-center gap-1" style={{ background: 'var(--color-accent)', color: '#fff' }} onClick={() => run(() => acceptMemory(memory.id))}><Check size={13} /> Keep</button>
            <button className="flex-1 text-xs font-semibold rounded-lg py-1.5 cursor-pointer" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }} onClick={() => run(() => deleteMemory(memory.id))}>Discard</button>
          </div>
        </div>
      )}
      {problem && <div className="text-xs" style={{ color: 'var(--color-error)' }}>{problem}</div>}
    </div>
  );
}

export function MemoryPage() {
  const [items, setItems] = useState<ShieldMemory[]>([]);
  const [query, setQuery] = useState('');
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setItems(await fetchMemories(query.trim()));
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [query]);

  useEffect(() => {
    load();
  }, [load]);

  const add = async () => {
    if (!draft.trim()) return;
    try {
      await addMemory(draft.trim());
      setDraft('');
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const suggested = items.filter((m) => m.status !== 'active');
  const active = items.filter((m) => m.status === 'active');

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-4 py-8 flex flex-col gap-6">
        <div>
          <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>Memory</h1>
          <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            What SHIELD remembers about you, stored only on your Mac. Say “remember that…” in the chat, or add it here.
            SHIELD never stores passwords, codes or account numbers, and anything learned from email waits for you to keep it.
          </p>
        </div>

        <div className="flex gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && add()}
            placeholder="e.g. I prefer briefings under two minutes"
            className="flex-1 text-sm rounded-lg px-3 py-2 min-w-0"
            style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
          />
          <button onClick={add} className="text-sm font-semibold rounded-lg px-4 cursor-pointer" style={{ background: 'var(--color-accent)', color: '#fff' }}>Remember</button>
        </div>

        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search memories"
          className="text-sm rounded-lg px-3 py-2"
          style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
        />
        {error && <div className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</div>}

        {suggested.length > 0 && (
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Suggestions to review ({suggested.length})</h2>
            {suggested.map((m) => <MemoryRow key={m.id} memory={m} onChange={load} />)}
          </section>
        )}
        <section className="flex flex-col gap-3">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Remembered ({active.length})</h2>
          {active.length === 0 ? (
            <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>{query ? 'Nothing matches.' : 'Nothing yet.'}</div>
          ) : (
            active.map((m) => <MemoryRow key={m.id} memory={m} onChange={load} />)
          )}
        </section>
      </div>
    </div>
  );
}
