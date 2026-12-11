// Shared lists: API calls, the live change stream and how a change applies.
import { apiFetch, authHeaders, getApiKey, getBase } from './api';

export interface ListInfo {
  id: number;
  name: string;
  is_store: boolean;
  position: number;
  open?: number;
  deleted?: boolean;
}

export interface ListItem {
  id: number;
  list: string;
  text: string;
  done: boolean;
  added_by: string;
  done_by: string;
  created_at: string;
  updated_at: string;
  deleted: boolean;
  version: number;
}

export interface ListsState {
  seq: number;
  lists: ListInfo[];
  items: ListItem[];
}

export interface ListChange {
  seq: number;
  kind: 'item' | 'list';
  data: ListItem | ListInfo;
  at: string;
}

/** The lists key opens only the shared lists (family members' phones). */
export const isListsOnlyKey = (key: string = getApiKey()): boolean => key.startsWith('shield_lists_');

/** Apply one change. Older versions of an item never overwrite newer ones. */
export function applyChange(state: ListsState, change: ListChange): ListsState {
  if (change.seq <= state.seq) return state;
  if (change.kind === 'list') {
    const info = change.data as ListInfo;
    const others = state.lists.filter((l) => l.id !== info.id);
    const lists = info.deleted ? others : [...others, info].sort((a, b) => a.position - b.position || a.id - b.id);
    const items = info.deleted ? state.items.filter((i) => i.list !== info.name) : state.items;
    return { seq: change.seq, lists, items };
  }
  const item = change.data as ListItem;
  const current = state.items.find((i) => i.id === item.id);
  if (current && current.version > item.version) return { ...state, seq: change.seq };
  const others = state.items.filter((i) => i.id !== item.id);
  let lists = state.lists;
  if (!item.deleted && !lists.some((l) => l.name === item.list)) {
    lists = [...lists, { id: -item.id, name: item.list, is_store: false, position: 9999 }];
  }
  return { seq: change.seq, lists, items: item.deleted ? others : [...others, item] };
}

/** Put an item's newest known state in place straight away (optimistic). */
export function putItem(state: ListsState, item: ListItem): ListsState {
  const current = state.items.find((i) => i.id === item.id);
  if (current && current.version > item.version) return state;
  return { ...state, items: [...state.items.filter((i) => i.id !== item.id), item] };
}

export function openCount(state: ListsState, list: string): number {
  return state.items.filter((i) => i.list === list && !i.done).length;
}

const OUT_OF_DATE =
  'SHIELD on your Mac doesn’t have Lists yet. On the Mac run “git pull” in the SHIELD folder, then restart SHIELD.';

async function check(res: Response): Promise<Response> {
  const type = res.headers.get('content-type') || '';
  if (res.ok && !type.includes('json') && !type.includes('event-stream')) {
    // An older server answers unknown addresses with the app page.
    throw new Error(OUT_OF_DATE);
  }
  if (res.ok) return res;
  if (res.status === 404 || res.status === 405) throw new Error(OUT_OF_DATE);
  let detail = `${res.status}`;
  try {
    const body = await res.json();
    if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
  } catch {}
  if (res.status === 401) detail = 'SHIELD needs your API key or lists key (Settings).';
  throw new Error(detail);
}

const json = (body: unknown): RequestInit => ({
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export async function fetchLists(): Promise<ListsState & { you: string; lists_only: boolean }> {
  return (await check(await apiFetch('/api/lists'))).json();
}

export async function addItems(list: string, text: string): Promise<{ list: string; added: ListItem[]; already: ListItem[] }> {
  return (await check(await apiFetch('/api/lists/items', { method: 'POST', ...json({ list, text }) }))).json();
}

export async function changeItem(id: number, changes: { done?: boolean; text?: string; list?: string; version?: number }): Promise<ListItem> {
  return (await check(await apiFetch(`/api/lists/items/${id}`, { method: 'PATCH', ...json(changes) }))).json();
}

export async function removeItem(id: number): Promise<void> {
  await check(await apiFetch(`/api/lists/items/${id}`, { method: 'DELETE' }));
}

export async function clearList(list: string, doneOnly = true): Promise<number> {
  return (await (await check(await apiFetch('/api/lists/clear', { method: 'POST', ...json({ list, done_only: doneOnly }) }))).json()).cleared;
}

export async function newList(name: string): Promise<ListInfo> {
  return (await check(await apiFetch('/api/lists', { method: 'POST', ...json({ name }) }))).json();
}

export async function deleteList(name: string): Promise<void> {
  await check(await apiFetch(`/api/lists/${encodeURIComponent(name)}`, { method: 'DELETE' }));
}

export async function quick(text: string): Promise<{ text: string; handled: boolean }> {
  return (await check(await apiFetch('/api/quick', { method: 'POST', ...json({ text }) }))).json();
}

export type StreamEvent =
  | { type: 'snapshot'; state: ListsState }
  | { type: 'change'; change: ListChange };

/** Parse Server-Sent Events text; returns events and the unfinished rest. */
export function parseSse(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = [];
  const blocks = buffer.split('\n\n');
  const rest = blocks.pop() ?? '';
  for (const block of blocks) {
    let name = '';
    let data = '';
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) name = line.slice(7).trim();
      else if (line.startsWith('data: ')) data += line.slice(6);
    }
    if (!data) continue;
    try {
      const parsed = JSON.parse(data);
      if (name === 'snapshot') events.push({ type: 'snapshot', state: { seq: parsed.seq, lists: parsed.lists, items: parsed.items } });
      else if (name === 'change') events.push({ type: 'change', change: parsed });
    } catch {}
  }
  return { events, rest };
}

/**
 * Follow changes live. Reconnects by itself (with the last change number,
 * so nothing is missed) until `signal` aborts. `onStatus` reports
 * 'live' | 'reconnecting'.
 */
export async function followLists(
  since: number,
  onEvent: (event: StreamEvent) => void,
  onStatus: (status: 'live' | 'reconnecting') => void,
  signal: AbortSignal,
): Promise<void> {
  let last = since;
  let wait = 1000;
  while (!signal.aborted) {
    try {
      const res = await fetch(`${getBase()}/api/lists/stream?since=${last}`, { headers: authHeaders(), signal });
      if (!res.ok || !res.body) throw new Error(String(res.status));
      onStatus('live');
      wait = 1000;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parsed = parseSse(buffer);
        buffer = parsed.rest;
        for (const event of parsed.events) {
          last = event.type === 'snapshot' ? event.state.seq : event.change.seq;
          onEvent(event);
        }
      }
    } catch {
      if (signal.aborted) return;
    }
    onStatus('reconnecting');
    await new Promise((r) => setTimeout(r, wait));
    wait = Math.min(wait * 2, 15000);
  }
}
