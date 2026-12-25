import { describe, expect, it, beforeEach } from 'vitest';
import {
  CHAPTER_STORAGE_KEY,
  clearChapterState,
  loadChapterState,
  saveChapterState,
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
});
