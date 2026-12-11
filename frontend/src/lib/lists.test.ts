import { describe, expect, it } from 'vitest';
import { applyChange, isListsOnlyKey, openCount, parseSse, putItem } from './lists';
import type { ListItem, ListsState } from './lists';

const item = (over: Partial<ListItem> = {}): ListItem => ({
  id: 1, list: 'Costco', text: 'milk', done: false, added_by: 'you', done_by: '',
  created_at: '2026-12-11T10:00:00+00:00', updated_at: '2026-12-11T10:00:00+00:00',
  deleted: false, version: 1, ...over,
});

const base: ListsState = {
  seq: 5,
  lists: [{ id: 1, name: 'Costco', is_store: true, position: 0 }],
  items: [item()],
};

describe('applyChange', () => {
  it('adds, ticks and deletes items in order', () => {
    let s = applyChange(base, { seq: 6, kind: 'item', data: item({ id: 2, text: 'eggs', added_by: 'priya' }), at: '' });
    expect(openCount(s, 'Costco')).toBe(2);
    s = applyChange(s, { seq: 7, kind: 'item', data: item({ done: true, version: 2 }), at: '' });
    expect(openCount(s, 'Costco')).toBe(1);
    s = applyChange(s, { seq: 8, kind: 'item', data: item({ id: 2, deleted: true, version: 2 }), at: '' });
    expect(s.items.map((i) => i.id)).toEqual([1]);
    expect(s.seq).toBe(8);
  });

  it('ignores changes already seen and older versions', () => {
    expect(applyChange(base, { seq: 5, kind: 'item', data: item({ text: 'old' }), at: '' })).toBe(base);
    const ahead = putItem(base, item({ done: true, version: 3 }));
    const s = applyChange(ahead, { seq: 6, kind: 'item', data: item({ done: false, version: 2 }), at: '' });
    expect(s.items[0].done).toBe(true);
    expect(s.seq).toBe(6);
  });

  it('shows a new list as soon as an item lands on it', () => {
    const s = applyChange(base, { seq: 6, kind: 'item', data: item({ id: 9, list: 'Home Depot' }), at: '' });
    expect(s.lists.map((l) => l.name)).toContain('Home Depot');
  });

  it('removes a deleted list with its items', () => {
    const s = applyChange(base, { seq: 6, kind: 'list', data: { id: 1, name: 'Costco', is_store: true, position: 0, deleted: true }, at: '' });
    expect(s.lists).toEqual([]);
    expect(s.items).toEqual([]);
  });
});

describe('parseSse', () => {
  it('reads complete events and keeps the rest', () => {
    const text =
      'event: snapshot\ndata: {"seq":3,"lists":[],"items":[]}\n\n' +
      ': still here\n\n' +
      'event: change\ndata: {"seq":4,"kind":"item","data":{},"at":""}\n\n' +
      'event: change\ndata: {"seq":5';
    const { events, rest } = parseSse(text);
    expect(events.map((e) => e.type)).toEqual(['snapshot', 'change']);
    expect(rest).toBe('event: change\ndata: {"seq":5');
  });
});

describe('isListsOnlyKey', () => {
  it('recognises the lists key', () => {
    expect(isListsOnlyKey('shield_lists_abc')).toBe(true);
    expect(isListsOnlyKey('shield_sk_abc')).toBe(false);
  });
});

describe('an out-of-date server', () => {
  it('explains instead of failing to read the app page as data', async () => {
    const { fetchLists } = await import('./lists');
    const original = globalThis.fetch;
    globalThis.fetch = (async () => new Response('<!doctype html><html></html>', { status: 200, headers: { 'content-type': 'text/html' } })) as typeof fetch;
    try {
      await expect(fetchLists()).rejects.toThrow(/doesn’t have Lists yet/);
    } finally {
      globalThis.fetch = original;
    }
  });
});
