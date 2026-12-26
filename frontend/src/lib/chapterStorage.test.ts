import { describe, expect, it, beforeEach } from 'vitest';
import {
  CHAPTER_STORAGE_KEY,
  PROFILE_STORAGE_KEY,
  clearChapterState,
  derivePageTitle,
  loadChapterState,
  loadReaderProfile,
  saveChapterState,
  saveReaderProfile,
} from './chapterStorage';
import type { PageRecord, StoryGraph, TranscriptLine } from '../types/panna';

// Minimal in-memory localStorage shim for the node test environment.
function installLocalStorageShim(): void {
  const store = new Map<string, string>();
  const shim = {
    getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => store.clear(),
  };
  (globalThis as unknown as { window: { localStorage: typeof shim } }).window = {
    localStorage: shim,
  };
}

installLocalStorageShim();

const GRAPH: StoryGraph = {
  characters: [
    { id: 'c1', canonical_name: 'Ravi', aliases: [], uncertain: false, short_bio: 'Boy' },
  ],
  relationships: [],
  events: ['Ravi walked.'],
  summary_lines: ['रवि चला।'],
};

const LINES: TranscriptLine[] = [
  { id: 'l1', text: 'Ravi walked.', pauseMs: 0, timestamp: 't', status: 'story' },
];

const PAGE: PageRecord = {
  id: 'page-1',
  pageNumber: 1,
  title: 'Ravi walked.',
  lines: LINES,
  createdAt: '2026-12-25T00:00:00.000Z',
  updatedAt: '2026-12-25T00:00:00.000Z',
};

