import { describe, expect, it } from 'vitest';
import { computeStoryMapLayout, findLayoutIssues } from './mapLayout';
import type { StoryCharacter, StoryRelationship } from '../types/panna';

function makeCharacters(names: string[]): StoryCharacter[] {
  return names.map((name, idx) => ({
    id: `c${idx + 1}`,
    canonical_name: name,
    aliases: [],
    uncertain: idx % 3 === 0,
    short_bio: `Bio for ${name}`,
  }));
}

function makeRelationships(count: number): StoryRelationship[] {
  const rels: StoryRelationship[] = [];
  for (let i = 1; i < count; i += 1) {
    rels.push({ from: `c${i}`, to: `c${i + 1}`, label: 'met at gate' });
  }
  return rels;
}

const INDIC_NAMES = [
  'रवि',
  'मीरा',
  'தமிழ்',
  'கதை',
  'ଓଡ଼ିଆ',
  'ପାଣ୍ଡବ',
  'বাংলা',
  'রবীন্দ্র',
  'Ravi',
  'Meera',
  'Ganesh',
  'Lakshmi',
];

describe('computeStoryMapLayout', () => {
  for (const count of [1, 2, 3, 4, 5, 6, 7, 8]) {
    it(`produces zero overlaps or clipping for ${count} characters`, () => {
      const characters = makeCharacters(INDIC_NAMES.slice(0, count));
      const relationships = makeRelationships(count);
      const layout = computeStoryMapLayout(characters, relationships, { width: 900, height: 560 });
      const issues = findLayoutIssues(layout);

      expect(layout.nodes).toHaveLength(count);
      expect(issues.nodeOverlaps).toEqual([]);
      expect(issues.labelNodeOverlaps).toEqual([]);
      expect(issues.labelLabelOverlaps).toEqual([]);
      expect(issues.clippedNodes).toEqual([]);
      expect(issues.clippedLabels).toEqual([]);
    });
  }

  it('caps displayed characters at 8', () => {
    const characters = makeCharacters(INDIC_NAMES);
    const layout = computeStoryMapLayout(characters, [], { width: 900, height: 560 });
    expect(layout.nodes).toHaveLength(8);
  });

  it('handles compact viewport without clipping', () => {
    const characters = makeCharacters(INDIC_NAMES.slice(0, 6));
    const layout = computeStoryMapLayout(characters, makeRelationships(6), {
      width: 440,
      height: 640,
    });
    const issues = findLayoutIssues(layout);
    expect(issues.clippedNodes).toEqual([]);
    expect(issues.clippedLabels).toEqual([]);
  });

  it('returns an empty layout for zero characters', () => {
    const layout = computeStoryMapLayout([], [], { width: 900, height: 560 });
    expect(layout.nodes).toEqual([]);
    expect(layout.edges).toEqual([]);
  });
});
