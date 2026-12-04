import { describe, expect, it } from 'vitest';
import { toSpeakableText } from './message-text';

describe('toSpeakableText', () => {
  it('removes emphasis markers so they are not read aloud', () => {
    expect(toSpeakableText('This is **very important** and *useful*.')).toBe(
      'This is very important and useful.',
    );
  });

  it('drops headings, bullets and numbering and pauses between lines', () => {
    const out = toSpeakableText('## Steps\n- first\n- second\n1. third');
    expect(out).toBe('Steps. first. second. third.');
  });

  it('keeps link text, drops URLs and inline code ticks', () => {
    expect(toSpeakableText('See [the docs](https://x.dev/a) and run `ls` now. https://x.dev')).toBe(
      'See the docs and run ls now.',
    );
  });

  it('replaces code blocks and removes emoji and think tags', () => {
    const out = toSpeakableText('<think>hmm</think>Done 😀\n```py\nprint(1)\n```');
    expect(out).toContain('code block omitted');
    expect(out).not.toMatch(/print|😀|think|hmm/);
  });

  it('keeps snake_case words intact', () => {
    expect(toSpeakableText('use file_read now')).toBe('use file_read now');
  });
});

describe('speaking answers with sources', () => {
  it('drops source ids and reads @ as "at"', () => {
    expect(toSpeakableText('- 10 AM: Soccer @ Riverside Park [e06be531d]: rain likely. Mail from Sam [m1234, m5678].'))
      .toBe('10 AM: Soccer at Riverside Park: rain likely. Mail from Sam.');
  });
});

describe('speaking forecasts', () => {
  it('reads temperatures as degrees', () => {
    expect(toSpeakableText('Forecast: 32°F, clear skies.')).toBe('Forecast: 32 degrees, clear skies.');
  });
});

describe('speaking short calendar style', () => {
  it('reads times, days and months in full', () => {
    expect(toSpeakableText('There is 1 upcoming event on Sun at 4:30p at Bass Pro Shops, Sayreville, NJ: Fishing [e0f360b3c]. The forecast is 32°F with clear skies.'))
      .toBe('There is 1 upcoming event on Sunday at 4:30 PM at Bass Pro Shops, Sayreville, NJ: Fishing. The forecast is 32 degrees with clear skies.');
    expect(toSpeakableText('Sun, Dec 13 at 10a')).toBe('Sunday, December 13 at 10 AM');
  });
  it('leaves ordinary words alone', () => {
    expect(toSpeakableText('The sun is out. I am at 5 pm, about 4 apples.')).toBe('The sun is out. I am at 5 pm, about 4 apples.');
  });
});