describe('chapterStorage (text-only, multi-page)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('saves and loads multi-page state under the versioned key', () => {
    const page2: PageRecord = {
      id: 'page-2',
      pageNumber: 2,
      title: '',
      lines: [],
      createdAt: '2026-12-25T01:00:00.000Z',
      updatedAt: '2026-12-25T01:00:00.000Z',
    };
    saveChapterState({
      version: 2,
      pages: [PAGE, page2],
      activePageId: 'page-2',
      storyGraph: GRAPH,
      lockedNameOverrides: { ravi: 'Raavi' },
      explanationLanguage: 'ta-IN',
    });
    const raw = window.localStorage.getItem(CHAPTER_STORAGE_KEY);
    expect(raw).not.toBeNull();
    const loaded = loadChapterState();
    expect(loaded).not.toBeNull();
    expect(loaded?.version).toBe(2);
    expect(loaded?.pages).toHaveLength(2);
    expect(loaded?.pages[0].lines).toEqual(LINES);
    expect(loaded?.pages[1].lines).toEqual([]);
    expect(loaded?.activePageId).toBe('page-2');
    expect(loaded?.storyGraph.characters[0].canonical_name).toBe('Ravi');
    expect(loaded?.lockedNameOverrides).toEqual({ ravi: 'Raavi' });
    expect(loaded?.explanationLanguage).toBe('ta-IN');
  });

  it('migrates legacy v1 single-page storage into Page 1', () => {
    window.localStorage.setItem(
      CHAPTER_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        finalLines: LINES,
        storyGraph: GRAPH,
        lockedNameOverrides: { ravi: 'Raavi' },
        explanationLanguage: 'mr-IN',
      })
    );
    const loaded = loadChapterState();
    expect(loaded).not.toBeNull();
    expect(loaded?.version).toBe(2);
    expect(loaded?.pages).toHaveLength(1);
    expect(loaded?.pages[0].pageNumber).toBe(1);
    expect(loaded?.pages[0].lines).toEqual(LINES);
    expect(loaded?.activePageId).toBe(loaded?.pages[0].id);
    expect(loaded?.explanationLanguage).toBe('mr-IN');
  });

  it('never persists audio/blob fields', () => {
    saveChapterState({
      version: 2,
      pages: [PAGE],
      activePageId: 'page-1',
      storyGraph: GRAPH,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    const raw = window.localStorage.getItem(CHAPTER_STORAGE_KEY) ?? '';
    expect(raw).not.toContain('audio');
    expect(raw).not.toContain('pcm');
    expect(raw).not.toContain('blob');
  });

  it('returns null for corrupt or wrong-version data', () => {
    window.localStorage.setItem(CHAPTER_STORAGE_KEY, '{not json');
    expect(loadChapterState()).toBeNull();
    window.localStorage.setItem(CHAPTER_STORAGE_KEY, JSON.stringify({ version: 3 }));
    expect(loadChapterState()).toBeNull();
  });

  it('clears saved state', () => {
    saveChapterState({
      version: 2,
      pages: [PAGE],
      activePageId: 'page-1',
      storyGraph: GRAPH,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    clearChapterState();
    expect(loadChapterState()).toBeNull();
  });

  it('persists only confirmed story lines, dropping pending and fading commands', () => {
    saveChapterState({
      version: 2,
      pages: [
        {
          ...PAGE,
          lines: [
            { id: 's1', text: 'Ravi walked.', pauseMs: 0, timestamp: 't', status: 'story' },
            { id: 's2', text: 'What just happened?', pauseMs: 0, timestamp: 't', status: 'pending' },
            { id: 's3', text: 'Tamil mein batao', pauseMs: 0, timestamp: 't', status: 'fading' },
          ],
        },
      ],
      activePageId: 'page-1',
      storyGraph: GRAPH,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    const loaded = loadChapterState();
    expect(loaded?.pages[0].lines.map((l) => l.id)).toEqual(['s1']);
    expect(loaded?.pages[0].lines.every((l) => l.status === 'story')).toBe(true);
  });

  it('derives a short preview snippet from the first confirmed story line', () => {
    expect(derivePageTitle(LINES)).toBe('Ravi walked.');
    expect(derivePageTitle([])).toBe('');
    const long = 'x'.repeat(100);
    expect(derivePageTitle([{ ...LINES[0], text: long }]).length).toBeLessThanOrEqual(64);
  });

  it('defaults missing scene and relationship metadata on legacy v1 snapshots', () => {
    window.localStorage.setItem(
      CHAPTER_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        finalLines: LINES,
        storyGraph: {
          characters: [
            { id: 'c1', canonical_name: 'Ravi', aliases: ['he'], uncertain: false, short_bio: 'Boy' },
          ],
          relationships: [{ from: 'c1', to: 'c2', label: 'knows' }],
          events: ['Ravi walked.'],
          summary_lines: ['रवि चला।'],
        },
        lockedNameOverrides: {},
        explanationLanguage: 'hi-IN',
      })
    );
    const loaded = loadChapterState();
    expect(loaded?.storyGraph.scene_context).toBeNull();
    expect(loaded?.storyGraph.characters[0]).toEqual({
      id: 'c1',
      canonical_name: 'Ravi',
      aliases: ['he'],
      uncertain: false,
      short_bio: 'Boy',
      scene_location: null,
      evidence_sentence_ids: [],
    });
    expect(loaded?.storyGraph.relationships[0]).toEqual({
      from: 'c1',
      to: 'c2',
      label: 'knows',
      status: 'explicit',
      confidence: 1.0,
      basis: '',
      evidence_sentence_ids: [],
    });
  });

  it('defaults missing scene and relationship metadata on older v2 snapshots', () => {
    window.localStorage.setItem(
      CHAPTER_STORAGE_KEY,
      JSON.stringify({
        version: 2,
        pages: [PAGE],
        activePageId: 'page-1',
        storyGraph: {
          characters: [
            { id: 'c1', canonical_name: 'Ravi', aliases: [], uncertain: false, short_bio: 'Boy' },
          ],
          relationships: [{ from: 'c1', to: 'c2', label: 'waits for' }],
          events: ['Ravi waited.'],
          summary_lines: ['रवि रुका।'],
        },
        lockedNameOverrides: {},
        explanationLanguage: 'hi-IN',
      })
    );
    const loaded = loadChapterState();
    expect(loaded?.storyGraph.scene_context).toBeNull();
    expect(loaded?.storyGraph.characters[0].scene_location).toBeNull();
    expect(loaded?.storyGraph.characters[0].evidence_sentence_ids).toEqual([]);
    expect(loaded?.storyGraph.relationships[0]).toEqual({
      from: 'c1',
      to: 'c2',
      label: 'waits for',
      status: 'explicit',
      confidence: 1.0,
      basis: '',
      evidence_sentence_ids: [],
    });
  });

  it('round-trips scene_context, scene_location, evidence IDs, and inferred relationships', () => {
    const richGraph: StoryGraph = {
      characters: [
        {
          id: 'c1',
          canonical_name: 'Ravi',
          aliases: ['boy'],
          uncertain: false,
          short_bio: 'Student',
          scene_location: 'Station platform',
          evidence_sentence_ids: ['s1', 's3'],
        },
        {
          id: 'c2',
          canonical_name: 'Meera',
          aliases: [],
          uncertain: true,
          short_bio: 'Traveler',
          scene_location: 'By the lamp',
          evidence_sentence_ids: ['s2'],
        },
      ],
      relationships: [
        {
          from: 'c1',
          to: 'c2',
          label: 'might know',
          status: 'inferred',
          confidence: 0.72,
          basis: 'She waved when he paused.',
          evidence_sentence_ids: ['s2', 's3'],
        },
        {
          from: 'c2',
          to: 'c1',
          label: 'greeted',
          status: 'explicit',
          confidence: 0,
          basis: '',
          evidence_sentence_ids: ['s2'],
        },
      ],
      events: ['Meera waved at Ravi.'],
      summary_lines: ['मीरा ने रवि को हाथ हिलाया।'],
      archived_character_count: 2,
      scene_context: {
        location: 'Old station',
        mood_or_time: 'Rainy evening',
        key_objects: ['brass lantern', 'folded letter'],
      },
    };
    saveChapterState({
      version: 2,
      pages: [PAGE],
      activePageId: 'page-1',
      storyGraph: richGraph,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    const loaded = loadChapterState();
    expect(loaded?.storyGraph).toEqual(richGraph);
  });

  it('falls back safely for invalid status, confidence, scene_context, and key_objects', () => {
    window.localStorage.setItem(
      CHAPTER_STORAGE_KEY,
      JSON.stringify({
        version: 2,
        pages: [PAGE],
        activePageId: 'page-1',
        storyGraph: {
          characters: [
            {
              id: 'c1',
              canonical_name: 'Ravi',
              aliases: ['he', 42],
              uncertain: 'yes',
              short_bio: null,
              scene_location: '  ' + 'a'.repeat(95),
              evidence_sentence_ids: [' s1 ', '', '   ', 7, 's2'],
            },
          ],
          relationships: [
            {
              from: 'c1',
              to: 'c2',
              label: 'knows',
              status: 'guessed',
              confidence: 1.5,
              basis: '  ' + 'b'.repeat(140),
              evidence_sentence_ids: 'not-an-array',
            },
            {
              from: 'c2',
              to: 'c1',
              label: 'watched',
              status: 'explicit',
              confidence: -0.2,
              basis: 123,
              evidence_sentence_ids: null,
            },
            {
              from: 'c1',
              to: 'c3',
              label: 'met',
              status: 'inferred',
              confidence: 'high',
              basis: null,
            },
          ],
          events: [],
          summary_lines: [],
          scene_context: {
            location: '  ' + 'l'.repeat(95),
            mood_or_time: '   ',
            key_objects: [
              '  lantern ',
              '',
              '   ',
              99,
              'x'.repeat(50),
              'map',
              'key',
              'ticket',
              'overflow',
            ],
          },
        },
        lockedNameOverrides: {},
        explanationLanguage: 'hi-IN',
      })
    );
    const loaded = loadChapterState();
    expect(loaded?.storyGraph.characters[0]).toEqual({
      id: 'c1',
      canonical_name: 'Ravi',
      aliases: ['he'],
      uncertain: false,
      short_bio: '',
      scene_location: 'a'.repeat(80),
      evidence_sentence_ids: ['s1', 's2'],
    });
    expect(loaded?.storyGraph.relationships[0]).toEqual({
      from: 'c1',
      to: 'c2',
      label: 'knows',
      status: 'explicit',
      confidence: 1.0,
      basis: 'b'.repeat(120),
      evidence_sentence_ids: [],
    });
    expect(loaded?.storyGraph.relationships[1]).toEqual({
      from: 'c2',
      to: 'c1',
      label: 'watched',
      status: 'explicit',
      confidence: 1.0,
      basis: '',
      evidence_sentence_ids: [],
    });
    expect(loaded?.storyGraph.relationships[2]).toEqual({
      from: 'c1',
      to: 'c3',
      label: 'met',
      status: 'inferred',
      confidence: 1.0,
      basis: '',
      evidence_sentence_ids: [],
    });
    expect(loaded?.storyGraph.scene_context).toEqual({
      location: 'l'.repeat(80),
      mood_or_time: null,
      key_objects: ['lantern', 'x'.repeat(40), 'map', 'key', 'ticket'],
    });

    // Non-object / array scene_context falls back to null.
    window.localStorage.setItem(
      CHAPTER_STORAGE_KEY,
      JSON.stringify({
        version: 2,
        pages: [PAGE],
        activePageId: 'page-1',
        storyGraph: {
          characters: [],
          relationships: [],
          events: [],
          summary_lines: [],
          scene_context: ['not', 'an', 'object'],
        },
        lockedNameOverrides: {},
        explanationLanguage: 'hi-IN',
      })
    );
    expect(loadChapterState()?.storyGraph.scene_context).toBeNull();
  });
});

describe('reader profile (panna_profile_v1)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('persists and loads the companion name under panna_profile_v1', () => {
    saveReaderProfile('Tara');
    const raw = window.localStorage.getItem(PROFILE_STORAGE_KEY);
    expect(raw).not.toBeNull();
    expect(loadReaderProfile()).toEqual({ version: 1, companionName: 'Tara' });
  });

  it('defaults to Panna when nothing is stored', () => {
    expect(loadReaderProfile()).toEqual({ version: 1, companionName: 'Panna' });
  });

  it('never stores an API key in the profile', () => {
    saveReaderProfile('Tara');
    const raw = window.localStorage.getItem(PROFILE_STORAGE_KEY) ?? '';
    expect(raw.toLowerCase()).not.toContain('api_key');
    expect(raw.toLowerCase()).not.toContain('apikey');
    expect(raw).not.toContain('sk_');
  });
});
