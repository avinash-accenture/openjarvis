import { describe, expect, it } from 'vitest';
import { isStopPhrase } from './useConversation';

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
