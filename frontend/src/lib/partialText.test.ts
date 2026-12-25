import { describe, expect, it } from 'vitest';
import { splitPartialText } from './partialText';

describe('splitPartialText', () => {
  it('keeps the common word prefix stable and only marks the new tail fresh', () => {
    const { stable, fresh } = splitPartialText('Ravi walked to', 'Ravi walked to the river');
    expect(stable).toBe('Ravi walked to');
    expect(fresh).toBe('the river');
  });

  it('keeps Indic words intact and never splits mid-codepoint', () => {
    const { stable, fresh } = splitPartialText('रवि ने चाबी', 'रवि ने चाबी पाई');
    expect(stable).toBe('रवि ने चाबी');
    expect(fresh).toBe('पाई');
    // Rejoining yields the exact current text.
    expect(`${stable} ${fresh}`).toBe('रवि ने चाबी पाई');
  });

  it('handles a revised trailing word (only the changed suffix is fresh)', () => {
    const { stable, fresh } = splitPartialText('Ravi walked to the riv', 'Ravi walked to the river');
    expect(stable).toBe('Ravi walked to the');
    expect(fresh).toBe('river');
  });

  it('returns the whole current text as fresh when nothing matches', () => {
    expect(splitPartialText('Meera waited', 'Ravi walked')).toEqual({
      stable: '',
      fresh: 'Ravi walked',
    });
  });

  it('returns empty parts for empty input', () => {
    expect(splitPartialText('', '')).toEqual({ stable: '', fresh: '' });
    expect(splitPartialText('Ravi', '')).toEqual({ stable: '', fresh: '' });
  });
});
