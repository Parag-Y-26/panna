import { describe, expect, it } from 'vitest';
import { findWordLineId, segmentLineForWord } from './wordHighlight';
import type { TranscriptLine } from '../types/panna';

const LINE: TranscriptLine = {
  id: 's1',
  text: 'Ravi held a small lantern in the fog.',
  pauseMs: 0,
  timestamp: 't',
  status: 'story',
};

describe('segmentLineForWord', () => {
  it('marks the matching word case-insensitively without splitting other words', () => {
    const segments = segmentLineForWord('Ravi held a small Lantern in the fog.', ['Ravi'], 'lantern');
    expect(segments.filter((s) => s.isWord).map((s) => s.text)).toEqual(['Lantern']);
    expect(segments.map((s) => s.text).join('')).toBe('Ravi held a small Lantern in the fog.');
  });

  it('keeps character-name segments while highlighting a name word', () => {
    const segments = segmentLineForWord('Ravi walked home.', ['Ravi'], 'Ravi');
    const highlighted = segments.find((s) => s.isWord);
    expect(highlighted?.text).toBe('Ravi');
    expect(highlighted?.isName).toBe(true);
  });

  it('returns plain segments when no word is highlighted', () => {
    const segments = segmentLineForWord('Ravi walked home.', ['Ravi'], null);
    expect(segments.some((s) => s.isWord)).toBe(false);
    expect(segments.map((s) => s.text).join('')).toBe('Ravi walked home.');
  });

  it('does not match partial substrings inside longer words', () => {
    const segments = segmentLineForWord('The lanterns glowed.', [], 'lantern');
    expect(segments.some((s) => s.isWord)).toBe(false);
  });
});

describe('findWordLineId', () => {
  it('prefers the backend sentence id when it exists', () => {
    const lines = [LINE, { ...LINE, id: 's2', text: 'The lantern flickered.' }];
    expect(findWordLineId(lines, 'lantern', 's1')).toBe('s1');
  });

  it('falls back to the latest line containing the word', () => {
    const lines = [LINE, { ...LINE, id: 's2', text: 'The lantern flickered.' }];
    expect(findWordLineId(lines, 'lantern', null)).toBe('s2');
  });

  it('returns null when the word is not on the page', () => {
    expect(findWordLineId([LINE], 'umbrella', null)).toBeNull();
  });
});
