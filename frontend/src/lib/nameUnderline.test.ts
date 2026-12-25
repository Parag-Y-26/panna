import { describe, expect, it } from 'vitest';
import { collectCanonicalNames, segmentLineByNames } from './nameUnderline';
import type { StoryGraph } from '../types/panna';

const GRAPH: StoryGraph = {
  characters: [
    { id: 'c1', canonical_name: 'Ravi', aliases: [], uncertain: false, short_bio: '' },
    { id: 'c2', canonical_name: 'Meera', aliases: [], uncertain: false, short_bio: '' },
  ],
  relationships: [],
  events: [],
  summary_lines: [],
};

describe('nameUnderline', () => {
  it('collects canonical names and locked overrides, longest first', () => {
    const names = collectCanonicalNames(GRAPH, { ravi: 'Raavi' });
    expect(names).toContain('Ravi');
    expect(names).toContain('Meera');
    expect(names).toContain('Raavi');
    expect(names[0].length).toBeGreaterThanOrEqual(names[names.length - 1].length);
  });

  it('segments a line into name and plain spans with word boundaries', () => {
    const segments = segmentLineByNames('Ravi met Meera near the gate.', ['Ravi', 'Meera']);
    const names = segments.filter((s) => s.isName).map((s) => s.text);
    expect(names).toEqual(['Ravi', 'Meera']);
    expect(segments.map((s) => s.text).join('')).toBe('Ravi met Meera near the gate.');
  });

  it('does not match a name inside a larger word', () => {
    const segments = segmentLineByNames('Ravindra walked.', ['Ravi']);
    expect(segments.every((s) => !s.isName)).toBe(true);
  });

  it('handles Indic script names without splitting ligatures', () => {
    const segments = segmentLineByNames('रवि ने चाबी पाई।', ['रवि']);
    expect(segments.some((s) => s.isName && s.text === 'रवि')).toBe(true);
    expect(segments.map((s) => s.text).join('')).toBe('रवि ने चाबी पाई।');
  });

  it('returns the whole line as plain when no names are known', () => {
    expect(segmentLineByNames('Hello world.', [])).toEqual([{ text: 'Hello world.', isName: false }]);
  });
});
