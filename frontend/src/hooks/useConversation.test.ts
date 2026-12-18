import { describe, expect, it } from 'vitest';
import { FOLLOW_UP_MS, isAddressed, isStopPhrase, shouldAnswer } from './useConversation';

describe('conversation stop phrases', () => {
  it('ends on a clear stop', () => {
    for (const t of ['stop', 'Stop.', 'goodbye', "that's all", 'OK, stop', 'Thank you, that\'s all']) {
      expect(isStopPhrase(t)).toBe(true);
    }
  });
  it('does not end on questions that merely contain the words', () => {
    for (const t of ['stop my 3pm meeting reminder', 'what time is the bus stop open', 'say goodbye to Sam for me']) {
      expect(isStopPhrase(t)).toBe(false);
    }
  });
});

describe('answering to Sam', () => {
  it('recognises being addressed by name', () => {
    expect(isAddressed('Hey Sam, what is the weather this Saturday?')).toBe(true);
    expect(isAddressed("What's on tomorrow, Samantha?")).toBe(true);
    expect(isAddressed('Hey Sammy what time is it')).toBe(true);
    expect(isAddressed('Did you see the game last night?')).toBe(false);
    expect(isAddressed('Samuel called earlier')).toBe(false);
  });

  it('ends talk mode with a goodbye that uses the name', () => {
    expect(isStopPhrase('Bye Sam.')).toBe(true);
    expect(isStopPhrase('Thanks Samantha, that\'s all')).toBe(true);
    expect(isStopPhrase('Sam, what time is it?')).toBe(false);
  });
});

describe('hands-free: who gets an answer', () => {
  const now = 1_000_000;
  it('answers "Sam…" always', () => {
    expect(shouldAnswer('Sam, what is on tomorrow?', { needsName: true, stayOn: true, now, followUpUntil: 0 })).toBe(true);
  });
  it('answers a follow-up without the name for a short while', () => {
    const opts = { needsName: false, stayOn: true, now, followUpUntil: now + FOLLOW_UP_MS };
    expect(shouldAnswer('and the day after?', opts)).toBe(true);
    expect(shouldAnswer('and the day after?', { ...opts, now: now + FOLLOW_UP_MS + 1 })).toBe(false);
  });
  it('ignores the room once the follow-up window has passed', () => {
    expect(shouldAnswer('did you see the game?', { needsName: false, stayOn: true, now, followUpUntil: now - 1 })).toBe(false);
  });
  it('keeps the old behaviour when hands-free is off', () => {
    expect(shouldAnswer('what is the weather?', { needsName: false, stayOn: false, now, followUpUntil: 0 })).toBe(true);
    expect(shouldAnswer('what is the weather?', { needsName: true, stayOn: false, now, followUpUntil: 0 })).toBe(false);
  });
});
