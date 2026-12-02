import { create } from 'zustand';
import { synthesizeSpeech, fetchTtsHealth } from './api';
import { toSpeakableText } from './message-text';

export type TtsState = 'idle' | 'loading' | 'speaking';

/**
 * Voice output is a single shared resource: one utterance at a time, for the
 * whole app. The state lives in one store rather than per component, because a
 * per-component hook would give every message its own audio element -- two
 * replies would then talk over each other, and autoplay would make that the
 * normal case rather than the exception.
 */
interface TtsStore {
  state: TtsState;
  /** id of the message currently loading or speaking, if any. */
  speakingId: string | null;
  error: string | null;
  /** Message whose read-aloud attempt failed, if any. */
  errorId: string | null;
  /** null until the health probe has answered. */
  available: boolean | null;
  /** Last message spoken by autoplay, so a re-render never repeats it. */
  autoSpokenId: string | null;
  speak: (id: string, text: string) => Promise<void>;
  /**
   * Speak a reply while it is still streaming. *text* is everything so far;
   * finished sentences are spoken as they arrive. Call speak() with the final
   * text when the reply completes.
   */
  speakLive: (key: string, text: string) => void;
  /** Play audio produced by *load* (e.g. the morning briefing) on the shared player. */
  playAudio: (id: string, load: (signal: AbortSignal) => Promise<Blob>) => Promise<void>;
  stop: () => void;
  ensureHealth: () => Promise<void>;
  markAutoSpoken: (id: string) => void;
}

// Playback handles are not render state -- keeping them out of the store avoids
// re-rendering every subscriber when an audio element is swapped.
let audio: HTMLAudioElement | null = null;
let objectUrl: string | null = null;
// One element for the whole app. iOS only lets a page play audio from an
// element that has been started inside a tap, so this element is "unlocked"
// on the first tap and then reused for every reply and the briefing.
let player: HTMLAudioElement | null = null;
let unlocked = false;
let controller: AbortController | null = null;
let token = 0;
let healthProbe: Promise<void> | null = null;

/** Only a stream ending in the active conversation may trigger autoplay. */
export function shouldAutoplayFinishedReply(
  previousStreamingConversationId: string | null,
  activeId: string | null,
  streamIsActive: boolean,
  lastMessage: { id: string; role: string } | undefined,
  autoSpokenId: string | null,
): boolean {
  return previousStreamingConversationId !== null
    && previousStreamingConversationId === activeId
    && !streamIsActive
    && lastMessage !== undefined
    && lastMessage.role === 'assistant'
    && lastMessage.id !== autoSpokenId;
}

function getPlayer(): HTMLAudioElement {
  if (!player) player = new Audio();
  return player;
}

/** 0.1 s of silence as a WAV blob URL (CSP allows blob: media, not data:). */
function silentWavUrl(): string {
  const samples = 800;
  const buffer = new ArrayBuffer(44 + samples * 2);
  const view = new DataView(buffer);
  const text = (offset: number, value: string) =>
    [...value].forEach((ch, i) => view.setUint8(offset + i, ch.charCodeAt(0)));
  text(0, 'RIFF');
  view.setUint32(4, 36 + samples * 2, true);
  text(8, 'WAVE');
  text(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 8000, true);
  view.setUint32(28, 16000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, 'data');
  view.setUint32(40, samples * 2, true);
  return URL.createObjectURL(new Blob([buffer], { type: 'audio/wav' }));
}

/** Unlock the shared player during a user gesture (needed on iPhone/iPad). */
export function unlockAudio(): void {
  if (unlocked || audio) return;
  try {
    const el = getPlayer();
    const url = silentWavUrl();
    el.src = url;
    void Promise.resolve(el.play())
      .then(() => {
        unlocked = true;
        if (!audio) el.pause();
      })
      .catch(() => {})
      .finally(() => URL.revokeObjectURL(url));
  } catch {
    // Never let audio housekeeping break a tap.
  }
}

if (typeof document !== 'undefined' && typeof window !== 'undefined') {
  const onGesture = () => {
    unlockAudio();
    if (unlocked) {
      for (const type of ['touchend', 'pointerdown', 'keydown']) {
        document.removeEventListener(type, onGesture, true);
      }
    }
  };
  for (const type of ['touchend', 'pointerdown', 'keydown']) {
    document.addEventListener(type, onGesture, true);
  }
}

function teardown(): void {
  if (audio) {
    // Detach first: clearing src re-runs the media load algorithm, which fails
    // on an empty source and dispatches an `error` event. With the handler
    // still attached that surfaces as a bogus "Playback failed" after every
    // successful utterance.
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.src = '';
    audio = null;
  }
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
  if (controller) {
    controller.abort();
    controller = null;
  }
  live?.wake?.();
}

/**
 * Split speech into pieces: a short first one (so playback starts quickly),
 * then larger ones of whole sentences.
 */
