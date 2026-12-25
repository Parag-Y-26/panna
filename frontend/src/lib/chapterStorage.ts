import type { ExplanationLanguage, StoryGraph, TranscriptLine } from '../types/panna';

export const CHAPTER_STORAGE_KEY = 'panna_chapter_v1';
export const PROFILE_STORAGE_KEY = 'panna_profile_v1';

export interface ReaderProfile {
  version: 1;
  companionName: string;
}

const DEFAULT_COMPANION_NAME = 'Panna';

/** Persist non-sensitive reader profile (companion name only — never the API key). */
export function saveReaderProfile(companionName: string): void {
  if (typeof window === 'undefined' || !window.localStorage) {
    return;
  }
  try {
    const cleaned = companionName.trim().slice(0, 32) || DEFAULT_COMPANION_NAME;
    const payload: ReaderProfile = { version: 1, companionName: cleaned };
    window.localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage errors.
  }
}

export function loadReaderProfile(): ReaderProfile {
  if (typeof window === 'undefined' || !window.localStorage) {
    return { version: 1, companionName: DEFAULT_COMPANION_NAME };
  }
  try {
    const raw = window.localStorage.getItem(PROFILE_STORAGE_KEY);
    if (!raw) {
      return { version: 1, companionName: DEFAULT_COMPANION_NAME };
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || parsed.version !== 1) {
      return { version: 1, companionName: DEFAULT_COMPANION_NAME };
    }
    const name =
      typeof parsed.companionName === 'string' && parsed.companionName.trim()
        ? parsed.companionName.trim().slice(0, 32)
        : DEFAULT_COMPANION_NAME;
    return { version: 1, companionName: name };
  } catch {
    return { version: 1, companionName: DEFAULT_COMPANION_NAME };
  }
}

export interface SavedChapterState {
  version: 1;
  finalLines: TranscriptLine[];
  storyGraph: StoryGraph;
  lockedNameOverrides: Record<string, string>;
  explanationLanguage: ExplanationLanguage;
}

const EMPTY_GRAPH: StoryGraph = {
  characters: [],
  relationships: [],
  events: [],
  summary_lines: [],
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

/**
 * Persist ONLY text state (transcript lines, story graph, locked names, language).
 * Never stores audio buffers, PCM chunks, or blobs.
 * Only confirmed `story` lines are persisted — transient `pending`/`fading` voice
 * commands must never become permanent story prose.
 */
export function saveChapterState(state: SavedChapterState): void {
  if (typeof window === 'undefined' || !window.localStorage) {
    return;
  }
  try {
    const payload: SavedChapterState = {
      version: 1,
      finalLines: state.finalLines
        .filter((line) => line.status === 'story')
        .map((line) => ({
          id: line.id,
          text: line.text,
          pauseMs: line.pauseMs,
          timestamp: line.timestamp,
          status: line.status,
        })),
      storyGraph: state.storyGraph,
      lockedNameOverrides: state.lockedNameOverrides,
      explanationLanguage: state.explanationLanguage,
    };
    window.localStorage.setItem(CHAPTER_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Storage may be unavailable (private mode/quota); persistence is best-effort.
  }
}

export function loadChapterState(): SavedChapterState | null {
  if (typeof window === 'undefined' || !window.localStorage) {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(CHAPTER_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || parsed.version !== 1) {
      return null;
    }
    const finalLines = Array.isArray(parsed.finalLines)
      ? (parsed.finalLines as TranscriptLine[]).filter(
          (line) => isRecord(line) && typeof line.text === 'string' && line.status === 'story'
        )
      : [];
    const storyGraph = isRecord(parsed.storyGraph)
      ? (parsed.storyGraph as unknown as StoryGraph)
      : EMPTY_GRAPH;
    const lockedNameOverrides = isRecord(parsed.lockedNameOverrides)
      ? (parsed.lockedNameOverrides as Record<string, string>)
      : {};
    const explanationLanguage =
      typeof parsed.explanationLanguage === 'string'
        ? (parsed.explanationLanguage as ExplanationLanguage)
        : 'hi-IN';
    return {
      version: 1,
      finalLines,
      storyGraph,
      lockedNameOverrides,
      explanationLanguage,
    };
  } catch {
    return null;
  }
}

export function clearChapterState(): void {
  if (typeof window === 'undefined' || !window.localStorage) {
    return;
  }
  try {
    window.localStorage.removeItem(CHAPTER_STORAGE_KEY);
  } catch {
    // Ignore storage errors.
  }
}
