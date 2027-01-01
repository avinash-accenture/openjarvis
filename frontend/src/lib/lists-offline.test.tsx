import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import {
  forgetSaved, keyTag, loadSaved, queueTick, queuedTicks, saveLists, savedWhen, sendQueued, withQueued,
} from './lists';
import type { ListItem, ListsState } from './lists';
import { OfflineNote } from '../pages/ListsPage';

const item = (over: Partial<ListItem> = {}): ListItem => ({
  id: 1, list: 'Costco', text: 'milk', done: false, added_by: 'you', done_by: '',
  created_at: '2026-12-11T10:00:00+00:00', updated_at: '2026-12-11T10:00:00+00:00',
  deleted: false, version: 1, ...over,
});
const state: ListsState = {
  seq: 9,
  lists: [{ id: 1, name: 'Costco', is_store: true, position: 0 }],
  items: [item(), item({ id: 2, text: 'eggs' }), item({ id: 3, text: 'rice' })],
};

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => (data.has(k) ? data.get(k)! : null),
    setItem: (k: string, v: string) => { data.set(k, String(v)); },
    removeItem: (k: string) => { data.delete(k); },
    clear: () => data.clear(),
  };
}
const useKey = (key: string) => localStorage.setItem('shield-settings', JSON.stringify({ apiKey: key }));

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage());
  useKey('shield_lists_one');
});

describe('saved lists for offline use', () => {
  it('saves the last good copy and reads it back for the same key only', () => {
    expect(loadSaved()).toBeNull();
    saveLists(state, true, new Date('2027-01-09T15:42:00'));
    const saved = loadSaved()!;
    expect(saved.state.items.map((i) => i.text)).toEqual(['milk', 'eggs', 'rice']);
    expect(saved.listsOnly).toBe(true);
    expect(localStorage.getItem('shield-lists-saved')).not.toContain('shield_lists_one'); // a tag, never the key
    expect(keyTag('a')).not.toEqual(keyTag('b'));

    useKey('shield_lists_two'); // another key on this phone: the copy isn't shown, and is removed
    expect(loadSaved()).toBeNull();
    useKey('shield_lists_one');
    expect(loadSaved()).toBeNull();
  });

  it('queues ticks made offline, last tick per item wins, and shows them on the saved copy', () => {
    queueTick(1, true);
    queueTick(2, true);
    queueTick(1, false);
    queueTick(1, true);
    expect(queuedTicks().map((t) => [t.id, t.done])).toEqual([[2, true], [1, true]]);
    const shown = withQueued(state);
    expect(shown.items.filter((i) => i.done).map((i) => i.text).sort()).toEqual(['eggs', 'milk']);
    forgetSaved();
    expect(queuedTicks()).toEqual([]);
  });

  it('sends ticks in order when back online, dropping removed items and refused ticks', async () => {
    queueTick(2, true);
    queueTick(99, true); // deleted on another phone meanwhile
    queueTick(3, true);
    queueTick(1, true);
    const sent: number[] = [];
    const send = async (id: number, done: boolean) => {
      if (id === 3) throw new Error('409'); // the Mac refused: dropped, not retried forever
      sent.push(id);
      return item({ id, done, version: 2 });
    };
    const confirmed = await sendQueued(state, send);
    expect(sent).toEqual([2, 1]);
    expect(confirmed.map((i) => i.id)).toEqual([2, 1]);
    expect(queuedTicks()).toEqual([]);
  });

  it('keeps the rest waiting if the connection drops while sending; skips ticks already done', async () => {
    queueTick(1, true);
    queueTick(2, true);
    queueTick(3, true);
    const ticked = { ...state, items: state.items.map((i) => (i.id === 1 ? { ...i, done: true } : i)) };
    const send = async (id: number, done: boolean) => {
      if (id === 3) throw new TypeError('Load failed');
      return item({ id, done, version: 2 });
    };
    const confirmed = await sendQueued(ticked, send);
    expect(confirmed.map((i) => i.id)).toEqual([2]); // 1 was already ticked by someone else
    expect(queuedTicks().map((t) => t.id)).toEqual([3]);
  });

  it('says it is offline, from when, and what still works', () => {
    const now = new Date('2027-01-09T18:00:00');
    expect(savedWhen('2027-01-09T15:42:00', now)).toBe('today 3:42 PM');
    expect(savedWhen('2027-01-08T09:05:00', now)).toBe('Fri, Jan 8 9:05 AM');
    const html = renderToStaticMarkup(<OfflineNote savedAt={new Date().toISOString()} waiting={2} />);
    expect(html).toContain('Offline: showing your lists from today');
    expect(html).toContain('2 ticks wait to be sent');
    expect(html).toContain('Adding and deleting need a connection');
  });
});

describe('opening the app offline', () => {
  it('goes straight to Lists from the start page when lists are saved', async () => {
    const { offlineStart } = await import('../components/Layout');
    expect(offlineStart('/', false, true)).toBe(true);
    expect(offlineStart('/', false, false)).toBe(false);
    expect(offlineStart('/', true, true)).toBe(false);
    expect(offlineStart('/', null, true)).toBe(false);
    expect(offlineStart('/notes', false, true)).toBe(false);
  });
});