export function splitForSpeech(text: string, first = 160, rest = 450): string[] {
  const sentences = text.match(/[^.!?\n]+[.!?]*["')\]]*\s*|\n+/g)?.map((s) => s.trim()).filter(Boolean) ?? [text];
  const chunks: string[] = [];
  let current = '';
  for (const sentence of sentences) {
    const limit = chunks.length === 0 ? first : rest;
    if (current && (current + ' ' + sentence).length > limit) {
      chunks.push(current);
      current = sentence;
    } else {
      current = current ? `${current} ${sentence}` : sentence;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

/** Play one blob on the shared player; resolves when it finishes. */
function playBlob(blob: Blob, mine: number, onStart: () => void): Promise<void> {
  return new Promise((resolve, reject) => {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    const url = URL.createObjectURL(blob);
    objectUrl = url;
    const el = getPlayer();
    audio = el;
    el.onended = () => resolve();
    el.onerror = () => reject(new Error('Playback failed'));
    el.src = url;
    el.play().then(() => {
      if (mine === token) onStart();
    }, reject);
  });
}

/** A reply being spoken while it streams (or a long reply, piece by piece). */
interface LiveSpeech {
  key: string;
  token: number;
  sentences: string[];
  rawConsumed: number;
  spoken: string;
  done: boolean;
  wake: (() => void) | null;
  finished: Promise<void>;
  feed: (raw: string, done: boolean) => void;
}
let live: LiveSpeech | null = null;

type SetTts = (partial: Partial<TtsStore>) => void;

/** End of the last finished sentence or line in *raw* (0 if none). */
export function lastSentenceEnd(raw: string): number {
  let end = 0;
  for (const m of raw.matchAll(/[.!?…]["')\]*_]*(?=\s)|\n/g)) {
    end = (m.index ?? 0) + m[0].length;
  }
  return end;
}

function sentencesOf(text: string): string[] {
  return text.match(/[^.!?]+[.!?]*["')\]]*\s*/g)?.map((x) => x.trim()).filter(Boolean) ?? [];
}

function hasSpeakableStart(raw: string): boolean {
  if (/<think>/i.test(raw) && !/<\/think>/i.test(raw)) return false;
  return lastSentenceEnd(stripOpenThink(raw)) > 0;
}

function stripOpenThink(raw: string): string {
  // Hidden reasoning is never read aloud; until it closes, nothing is.
  if (/<think>/i.test(raw) && !/<\/think>/i.test(raw)) return '';
  return raw.replace(/<think>[\s\S]*?<\/think>\s*/gi, '').replace(/^[\s\S]*?<\/think>\s*/i, '');
}

/** Where to end the first spoken piece of a long sentence (0: don't split). */
export function firstPhraseEnd(sentence: string): number {
  if (sentence.length <= 90) return 0;
  const re = /[,:;–—]\s/g;
  for (let m = re.exec(sentence); m; m = re.exec(sentence)) {
    const end = m.index + 1;
    if (end >= 25 && end <= 90 && sentence.length - end >= 20) return end;
    if (end > 90) break;
  }
  return 0;
}

/** Join queued sentences into the next piece to synthesize. */
function takeChunk(l: LiveSpeech, first: boolean): string {
  if (first && l.sentences.length) {
    // Start on a short phrase: up to the first comma or colon of a long
    // opening sentence, so the first audio is ready sooner.
    const opening = l.sentences[0];
    const cut = firstPhraseEnd(opening);
    if (cut > 0) {
      l.sentences[0] = opening.slice(cut).trim();
      return opening.slice(0, cut).trim();
    }
  }
  const limit = first ? 160 : 450;
  let chunk = '';
  while (l.sentences.length) {
    const next = l.sentences[0];
    if (chunk && (chunk + ' ' + next).length > limit) break;
    chunk = chunk ? `${chunk} ${next}` : next;
    l.sentences.shift();
  }
  return chunk;
}

function adoptLive(id: string, text: string): boolean {
  const l = live;
  if (!l) return false;
  const full = toSpeakableText(text).replace(/\s+/g, ' ');
  const sofar = l.spoken.replace(/\s+/g, ' ').trim();
  if (!sofar || !full.startsWith(sofar.slice(0, Math.max(1, sofar.length - 2)))) return false;
  l.feed(text, true);
  l.key = id;
  return true;
}

function startLive(id: string, set: SetTts, key = id): LiveSpeech {
  token += 1;
  const mine = token;
  teardown();
  set({ state: 'loading', speakingId: id, error: null, errorId: null });
  const ac = new AbortController();
  controller = ac;
  let resolveFinished: () => void = () => {};
  const l: LiveSpeech = {
    key,
    token: mine,
    sentences: [],
    rawConsumed: 0,
    spoken: '',
    done: false,
    wake: null,
    finished: new Promise<void>((r) => { resolveFinished = r; }),
    feed(raw: string, done: boolean) {
      if (this.done) return;
      const visible = stripOpenThink(raw);
      let end = done ? visible.length : lastSentenceEnd(visible);
      let segment = visible.slice(this.rawConsumed, end);
      // Wait for a code block to close before reading past its start.
      if (!done && (segment.match(/```/g)?.length ?? 0) % 2 === 1) {
        end = this.rawConsumed + segment.lastIndexOf('```');
        segment = visible.slice(this.rawConsumed, end);
      }
      if (end > this.rawConsumed) {
        let speakable = toSpeakableText(segment);
        // A line ending without punctuation (a list item) still gets a pause.
        if (speakable && /\n\s*$/.test(segment) && !/[.!?:;]$/.test(speakable)) speakable += '.';
        this.rawConsumed = end;
        if (speakable) {
          this.spoken = `${this.spoken} ${speakable}`.trim();
          this.sentences.push(...sentencesOf(speakable));
        }
      }
      if (done) this.done = true;
      this.wake?.();
    },
  };
  live = l;

  const nextText = async (first: boolean): Promise<string | null> => {
    for (;;) {
      if (mine !== token) return null;
      const chunk = takeChunk(l, first);
      if (chunk) return chunk;
      if (l.done) return null;
      await new Promise<void>((r) => { l.wake = r; });
      l.wake = null;
    }
  };
  const load = (first: boolean): Promise<Blob | null> =>
    nextText(first).then((t) => (t ? synthesizeSpeech(t, { signal: ac.signal }) : null));

  void (async () => {
    try {
      let pending = load(true);
      for (;;) {
        const blob = await pending;
        if (mine !== token) return;
        if (!blob) break;
        pending = load(false);
        pending.catch(() => {}); // reported when awaited
        await playBlob(blob, mine, () => set({ state: 'speaking', speakingId: l.key }));
        if (mine !== token) return;
      }
      teardown();
      set({ state: 'idle', speakingId: null });
    } catch (err) {
      if (mine !== token) return;
      if (err instanceof DOMException && err.name === 'AbortError') return;
      teardown();
      set({
        state: 'idle',
        speakingId: null,
        error: err instanceof Error ? err.message : 'Speech synthesis failed',
        errorId: l.key,
      });
    } finally {
      if (live === l) live = null;
      resolveFinished();
    }
  })();
  return l;
}

export const useTtsStore = create<TtsStore>((set, get) => ({
  state: 'idle',
  speakingId: null,
  error: null,
  errorId: null,
  available: null,
  autoSpokenId: null,

  ensureHealth: () => {
    if (healthProbe) return healthProbe;
    healthProbe = fetchTtsHealth()
      .then((health) => {
        set({ available: health.available });
        if (!health.available) healthProbe = null;
      })
      .catch(() => {
        set({ available: false });
        healthProbe = null;
      });
    return healthProbe;
  },

  markAutoSpoken: (id: string) => set({ autoSpokenId: id }),

  speak: async (id: string, text: string) => {
    // The same reply already being spoken as it streamed: let it finish.
    if (live && live.token === token && adoptLive(id, text)) {
      set({ speakingId: id });
      return live?.finished;
    }
    const trimmed = toSpeakableText(text);
    if (!trimmed) return;
    if (splitForSpeech(trimmed).length <= 1 && firstPhraseEnd(trimmed) === 0) {
      return get().playAudio(id, (signal) => synthesizeSpeech(trimmed, { signal }));
    }
    // Sentence by sentence: the first starts within a second or two, and
    // each next piece is synthesized while the previous one plays.
    startLive(id, set).feed(text, true);
    return live?.finished;
  },

  speakLive: (key: string, text: string) => {
    if (!live || live.key !== key || live.token !== token) {
      if (!hasSpeakableStart(text)) return;
      startLive(key, set, key);
    }
    live!.feed(text, false);
  },

  playAudio: async (id: string, load: (signal: AbortSignal) => Promise<Blob>) => {
    // Bump before teardown so a synthesis still in flight is both aborted and
    // fenced off by the token, even if the abort loses the race.
    token += 1;
    const mine = token;
    teardown();
    set({ state: 'loading', speakingId: id, error: null, errorId: null });

    const ac = new AbortController();
    controller = ac;

    try {
      const blob = await load(ac.signal);
      if (mine !== token) return;

      const url = URL.createObjectURL(blob);
      objectUrl = url;
      const el = getPlayer();
      el.src = url;
      audio = el;

      el.onended = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null });
      };
      el.onerror = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null, error: 'Playback failed', errorId: id });
      };

      await el.play();
      if (mine === token) set({ state: 'speaking', speakingId: id });
    } catch (err) {
      if (mine !== token) return;
      if (err instanceof DOMException && err.name === 'AbortError') return;
      teardown();
      set({
        state: 'idle',
        speakingId: null,
        error: err instanceof Error ? err.message : 'Speech synthesis failed',
        errorId: id,
      });
    }
  },

  stop: () => {
    token += 1;
    teardown();
    set({ state: 'idle', speakingId: null, error: null, errorId: null });
  },
}));

/** Test seam: reset module-level playback handles between cases. */
export function __resetTtsForTests(): void {
  teardown();
  player = null;
  unlocked = false;
  token = 0;
  healthProbe = null;
  live = null;
  useTtsStore.setState({
    state: 'idle',
    speakingId: null,
    error: null,
    errorId: null,
    available: null,
    autoSpokenId: null,
  });
}
