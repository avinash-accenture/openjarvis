import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const spoken: string[] = [];
vi.mock('./api', () => ({
  synthesizeSpeech: vi.fn(async (text: string) => {
    spoken.push(text);
    return new Blob(['x'], { type: 'audio/wav' });
  }),
  fetchTtsHealth: vi.fn(async () => ({ available: true })),
}));

import { __resetTtsForTests, lastSentenceEnd, useTtsStore } from './tts';

class FakeAudio {
  src = '';
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  play() {
    setTimeout(() => this.onended?.(), 5);
    return Promise.resolve();
  }
  pause() {}
}

const idle = () =>
  new Promise<void>((resolve) => {
    const check = () => (useTtsStore.getState().state === 'idle' ? resolve() : setTimeout(check, 2));
    setTimeout(check, 2);
  });

beforeEach(() => {
  spoken.length = 0;
  vi.stubGlobal('Audio', FakeAudio);
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  __resetTtsForTests();
});
afterEach(() => vi.unstubAllGlobals());

describe('lastSentenceEnd', () => {
  it('finds finished sentences only', () => {
    expect(lastSentenceEnd('The forecast for Sat')).toBe(0);
    expect(lastSentenceEnd('It is 3.5 degrees')).toBe(0);
    expect(lastSentenceEnd('Rain on Saturday. Bring a')).toBe(17);
    expect(lastSentenceEnd('- 10am dentist\n- 11')).toBe(15);
  });
});

describe('speaking while the reply streams', () => {
  it('starts with the first sentence and finishes with the rest, once', async () => {
    const tts = useTtsStore.getState();
    tts.speakLive('live:c1:2', 'Saturday looks wet in Boston.');
    tts.speakLive('live:c1:2', 'Saturday looks wet in Boston. Expect rain from noon');
    await vi.waitFor(() => expect(spoken).toEqual(['Saturday looks wet in Boston.']));
    void useTtsStore.getState().speak('m7', 'Saturday looks wet in Boston. Expect rain from noon, so move the picnic.');
    await idle();
    expect(spoken).toEqual(['Saturday looks wet in Boston.', 'Expect rain from noon, so move the picnic.']);
  });

  it('never reads hidden reasoning', async () => {
    useTtsStore.getState().speakLive('live:c1:4', '<think>The user wants. Let me check.');
    await new Promise((r) => setTimeout(r, 20));
    expect(spoken).toEqual([]);
    expect(useTtsStore.getState().state).toBe('idle');
  });

  it('a different reply replaces the live one', async () => {
    useTtsStore.getState().speakLive('live:c1:6', 'First reply sentence.');
    void useTtsStore.getState().speak('old', 'Something else entirely. With two sentences that are long enough to be split into more than one piece of speech for sure, yes, really quite long indeed here.');
    await idle();
    expect(spoken[spoken.length - 1]).toContain('really quite long');
  });
});

describe('first spoken piece', () => {
  it('starts on a short phrase of a long opening sentence', async () => {
    const { firstPhraseEnd } = await import('./tts');
    const s = 'Saturday, December 5 in Boston, Massachusetts: rain, high 54°F, low 39°F, 80% chance of rain (about 0.2 in).';
    expect(s.slice(0, firstPhraseEnd(s))).toBe('Saturday, December 5 in Boston,');
    expect(firstPhraseEnd('Short and sweet, really.')).toBe(0);
  });

  it('speaks the whole reply, split at the phrase', async () => {
    void useTtsStore.getState().speak('m9', 'Your last sent email from Avi Gmail, to Priya Raman, yesterday at 4 PM, was about Saturday dinner. It says: see you at 7.');
    await idle();
    expect(spoken[0]).toBe('Your last sent email from Avi Gmail,');
    expect(spoken.join(' ')).toContain('see you at 7.');
  });
});
