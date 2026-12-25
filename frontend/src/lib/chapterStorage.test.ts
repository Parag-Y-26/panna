import { describe, expect, it, beforeEach } from 'vitest';
import {
  CHAPTER_STORAGE_KEY,
  PROFILE_STORAGE_KEY,
  clearChapterState,
  loadChapterState,
  loadReaderProfile,
  saveChapterState,
  saveReaderProfile,
} from './chapterStorage';
import type { StoryGraph, TranscriptLine } from '../types/panna';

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

describe('chapterStorage (text-only)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('saves and loads text-only chapter state under the versioned key', () => {
    saveChapterState({
      version: 1,
      finalLines: LINES,
      storyGraph: GRAPH,
      lockedNameOverrides: { ravi: 'Raavi' },
      explanationLanguage: 'ta-IN',
    });
    const raw = window.localStorage.getItem(CHAPTER_STORAGE_KEY);
    expect(raw).not.toBeNull();
    const loaded = loadChapterState();
    expect(loaded).not.toBeNull();
    expect(loaded?.finalLines).toEqual(LINES);
    expect(loaded?.storyGraph.characters[0].canonical_name).toBe('Ravi');
    expect(loaded?.lockedNameOverrides).toEqual({ ravi: 'Raavi' });
    expect(loaded?.explanationLanguage).toBe('ta-IN');
  });

  it('never persists audio/blob fields', () => {
    saveChapterState({
      version: 1,
      finalLines: LINES,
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
    window.localStorage.setItem(CHAPTER_STORAGE_KEY, JSON.stringify({ version: 2 }));
    expect(loadChapterState()).toBeNull();
  });

  it('clears saved state', () => {
    saveChapterState({
      version: 1,
      finalLines: LINES,
      storyGraph: GRAPH,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    clearChapterState();
    expect(loadChapterState()).toBeNull();
  });

  it('persists only confirmed story lines, dropping pending and fading commands', () => {
    saveChapterState({
      version: 1,
      finalLines: [
        { id: 's1', text: 'Ravi walked.', pauseMs: 0, timestamp: 't', status: 'story' },
        { id: 's2', text: 'What just happened?', pauseMs: 0, timestamp: 't', status: 'pending' },
        { id: 's3', text: 'Tamil mein batao', pauseMs: 0, timestamp: 't', status: 'fading' },
      ],
      storyGraph: GRAPH,
      lockedNameOverrides: {},
      explanationLanguage: 'hi-IN',
    });
    const loaded = loadChapterState();
    expect(loaded?.finalLines.map((l) => l.id)).toEqual(['s1']);
    expect(loaded?.finalLines.every((l) => l.status === 'story')).toBe(true);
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
