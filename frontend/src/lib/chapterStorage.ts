import type {
  ExplanationLanguage,
  PageRecord,
  RelationshipStatus,
  SceneContext,
  StoryCharacter,
  StoryGraph,
  StoryRelationship,
  TranscriptLine,
} from '../types/panna';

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
  version: 2;
  pages: PageRecord[];
  activePageId: string;
  storyGraph: StoryGraph;
  lockedNameOverrides: Record<string, string>;
  explanationLanguage: ExplanationLanguage;
}

const MAX_SCENE_TEXT_CHARS = 80;
const MAX_SCENE_KEY_OBJECTS = 5;
const MAX_SCENE_KEY_OBJECT_CHARS = 40;
const MAX_RELATIONSHIP_BASIS_CHARS = 120;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function sanitizeStringArray(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter((item): item is string => typeof item === 'string');
}

function sanitizeEvidenceIds(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
    .map((item) => item.trim());
}

function sanitizeOptionalText(raw: unknown, maxLength: number): string | null {
  if (typeof raw !== 'string') {
    return null;
  }
  const trimmed = raw.trim();
  return trimmed ? trimmed.slice(0, maxLength) : null;
}

function sanitizeKeyObjects(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const cleaned: string[] = [];
  for (const item of raw) {
    if (typeof item !== 'string') {
      continue;
    }
    const trimmed = item.trim();
    if (!trimmed) {
      continue;
    }
    cleaned.push(trimmed.slice(0, MAX_SCENE_KEY_OBJECT_CHARS));
    if (cleaned.length >= MAX_SCENE_KEY_OBJECTS) {
      break;
    }
  }
  return cleaned;
}

function sanitizeSceneContext(raw: unknown): SceneContext | null {
  if (!isRecord(raw)) {
    return null;
  }
  return {
    location: sanitizeOptionalText(raw.location, MAX_SCENE_TEXT_CHARS),
    mood_or_time: sanitizeOptionalText(raw.mood_or_time, MAX_SCENE_TEXT_CHARS),
    key_objects: sanitizeKeyObjects(raw.key_objects),
  };
}

function sanitizeCharacter(raw: unknown): StoryCharacter | null {
  if (
    !isRecord(raw) ||
    typeof raw.id !== 'string' ||
    typeof raw.canonical_name !== 'string'
  ) {
    return null;
  }
  return {
    id: raw.id,
    canonical_name: raw.canonical_name,
    aliases: sanitizeStringArray(raw.aliases),
    uncertain: typeof raw.uncertain === 'boolean' ? raw.uncertain : false,
    short_bio: typeof raw.short_bio === 'string' ? raw.short_bio : '',
    scene_location: sanitizeOptionalText(raw.scene_location, MAX_SCENE_TEXT_CHARS),
    evidence_sentence_ids: sanitizeEvidenceIds(raw.evidence_sentence_ids),
  };
}

function sanitizeRelationship(raw: unknown): StoryRelationship | null {
  if (
    !isRecord(raw) ||
    typeof raw.from !== 'string' ||
    typeof raw.to !== 'string' ||
    typeof raw.label !== 'string'
  ) {
    return null;
  }
  const status: RelationshipStatus = raw.status === 'inferred' ? 'inferred' : 'explicit';
  const confidence =
    typeof raw.confidence === 'number' &&
    Number.isFinite(raw.confidence) &&
    raw.confidence >= 0 &&
    raw.confidence <= 1
      ? raw.confidence
      : 1.0;
  const basis =
    typeof raw.basis === 'string'
      ? raw.basis.trim().slice(0, MAX_RELATIONSHIP_BASIS_CHARS)
      : '';
  return {
    from: raw.from,
    to: raw.to,
    label: raw.label,
    status,
    confidence,
    basis,
    evidence_sentence_ids: sanitizeEvidenceIds(raw.evidence_sentence_ids),
  };
}

function sanitizeStoryGraph(raw: unknown): StoryGraph {
  if (!isRecord(raw)) {
    return {
      characters: [],
      relationships: [],
      events: [],
      summary_lines: [],
      scene_context: null,
    };
  }
  const characters = Array.isArray(raw.characters)
    ? raw.characters
        .map((character) => sanitizeCharacter(character))
        .filter((character): character is StoryCharacter => character !== null)
    : [];
  const relationships = Array.isArray(raw.relationships)
    ? raw.relationships
        .map((relationship) => sanitizeRelationship(relationship))
        .filter((relationship): relationship is StoryRelationship => relationship !== null)
    : [];
  const graph: StoryGraph = {
    characters,
    relationships,
    events: sanitizeStringArray(raw.events),
    summary_lines: sanitizeStringArray(raw.summary_lines),
    scene_context: sanitizeSceneContext(raw.scene_context),
  };
  if (
    typeof raw.archived_character_count === 'number' &&
    Number.isFinite(raw.archived_character_count) &&
    raw.archived_character_count >= 0
  ) {
    graph.archived_character_count = Math.floor(raw.archived_character_count);
  }
  return graph;
}

