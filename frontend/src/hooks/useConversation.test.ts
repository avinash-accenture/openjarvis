import { describe, expect, it } from 'vitest';
import { isAddressed, isStopPhrase } from './useConversation';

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
