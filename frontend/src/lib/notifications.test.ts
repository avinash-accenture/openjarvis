import { describe, expect, it } from 'vitest';
import { keyBytes } from './notifications';

describe('keyBytes', () => {
  it('decodes the server key (base64url, no padding)', () => {
    const bytes = keyBytes('BAEC_-8');
    expect(Array.from(bytes)).toEqual([4, 1, 2, 255, 239]);
  });
});