/** Derive a short opening snippet for the index from a page's confirmed story lines. */
export function derivePageTitle(lines: TranscriptLine[]): string {
  const first = lines.find((line) => line.status === 'story' && line.text.trim().length > 0);
  if (!first) {
    return '';
  }
  const collapsed = first.text.trim().replace(/\s+/g, ' ');
  return collapsed.length > 64 ? `${collapsed.slice(0, 61).trimEnd()}…` : collapsed;
}

function sanitizeStoryLines(raw: unknown): TranscriptLine[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return (raw as TranscriptLine[])
    .filter(
      (line) =>
        isRecord(line) &&
        typeof line.text === 'string' &&
        line.status === 'story'
    )
    .map((line) => ({
      id: typeof line.id === 'string' ? line.id : `s-${Math.random().toString(36).slice(2, 8)}`,
      text: line.text,
      pauseMs: typeof line.pauseMs === 'number' && Number.isFinite(line.pauseMs) ? line.pauseMs : 0,
      timestamp: typeof line.timestamp === 'string' ? line.timestamp : new Date().toISOString(),
      status: 'story' as const,
    }));
}

function sanitizePage(raw: unknown, fallbackNumber: number): PageRecord | null {
  if (!isRecord(raw)) {
    return null;
  }
  const lines = sanitizeStoryLines(raw.lines);
  const pageNumber =
    typeof raw.pageNumber === 'number' && Number.isFinite(raw.pageNumber) && raw.pageNumber > 0
      ? Math.round(raw.pageNumber)
      : fallbackNumber;
  const now = new Date().toISOString();
  const createdAt = typeof raw.createdAt === 'string' ? raw.createdAt : now;
  const updatedAt = typeof raw.updatedAt === 'string' ? raw.updatedAt : createdAt;
  return {
    id: typeof raw.id === 'string' && raw.id.trim() ? raw.id : `page-${pageNumber}`,
    pageNumber,
    title:
      typeof raw.title === 'string' && raw.title.trim()
        ? raw.title.trim().slice(0, 80)
        : derivePageTitle(lines),
    lines,
    createdAt,
    updatedAt,
  };
}

function migrateLegacyV1(parsed: Record<string, unknown>): SavedChapterState | null {
  const lines = sanitizeStoryLines(parsed.finalLines);
  const storyGraph = sanitizeStoryGraph(parsed.storyGraph);
  const lockedNameOverrides = isRecord(parsed.lockedNameOverrides)
    ? (parsed.lockedNameOverrides as Record<string, string>)
    : {};
  const explanationLanguage =
    typeof parsed.explanationLanguage === 'string'
      ? (parsed.explanationLanguage as ExplanationLanguage)
      : 'hi-IN';
  if (lines.length === 0 && storyGraph.characters.length === 0) {
    return null;
  }
  const now = new Date().toISOString();
  const page: PageRecord = {
    id: 'page-1',
    pageNumber: 1,
    title: derivePageTitle(lines),
    lines,
    createdAt: lines[0]?.timestamp ?? now,
    updatedAt: lines[lines.length - 1]?.timestamp ?? now,
  };
  return {
    version: 2,
    pages: [page],
    activePageId: page.id,
    storyGraph,
    lockedNameOverrides,
    explanationLanguage,
  };
}

/**
 * Persist ONLY text state (pages, story graph, locked names, language).
 * Never stores audio buffers, PCM chunks, or blobs.
 * Only confirmed `story` lines are persisted — transient `pending`/`fading` voice
 * commands must never become permanent story prose.
 */
export function saveChapterState(state: SavedChapterState): void {
  if (typeof window === 'undefined' || !window.localStorage) {
    return;
  }
  try {
    const pages = state.pages.map((page) => {
      const lines = page.lines
        .filter((line) => line.status === 'story')
        .map((line) => ({
          id: line.id,
          text: line.text,
          pauseMs: line.pauseMs,
          timestamp: line.timestamp,
          status: line.status,
        }));
      return {
        id: page.id,
        pageNumber: page.pageNumber,
        title: page.title || derivePageTitle(lines),
        lines,
        createdAt: page.createdAt,
        updatedAt: page.updatedAt,
      };
    });
    const payload: SavedChapterState = {
      version: 2,
      pages,
      activePageId: state.activePageId,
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
    if (!isRecord(parsed)) {
      return null;
    }
    if (parsed.version === 1) {
      return migrateLegacyV1(parsed);
    }
    if (parsed.version !== 2) {
      return null;
    }
    const rawPages = Array.isArray(parsed.pages) ? parsed.pages : [];
    const pages = rawPages
      .map((page, idx) => sanitizePage(page, idx + 1))
      .filter((page): page is PageRecord => page !== null);
    const storyGraph = sanitizeStoryGraph(parsed.storyGraph);
    if (pages.length === 0 && storyGraph.characters.length === 0) {
      return null;
    }
    const lockedNameOverrides = isRecord(parsed.lockedNameOverrides)
      ? (parsed.lockedNameOverrides as Record<string, string>)
      : {};
    const explanationLanguage =
      typeof parsed.explanationLanguage === 'string'
        ? (parsed.explanationLanguage as ExplanationLanguage)
        : 'hi-IN';
    const activePageId =
      typeof parsed.activePageId === 'string' &&
      pages.some((page) => page.id === parsed.activePageId)
        ? parsed.activePageId
        : (pages[0]?.id ?? '');
    return {
      version: 2,
      pages,
      activePageId,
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
