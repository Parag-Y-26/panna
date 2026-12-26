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

describe('Phase 4 d3-force layout', () => {
  it('is strictly deterministic across repeated calls with identical inputs', () => {
    const characters: StoryCharacter[] = [
      { ...makeCharacters(['Ravi'])[0], scene_location: 'Old bridge' },
      { ...makeCharacters(['Meera'])[0], id: 'c2', scene_location: 'Old bridge' },
      { ...makeCharacters(['Ganesh'])[0], id: 'c3', scene_location: 'Market' },
      { ...makeCharacters(['Lakshmi'])[0], id: 'c4', scene_location: 'Temple' },
      { ...makeCharacters(['रवि'])[0], id: 'c5', scene_location: 'Market' },
    ];
    const relationships: StoryRelationship[] = [
      { from: 'c1', to: 'c2', label: 'walked together', status: 'explicit', confidence: 0.95, basis: 'Walked over bridge.' },
      { from: 'c2', to: 'c3', label: 'possibly knows', status: 'inferred', confidence: 0.55, basis: 'Both noticed lantern.' },
      { from: 'c3', to: 'c4', label: 'greeted warmly' },
      { from: 'c4', to: 'c5', label: 'shared tea', status: 'inferred', confidence: 0.6, basis: 'Implied by dialogue.' },
    ];

    const first = computeStoryMapLayout(characters, relationships, { width: 900, height: 560 });
    const second = computeStoryMapLayout(characters, relationships, { width: 900, height: 560 });

    expect(
      first.nodes.map((n) => ({ id: n.id, cx: n.cx, cy: n.cy }))
    ).toEqual(second.nodes.map((n) => ({ id: n.id, cx: n.cx, cy: n.cy })));
    expect(
      first.edges.map((e) => ({
        key: e.key,
        labelX: e.labelX,
        labelY: e.labelY,
        path: e.path,
      }))
    ).toEqual(
      second.edges.map((e) => ({
        key: e.key,
        labelX: e.labelX,
        labelY: e.labelY,
        path: e.path,
      }))
    );
  });

  for (const count of [3, 4, 5, 6, 7, 8]) {
    for (const viewport of [
      { name: 'desktop', width: 900, height: 560 },
      { name: 'compact', width: 440, height: 640 },
    ]) {
      it(`has zero overlaps or clipping for ${count} chars (${viewport.name}) with mixed edges and scene clusters`, () => {
        const characters = makeCharacters(INDIC_NAMES.slice(0, count)).map((char, idx) => ({
          ...char,
          scene_location: idx < 2 ? 'Old bridge' : idx < 4 ? 'Tea stall' : 'Riverbank',
        }));
        const relationships = makeRelationships(count).map((rel, idx) => ({
          ...rel,
          status: idx % 2 === 1 ? ('inferred' as const) : ('explicit' as const),
          confidence: idx % 2 === 1 ? 0.55 : 1,
          basis: idx % 2 === 1 ? 'Inferred from shared silence.' : 'Stated directly.',
        }));
        if (count >= 4) {
          relationships.push({
            from: 'c1',
            to: `c${count}`,
            label: 'watched closely',
            status: 'inferred',
            confidence: 0.45,
            basis: 'Glanced across the square.',
          });
        }

        const layout = computeStoryMapLayout(characters, relationships, {
          width: viewport.width,
          height: viewport.height,
        });
        const issues = findLayoutIssues(layout);

        expect(issues.nodeOverlaps).toEqual([]);
        expect(issues.labelNodeOverlaps).toEqual([]);
        expect(issues.labelLabelOverlaps).toEqual([]);
        expect(issues.clippedNodes).toEqual([]);
        expect(issues.clippedLabels).toEqual([]);
      });
    }
  }

  it('propagates sceneLocation and relationship metadata with safe defaults', () => {
    const characters: StoryCharacter[] = [
      {
        id: 'c1',
        canonical_name: 'Ravi',
        aliases: [],
        uncertain: false,
        short_bio: 'Traveler',
        scene_location: '  Old bridge  ',
      },
      {
        id: 'c2',
        canonical_name: 'Meera',
        aliases: [],
        uncertain: false,
        short_bio: 'Poet',
        scene_location: '   ',
      },
      {
        id: 'c3',
        canonical_name: 'Ganesh',
        aliases: [],
        uncertain: false,
        short_bio: 'Boatman',
      },
    ];
    const relationships: StoryRelationship[] = [
      {
        from: 'c1',
        to: 'c2',
        label: 'spoke softly',
      },
      {
        from: 'c2',
        to: 'c3',
        label: 'trusted deeply',
        status: 'inferred',
        confidence: 1.8,
        basis: '  Stepped into his boat.  ',
      },
      {
        from: 'c1',
        to: 'c3',
        label: 'watched quietly',
        status: 'inferred',
        confidence: -0.4,
        basis: '',
      },
      {
        from: 'c3',
        to: 'c1',
        label: 'nodded back',
        status: 'explicit',
        confidence: Number.NaN,
      },
    ];

    const layout = computeStoryMapLayout(characters, relationships, { width: 900, height: 560 });
    const nodeById = new Map(layout.nodes.map((n) => [n.id, n]));
    expect(nodeById.get('c1')?.sceneLocation).toBe('Old bridge');
    expect(nodeById.get('c2')?.sceneLocation).toBeNull();
    expect(nodeById.get('c3')?.sceneLocation).toBeNull();

    const edge1 = layout.edges.find((e) => e.from === 'c1' && e.to === 'c2')!;
    const edge2 = layout.edges.find((e) => e.from === 'c2' && e.to === 'c3')!;
    const edge3 = layout.edges.find((e) => e.from === 'c1' && e.to === 'c3')!;
    const edge4 = layout.edges.find((e) => e.from === 'c3' && e.to === 'c1')!;

    expect(edge1.status).toBe('explicit');
    expect(edge1.confidence).toBe(1);
    expect(edge1.basis).toBe('');

    expect(edge2.status).toBe('inferred');
    expect(edge2.confidence).toBe(1);
    expect(edge2.basis).toBe('Stepped into his boat.');
    // Inferred edge labelBox accounts for the "~ " prefix width.
    const explicitWidthCheck = computeStoryMapLayout(
      characters,
      [{ from: 'c2', to: 'c3', label: 'trusted deeply', status: 'explicit' }],
      { width: 900, height: 560 }
    ).edges[0].labelWidth;
    expect(edge2.labelWidth).toBeGreaterThan(explicitWidthCheck);

    expect(edge3.status).toBe('inferred');
    expect(edge3.confidence).toBe(0);
    expect(edge3.basis).toBe('');

    expect(edge4.status).toBe('explicit');
    expect(edge4.confidence).toBe(1);
  });

  it('keeps returning characters closer to previousAnchors than unanchored positions', () => {
    const characters = makeCharacters(['Ravi', 'Meera', 'Ganesh', 'Lakshmi', 'Arjun']);
    const customAnchors: Record<string, { cx: number; cy: number }> = {
      c1: { cx: 190, cy: 170 },
      c2: { cx: 700, cy: 170 },
      c3: { cx: 210, cy: 400 },
      c4: { cx: 690, cy: 400 },
    };
    const rels = makeRelationships(5);

    const anchored = computeStoryMapLayout(characters, rels, {
      width: 900,
      height: 560,
      previousAnchors: customAnchors,
    });
    const unanchored = computeStoryMapLayout(characters, rels, {
      width: 900,
      height: 560,
    });

    const totalDistance = (layout: ReturnType<typeof computeStoryMapLayout>) =>
      Object.entries(customAnchors).reduce((sum, [id, anchor]) => {
        const node = layout.nodes.find((n) => n.id === id)!;
        return sum + Math.hypot(node.cx - anchor.cx, node.cy - anchor.cy);
      }, 0);

    expect(totalDistance(anchored)).toBeLessThan(totalDistance(unanchored));
    for (const [id, anchor] of Object.entries(customAnchors)) {
      const node = anchored.nodes.find((n) => n.id === id)!;
      expect(Math.hypot(node.cx - anchor.cx, node.cy - anchor.cy)).toBeLessThan(90);
    }
  });

  it('pulls characters sharing a scene_location closer together than distinct scenes', () => {
    const baseChars = makeCharacters(['Ravi', 'Meera', 'Ganesh', 'Lakshmi']);
    // Opposite corners of the initial ellipse: c1 (top) and c3 (bottom).
    const sameScene = baseChars.map((char) =>
      char.id === 'c1'
        ? { ...char, scene_location: 'Old Bridge' }
        : char.id === 'c3'
          ? { ...char, scene_location: 'old bridge' }
          : { ...char, scene_location: `Room ${char.id}` }
    );
    const distinctScenes = baseChars.map((char) => ({
      ...char,
      scene_location: `Unique ${char.id}`,
    }));

    const clusteredLayout = computeStoryMapLayout(sameScene, [], { width: 900, height: 560 });
    const separateLayout = computeStoryMapLayout(distinctScenes, [], { width: 900, height: 560 });

    const dist = (layout: ReturnType<typeof computeStoryMapLayout>, aId: string, bId: string) => {
      const a = layout.nodes.find((n) => n.id === aId)!;
      const b = layout.nodes.find((n) => n.id === bId)!;
      return Math.hypot(a.cx - b.cx, a.cy - b.cy);
    };

    expect(dist(clusteredLayout, 'c1', 'c3')).toBeLessThan(dist(separateLayout, 'c1', 'c3'));
  });
});
