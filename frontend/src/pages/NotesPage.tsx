import { useCallback, useEffect, useState } from 'react';
import { Pencil, Pin, PinOff, Trash2 } from 'lucide-react';
import { addNote, deleteNote, editNote, fetchNotes } from '../lib/api';
import type { ShieldNote } from '../lib/api';

function day(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function NoteRow({ note, onChange }: { note: ShieldNote; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.text);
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
  const btn = 'p-1.5 rounded-md cursor-pointer';
  return (
    <div className="rounded-xl p-3 flex flex-col gap-2" style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg-secondary)' }}>
      {editing ? (
        <>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} className="text-sm rounded-lg p-2 w-full" style={{ background: 'var(--color-bg)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }} />
          <div className="flex gap-2">
            <button className="text-xs font-semibold rounded-lg px-3 py-1.5 cursor-pointer" style={{ background: 'var(--color-accent)', color: '#fff' }} onClick={() => run(() => editNote(note.id, { text }))}>Save</button>
            <button className="text-xs rounded-lg px-3 py-1.5 cursor-pointer" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }} onClick={() => { setEditing(false); setText(note.text); }}>Cancel</button>
          </div>
        </>
      ) : (
        <div className="flex items-start gap-2">
          <div className="flex-1 min-w-0">
            <div className="text-sm whitespace-pre-wrap break-words" style={{ color: 'var(--color-text)' }}>{note.text}</div>
            <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>{note.ref} · {day(note.created_at)}{note.pinned ? ' · pinned' : ''}</div>
          </div>
          <div className="flex gap-0.5 shrink-0" style={{ color: 'var(--color-text-secondary)' }}>
            <button className={btn} title={note.pinned ? 'Unpin' : 'Pin to top'} onClick={() => run(() => editNote(note.id, { pinned: !note.pinned }))}>{note.pinned ? <PinOff size={14} /> : <Pin size={14} />}</button>
            <button className={btn} title="Edit" onClick={() => setEditing(true)}><Pencil size={14} /></button>
            <button className={btn} title="Delete" onClick={() => run(() => deleteNote(note.id))}><Trash2 size={14} /></button>
          </div>
        </div>
      )}
      {problem && <div className="text-xs" style={{ color: 'var(--color-error)' }}>{problem}</div>}
    </div>
  );
}

export function NotesPage() {
  const [items, setItems] = useState<ShieldNote[]>([]);
  const [query, setQuery] = useState('');
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setItems(await fetchNotes(query.trim()));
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
      await addNote(draft.trim());
      setDraft('');
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const field = { background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' };
  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-4 py-8 flex flex-col gap-5">
        <div>
          <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text)' }}>Notes</h1>
          <p className="text-sm mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Say “note: …” or “take a note …” in the chat or talk mode, or write one here. Ask “what did I note about …?” to find them. Stored only on your Mac.
          </p>
        </div>
        <div className="flex flex-col gap-2">
          <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={3} placeholder="Write a note…" className="text-sm rounded-lg p-3" style={field} />
          <button onClick={add} disabled={!draft.trim()} className="self-end text-sm font-semibold rounded-lg px-4 py-2 cursor-pointer disabled:opacity-40" style={{ background: 'var(--color-accent)', color: '#fff' }}>Save note</button>
        </div>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search notes" className="text-sm rounded-lg px-3 py-2" style={field} />
        {error && <div className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</div>}
        {items.length === 0 ? (
          <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>{query ? 'No notes match.' : 'No notes yet.'}</div>
        ) : (
          items.map((n) => <NoteRow key={n.id} note={n} onChange={load} />)
        )}
      </div>
    </div>
  );
}
