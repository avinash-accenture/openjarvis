import { describe, expect, it } from 'vitest';
import { splitForSpeech } from './tts';

describe('splitForSpeech', () => {
  it('keeps short replies whole', () => {
    expect(splitForSpeech('391.')).toEqual(['391.']);
  });
  it('starts with a short piece, then larger ones, never splitting a sentence', () => {
    const text = 'You have three meetings today. ' + 'The first is at nine with Dana about the launch plan. '.repeat(12);
    const chunks = splitForSpeech(text);
    expect(chunks[0].startsWith('You have three meetings today.')).toBe(true);
    expect(chunks[0].length).toBeLessThanOrEqual(160);
    expect(chunks.length).toBeGreaterThan(1);
    expect(chunks.join(' ').replace(/\s+/g, ' ').trim()).toBe(text.replace(/\s+/g, ' ').trim());
    for (const c of chunks) expect(c.endsWith('.')).toBe(true);
  });
});
