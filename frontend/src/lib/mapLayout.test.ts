import { describe, expect, it } from 'vitest';
import {
  collectNewElementKeys,
  computeStoryMapLayout,
  findLayoutIssues,
  measureTextWidth,
} from './mapLayout';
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

  it('keeps zero overlaps for long Indic names on desktop and mobile', () => {
    const longIndic = ['मीरा', 'বাংলা', 'रवि', 'கார்த்திக்', 'ராதாகிருஷ்ணன்', 'ரவீந்திரநாத்'];
    for (const viewport of [
      { width: 900, height: 560 },
      { width: 440, height: 640 },
    ]) {
      const layout = computeStoryMapLayout(
        makeCharacters(longIndic),
        makeRelationships(longIndic.length),
        viewport
      );
      const issues = findLayoutIssues(layout);
      expect(issues.nodeOverlaps).toEqual([]);
      expect(issues.labelNodeOverlaps).toEqual([]);
      expect(issues.labelLabelOverlaps).toEqual([]);
      expect(issues.clippedNodes).toEqual([]);
      expect(issues.clippedLabels).toEqual([]);
    }
  });
});

describe('Indic spacing-matra width', () => {
  it('weights \\p{Mc} spacing marks far below base consonants', () => {
    // "का" = consonant क (0.68) + spacing matra ा (0.26) = 0.94 units.
    // Before the fix the matra fell through to 0.68, giving 1.36 units.
    const withMatra = measureTextWidth('का', '15px serif', 15);
    const twoConsonants = measureTextWidth('कक', '15px serif', 15);
    expect(withMatra).toBeLessThan(twoConsonants);
    expect(withMatra).toBeCloseTo(0.94 * 15, 1);
  });

  it('does not inflate long Indic names relative to base consonants', () => {
    const withMatras = measureTextWidth('मीरा', '15px serif', 15);
    const plain = measureTextWidth('ममम', '15px serif', 15);
    expect(withMatras).toBeLessThan(plain);
  });
});

describe('previousAnchors pinning', () => {
  it('keeps returning characters near prior anchors when a 5th is added', () => {
    const four = makeCharacters(INDIC_NAMES.slice(0, 4));
    const baseLayout = computeStoryMapLayout(four, makeRelationships(4), {
      width: 900,
      height: 560,
    });
    const previousAnchors: Record<string, { cx: number; cy: number }> = {};
    for (const node of baseLayout.nodes) {
      previousAnchors[node.id] = { cx: node.cx, cy: node.cy };
    }

    const five = makeCharacters(INDIC_NAMES.slice(0, 5));
    const nextLayout = computeStoryMapLayout(five, makeRelationships(5), {
      width: 900,
      height: 560,
      previousAnchors,
    });
    const issues = findLayoutIssues(nextLayout);
    expect(issues.nodeOverlaps).toEqual([]);
    expect(issues.clippedNodes).toEqual([]);
    expect(issues.clippedLabels).toEqual([]);

    // Characters 1–4 stay within a small displacement threshold.
    for (const node of nextLayout.nodes) {
      const prior = previousAnchors[node.id];
      if (!prior) {
        continue;
      }
      const displacement = Math.hypot(node.cx - prior.cx, node.cy - prior.cy);
      expect(displacement).toBeLessThan(90);
    }
  });
});

describe('collectNewElementKeys', () => {
  it('returns only newly introduced node and edge keys', () => {
    const seen = new Set<string>(['node:c1', 'edge:c1->c2']);
    const fresh = collectNewElementKeys(seen, ['c1', 'c2'], ['c1->c2', 'c2->c3']);
    expect(fresh.has('node:c1')).toBe(false);
    expect(fresh.has('edge:c1->c2')).toBe(false);
    expect(fresh.has('node:c2')).toBe(true);
    expect(fresh.has('edge:c2->c3')).toBe(true);
  });
});
