import { useCallback, useEffect, useReducer, useRef } from 'react';
import type {
  AppStateName,
  ConfirmCloseResponse,
  DefineWordResponse,
  DotState,
  ExplanationLanguage,
  IntentRequest,
  IntentResponse,
  PageRecord,
  PannaView,
  RecallFeedbackResponse,
  RecallStartResponse,
  ServerEvent,
  StoryExplainResponse,
  StoryFixNameResponse,
  StoryGraph,
  StoryLanguageResponse,
  StoryWhoIsResponse,
  TranscriptLine,
  WordNote,
} from '../types/panna';
import {
  clearChapterState,
  derivePageTitle,
  loadChapterState,
  loadReaderProfile,
  saveChapterState,
  saveReaderProfile,
} from '../lib/chapterStorage';
import { useAudioStream } from './useAudioStream';
import { findWordLineId } from '../lib/wordHighlight';

const FADE_REMOVE_DELAY_MS = 460;

function debugLog(...args: unknown[]): void {
  if (import.meta.env.DEV) {
    console.debug(...args);
  }
}

const CLOSE_CONFIRM_PROMPTS: Record<ExplanationLanguage, string> = {
  'hi-IN': 'क्या आज के लिए किताब बंद कर दें?',
  'bn-IN': 'আজকের জন্য বইটা কি বন্ধ করব?',
  'gu-IN': 'શું આજ માટે પુસ્તક બંધ કરી દઈએ?',
  'kn-IN': 'ಇಂದಿಗೆ ಪುಸ್ತಕವನ್ನು ಮುಚ್ಚೋಣವೇ?',
  'ml-IN': 'ഇന്നത്തേക്ക് പുസ്തകം അടയ്ക്കണോ?',
  'mr-IN': 'आजसाठी पुस्तक बंद करूया का?',
  'od-IN': 'ଆଜି ପାଇଁ ବହିଟି ବନ୍ଦ କରିବି କି?',
  'pa-IN': 'ਕੀ ਅੱਜ ਲਈ ਕਿਤਾਬ ਬੰਦ ਕਰ ਦੇਈਏ?',
  'ta-IN': 'இன்றைக்குப் புத்தகத்தை மூடலாமா?',
  'te-IN': 'ఈరోజుకు పుస్తకం మూసేద్దామా?',
  'en-IN': 'Should I close the book for today?',
};

const RECALL_START_FALLBACK_MESSAGES: Record<ExplanationLanguage, string> = {
  'hi-IN': 'अभी सवाल तैयार नहीं हो पाए — चलिए पढ़ना जारी रखते हैं।',
  'bn-IN': 'এখন প্রশ্ন তৈরি করা গেল না — চলো পড়া চালিয়ে যাই।',
  'gu-IN': 'હમણાં પ્રશ્નો તૈયાર ન થઈ શક્યા — ચાલો વાંચવાનું ચાલુ રાખીએ.',
  'kn-IN': 'ಈಗ ಪ್ರಶ್ನೆಗಳನ್ನು ಸಿದ್ಧಪಡಿಸಲು ಆಗಲಿಲ್ಲ — ಓದುವುದನ್ನು ಮುಂದುವರಿಸೋಣ.',
  'ml-IN': 'ഇപ്പോൾ ചോദ്യങ്ങൾ തയ്യാറാക്കാനായില്ല — വായന തുടരാം.',
  'mr-IN': 'आता प्रश्न तयार होऊ शकले नाहीत — चला वाचन सुरू ठेवूया.',
  'od-IN': 'ଏବେ ପ୍ରଶ୍ନ ପ୍ରସ୍ତୁତ ହୋଇପାରିଲା ନାହିଁ — ଚାଲନ୍ତୁ ପଢ଼ିବା ଜାରି ରଖିବା।',
  'pa-IN': 'ਹੁਣ ਸਵਾਲ ਤਿਆਰ ਨਹੀਂ ਹੋ ਸਕੇ — ਚੱਲੋ ਪੜ੍ਹਨਾ ਜਾਰੀ ਰੱਖੀਏ।',
  'ta-IN': 'இப்போது கேள்விகள் தயாராகவில்லை — தொடர்ந்து படிக்கலாம்.',
  'te-IN': 'ఇప్పుడు ప్రశ్నలు సిద్ధం కాలేదు — చదవడం కొనసాగిద్దాం.',
  'en-IN': 'Could not prepare recall questions right now — back to reading.',
};

// Mirrors backend/story_engine.py RECALL_FALLBACK_FEEDBACK across all 11 languages (Odia=od-IN).
const RECALL_FALLBACK_FEEDBACK: Record<ExplanationLanguage, string> = {
  'hi-IN': 'बढ़िया कोशिश, चलिए आगे बढ़ते हैं।',
  'bn-IN': 'ভালো চেষ্টা, চলো পরের প্রশ্নে যাই।',
  'gu-IN': 'સરસ પ્રયાસ, ચાલો આગળ વધીએ.',
  'kn-IN': 'ಒಳ್ಳೆಯ ಪ್ರಯತ್ನ, ಮುಂದಿನ ಪ್ರಶ್ನೆಗೆ ಹೋಗೋಣ.',
  'ml-IN': 'നല്ല ശ്രമം, അടുത്ത ചോദ്യത്തിലേക്ക് പോകാം.',
  'mr-IN': 'छान प्रयत्न, चला पुढे जाऊया.',
  'od-IN': 'ଭଲ ଚେଷ୍ଟା, ଚାଲନ୍ତୁ ପରବର୍ତ୍ତୀ ପ୍ରଶ୍ନକୁ ଯିବା।',
  'pa-IN': 'ਵਧੀਆ ਕੋਸ਼ਿਸ਼, ਚੱਲੋ ਅੱਗੇ ਵਧੀਏ।',
  'ta-IN': 'நல்ல முயற்சி, அடுத்த கேள்விக்குப் போகலாம்.',
  'te-IN': 'మంచి ప్రయత్నం, తర్వాతి ప్రశ్నకు వెళ్దాం.',
  'en-IN': 'Good try — let us move to the next question.',
};

// Spoken confirmation after a reader name correction, localized across all 11 languages.
const FIX_NAME_CONFIRMATION_PREFIX: Record<ExplanationLanguage, string> = {
  'hi-IN': 'ठीक है — ',
  'bn-IN': 'ঠিক আছে — ',
  'gu-IN': 'બરાબર — ',
  'kn-IN': 'ಸರಿ — ',
  'ml-IN': 'ശരി — ',
  'mr-IN': 'ठीक आहे — ',
  'od-IN': 'ଠିକ୍ ଅଛି — ',
  'pa-IN': 'ਠੀਕ ਹੈ — ',
  'ta-IN': 'சரி — ',
  'te-IN': 'సరే — ',
  'en-IN': 'Got it — ',
};

/** Confirmed story lines only (drops transient pending/fading voice commands). */
export function storyLinesFromSaved(lines: TranscriptLine[]): TranscriptLine[] {
  return lines.filter((line) => line.status === 'story');
}

// Localized "Previously…" recap prefix for reopening a saved chapter.
const PREVIOUSLY_PREFIX: Record<ExplanationLanguage, string> = {
  'hi-IN': 'पहले तक — ',
  'bn-IN': 'আগে পর্যন্ত — ',
  'gu-IN': 'અગાઉ સુધી — ',
  'kn-IN': 'ಹಿಂದಿನವರೆಗೆ — ',
  'ml-IN': 'മുമ്പ് വരെ — ',
  'mr-IN': 'आधीपर्यंत — ',
  'od-IN': 'ପୂର୍ବରୁ — ',
  'pa-IN': 'ਪਹਿਲਾਂ ਤੱਕ — ',
  'ta-IN': 'முன்பு வரை — ',
  'te-IN': 'ఇంతకు ముందు — ',
  'en-IN': 'Previously — ',
};

/** Build a brief, spoiler-free 1–2 sentence recap strictly from the saved story graph. */
export function buildPreviouslyRecap(
  graph: StoryGraph,
  language: ExplanationLanguage
): string {
  const summary = graph.summary_lines.map((line) => line.trim()).filter(Boolean).slice(0, 2);
  if (summary.length === 0) {
    return '';
  }
  const prefix = PREVIOUSLY_PREFIX[language] ?? 'Previously — ';
  return `${prefix}${summary.join(' ')}`;
}

const EMPTY_STORY_GRAPH: StoryGraph = {
  characters: [],
  relationships: [],
  events: [],
  summary_lines: [],
};

let pageIdCounter = 0;

function createPageRecord(pageNumber: number, lines: TranscriptLine[] = []): PageRecord {
  const now = new Date().toISOString();
  pageIdCounter += 1;
  return {
    id: `page-${pageNumber}-${pageIdCounter}`,
    pageNumber,
    title: derivePageTitle(lines),
    lines,
    createdAt: now,
    updatedAt: now,
  };
}

function withActivePageLines(state: PannaState, lines: TranscriptLine[]): PannaState {
  const pages = state.pages.map((page) =>
    page.id === state.activePageId
      ? { ...page, lines, title: derivePageTitle(lines), updatedAt: new Date().toISOString() }
      : page
  );
  return { ...state, finalLines: lines, pages };
}

/** Drop transient pending/fading command lines so they never linger on a page. */
function stripTransientLines(lines: TranscriptLine[]): TranscriptLine[] {
  return lines.filter((line) => line.status === 'story');
}

interface PannaState {
  view: PannaView;
  dotState: DotState;
  appState: AppStateName;
  explanationLanguage: ExplanationLanguage;
  finalLines: TranscriptLine[];
  pages: PageRecord[];
  activePageId: string;
  partialText: string;
  storyGraph: StoryGraph;
  focusedCharacterId: string | null;
  focusedExplanation: string | null;
  connectionNotice: string | null;
  evidenceLineId: string | null;
  wordNote: WordNote | null;
  lockedNameOverrides: Record<string, string>;
  companionName: string;
}

export type PannaAction =
  | { type: 'OPEN_COVER' }
  | { type: 'OPEN_FLYLEAF' }
  | { type: 'SET_COMPANION_NAME'; name: string }
  | { type: 'CLOSE_TO_COVER' }
  | { type: 'SET_VIEW'; view: PannaView }
  | { type: 'PARTIAL_TEXT'; text: string }
  | { type: 'FINAL_LINE'; line: TranscriptLine }
  | { type: 'MARK_LINE_STATUS'; id: string; status: TranscriptLine['status'] }
  | { type: 'REMOVE_LINE'; id: string }
  | { type: 'SET_APP_STATE'; appState: AppStateName; dotState?: DotState }
  | { type: 'SET_EXPLANATION_LANGUAGE'; language: ExplanationLanguage }
  | { type: 'SET_STORY_GRAPH'; graph: StoryGraph }
  | { type: 'SET_LOCKED_OVERRIDES'; overrides: Record<string, string> }
  | { type: 'SET_FOCUS'; characterId: string | null; explanation: string | null }
  | { type: 'SET_DOT'; dotState: DotState }
  | { type: 'SLEEP' }
  | { type: 'WAKE' }
  | { type: 'INTERRUPT_TO_READING' }
  | { type: 'SET_NOTICE'; notice: string | null }
  | { type: 'SET_CONNECTION_NOTICE'; notice: string | null }
  | { type: 'SET_EVIDENCE_LINE'; lineId: string | null }
  | { type: 'SET_WORD_NOTE'; note: WordNote | null }
  | { type: 'CREATE_PAGE' }
  | { type: 'SELECT_PAGE'; pageId: string }
  | { type: 'OPEN_INDEX' }
  | { type: 'RESTORE_CHAPTER'; finalLines: TranscriptLine[]; storyGraph: StoryGraph; explanationLanguage: ExplanationLanguage; lockedNameOverrides?: Record<string, string>; pages?: PageRecord[]; activePageId?: string }
  | { type: 'STATUS_CONNECTED' };

const INITIAL_PAGE: PageRecord = {
  id: 'page-1',
  pageNumber: 1,
  title: '',
  lines: [],
  createdAt: '1970-01-01T00:00:00.000Z',
  updatedAt: '1970-01-01T00:00:00.000Z',
};

export const INITIAL_STATE: PannaState = {
  view: 'cover',
  dotState: 'sleeping',
  appState: 'READING',
  explanationLanguage: 'hi-IN',
  finalLines: [],
  pages: [INITIAL_PAGE],
  activePageId: INITIAL_PAGE.id,
  partialText: '',
  storyGraph: EMPTY_STORY_GRAPH,
  focusedCharacterId: null,
  focusedExplanation: null,
  connectionNotice: null,
  evidenceLineId: null,
  wordNote: null,
  companionName: 'Panna',
  lockedNameOverrides: {},
};

function createSessionId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

/**
 * Voice auto-return: a narrative `story` continuation while viewing the map folds back
 * to the printed page so the newly spoken line is visible (never while Panna is speaking).
 */
export function shouldAutoReturnToReading(view: PannaView, dotState: DotState): boolean {
  return (view === 'map' || view === 'index') && dotState !== 'speaking';
}

/**
 * Quiet tap-to-fold: while listening on the story map or index, a single tap returns to the page.
 * Tap-while-speaking stays reserved for TTS barge-in interruption.
 */
export function shouldFoldMapOnTap(view: PannaView, dotState: DotState): boolean {
  return (view === 'map' || view === 'index') && dotState === 'listening';
}

/**
 * Pick the evidence line id to wash when a recall answer is missed.
 * Matches by stable sentence id (`line.id === evidence_sentence_id`) only when the
 * answer was incorrect, avoiding positional drift from pending/fading lines.
 */
export function selectEvidenceLineId(
  feedback: { correct?: boolean; evidence_sentence_id?: string | null },
  finalLines: TranscriptLine[]
): string | null {
  if (feedback.correct !== false) {
    return null;
  }
  const sentenceId = feedback.evidence_sentence_id;
  if (typeof sentenceId !== 'string' || !sentenceId) {
    return null;
  }
  const match = finalLines.find((line) => line.id === sentenceId);
  return match ? match.id : null;
}

export function pannaReducer(state: PannaState, action: PannaAction): PannaState {
  switch (action.type) {
    case 'OPEN_COVER':
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        connectionNotice: null,
      };
    case 'OPEN_FLYLEAF':
      return {
        ...state,
        view: 'flyleaf',
      };
    case 'SET_COMPANION_NAME':
      return {
        ...state,
        companionName: action.name,
      };
    case 'CLOSE_TO_COVER': {
      const freshPage = createPageRecord(1);
      return {
        ...INITIAL_STATE,
        explanationLanguage: state.explanationLanguage,
        companionName: state.companionName,
        pages: [freshPage],
        activePageId: freshPage.id,
      };
    }
    case 'SET_VIEW':
      return {
        ...state,
        view: action.view,
      };
    case 'PARTIAL_TEXT':
      return {
        ...state,
        dotState:
          !action.text ||
          state.dotState === 'speaking' ||
          state.dotState === 'reconnecting' ||
          state.dotState === 'sleeping'
            ? state.dotState
            : state.appState === 'PAUSED'
              ? 'paused'
              : 'listening',
        partialText:
          state.appState === 'PAUSED' ||
          state.appState === 'CONFIRM_CLOSE' ||
          state.appState === 'RECALL'
            ? ''
            : action.text,
      };
    case 'FINAL_LINE':
      return {
        ...withActivePageLines(state, [...state.finalLines, action.line]),
        partialText: '',
      };
    case 'MARK_LINE_STATUS':
      return withActivePageLines(
        state,
        state.finalLines.map((line) =>
          line.id === action.id ? { ...line, status: action.status } : line
        )
      );
    case 'REMOVE_LINE':
      return withActivePageLines(
        state,
        state.finalLines.filter((line) => line.id !== action.id)
      );
    case 'CREATE_PAGE': {
      const nextNumber =
        state.pages.reduce((max, page) => Math.max(max, page.pageNumber), 0) + 1;
      const freshPage = createPageRecord(nextNumber);
      const cleanedPages = state.pages.map((page) =>
        page.id === state.activePageId
          ? {
              ...page,
              lines: stripTransientLines(page.lines),
              title: derivePageTitle(stripTransientLines(page.lines)),
            }
          : page
      );
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        partialText: '',
        focusedCharacterId: null,
        focusedExplanation: null,
        connectionNotice: null,
        evidenceLineId: null,
        wordNote: null,
        pages: [...cleanedPages, freshPage],
        activePageId: freshPage.id,
        finalLines: [],
      };
    }
    case 'SELECT_PAGE': {
      const target = state.pages.find((page) => page.id === action.pageId);
      if (!target) {
        return state;
      }
      const cleanedPages = state.pages.map((page) =>
        page.id === state.activePageId
          ? {
              ...page,
              lines: stripTransientLines(page.lines),
              title: derivePageTitle(stripTransientLines(page.lines)),
            }
          : page
      );
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        partialText: '',
        focusedCharacterId: null,
        focusedExplanation: null,
        connectionNotice: null,
        evidenceLineId: null,
        wordNote: null,
        pages: cleanedPages,
        activePageId: target.id,
        finalLines: target.lines,
      };
    }
    case 'OPEN_INDEX': {
      const cleanedPages = state.pages.map((page) =>
        page.id === state.activePageId
          ? {
              ...page,
              lines: stripTransientLines(page.lines),
              title: derivePageTitle(stripTransientLines(page.lines)),
            }
          : page
      );
      return {
        ...state,
        view: 'index',
        partialText: '',
        focusedCharacterId: null,
        focusedExplanation: null,
        connectionNotice: null,
        wordNote: null,
        pages: cleanedPages,
        finalLines: stripTransientLines(state.finalLines),
      };
    }
    case 'SET_APP_STATE':
      return {
        ...state,
        appState: action.appState,
        dotState: action.dotState ?? state.dotState,
      };
    case 'SET_EXPLANATION_LANGUAGE':
      return {
        ...state,
        explanationLanguage: action.language,
      };
    case 'SET_STORY_GRAPH':
      return {
        ...state,
        storyGraph: action.graph,
      };
    case 'SET_LOCKED_OVERRIDES':
      return {
        ...state,
        lockedNameOverrides: action.overrides,
      };
    case 'SET_FOCUS':
      return {
        ...state,
        focusedCharacterId: action.characterId,
        focusedExplanation: action.explanation,
      };
    case 'SET_DOT':
      return {
        ...state,
        dotState: action.dotState,
      };
    case 'SLEEP':
      return {
        ...state,
        dotState: 'sleeping',
        partialText: '',
        connectionNotice: 'Resting quietly — tap the page to continue listening.',
      };
    case 'WAKE':
      return {
        ...state,
        dotState: state.appState === 'PAUSED' ? 'paused' : 'listening',
        connectionNotice: null,
      };
    case 'INTERRUPT_TO_READING':
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        partialText: '',
        focusedCharacterId: null,
        focusedExplanation: null,
        connectionNotice: null,
        evidenceLineId: null,
        wordNote: null,
      };
    case 'SET_NOTICE':
    case 'SET_CONNECTION_NOTICE':
      return {
        ...state,
        connectionNotice: action.notice,
      };
    case 'SET_EVIDENCE_LINE':
      return {
        ...state,
        evidenceLineId: action.lineId,
      };
    case 'SET_WORD_NOTE':
      return {
        ...state,
        wordNote: action.note,
      };
    case 'RESTORE_CHAPTER': {
      const restoredPages =
        action.pages && action.pages.length > 0
          ? action.pages
          : [
              {
                ...createPageRecord(1, action.finalLines),
                id: 'page-1',
                pageNumber: 1,
                title: derivePageTitle(action.finalLines),
              },
            ];
      const activePageId =
        action.activePageId && restoredPages.some((page) => page.id === action.activePageId)
          ? action.activePageId
          : restoredPages[0].id;
      const activePage = restoredPages.find((page) => page.id === activePageId) ?? restoredPages[0];
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        explanationLanguage: action.explanationLanguage,
        finalLines: activePage.lines,
        pages: restoredPages,
        activePageId,
        storyGraph: action.storyGraph,
        lockedNameOverrides: action.lockedNameOverrides ?? {},
        partialText: '',
        focusedCharacterId: null,
        focusedExplanation: null,
        connectionNotice: null,
        evidenceLineId: null,
        wordNote: null,
      };
    }
    case 'STATUS_CONNECTED':
      return {
        ...state,
        dotState:
          state.dotState === 'sleeping' || state.dotState === 'reconnecting'
            ? state.appState === 'PAUSED'
              ? 'paused'
              : 'listening'
            : state.dotState,
        connectionNotice: null,
      };
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter: number | null;

  constructor(status: number, code: string, message: string, retryAfter: number | null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function parseRetryAfter(headerValue: string | null): number | null {
  if (!headerValue) {
    return null;
  }
  const seconds = Number.parseInt(headerValue.trim(), 10);
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
}

export function formatWhisperError(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    if (err.status === 413 || err.code === 'session_limit_exceeded') {
      return 'This chapter is full — close the book when you are ready for a fresh page.';
    }
    if (err.status === 429 || err.code === 'rate_limited') {
      return err.retryAfter !== null
        ? `Pausing briefly — please wait ${err.retryAfter}s before trying again.`
        : 'Pausing briefly — please wait a moment before trying again.';
    }
    if (err.status === 401 || err.code === 'invalid_api_key' || err.code === 'invalid_key') {
      return 'Your Sarvam API key was rejected — update it on the flyleaf, then try again.';
    }
    if (err.status === 503 || err.code === 'missing_api_key') {
      return 'Add your Sarvam API key on the flyleaf or in backend/.env, then try again.';
    }
    if (err.code === 'invalid_llm_json') {
      return 'The companion’s analysis came back unclear — kept text on page.';
    }
    if (err.status === 502 || err.code.startsWith('prism_') || err.code === 'llm_http_error') {
      return 'The companion’s analysis is temporarily unavailable — kept text on page.';
    }
  }
  return fallback;
}

async function postJson<TResponse>(url: string, body: unknown): Promise<TResponse> {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));
    let code = 'http_error';
    let message = `HTTP ${response.status} from ${url}`;
    try {
      const errorBody: unknown = await response.json();
      if (isRecord(errorBody)) {
        const detail = errorBody.detail;
        if (isRecord(detail)) {
          if (typeof detail.code === 'string' && detail.code.trim()) {
            code = detail.code.trim();
          }
          if (typeof detail.message === 'string' && detail.message.trim()) {
            message = detail.message.trim();
          }
        } else if (typeof detail === 'string' && detail.trim()) {
          message = detail.trim();
        }
      }
    } catch {
      // Ignore non-JSON error responses and fall back to status text.
    }
    throw new ApiError(response.status, code, message, retryAfter);
  }
  return (await response.json()) as TResponse;
}

export interface UsePannaMachineResult {
  view: PannaView;
  dotState: DotState;
  appState: AppStateName;
  explanationLanguage: ExplanationLanguage;
  finalLines: TranscriptLine[];
  pages: PageRecord[];
  activePageId: string;
  partialText: string;
  storyGraph: StoryGraph;
  focusedCharacterId: string | null;
  focusedExplanation: string | null;
  connectionNotice: string | null;
  evidenceLineId: string | null;
  wordNote: WordNote | null;
  lockedNameOverrides: Record<string, string>;
  companionName: string;
  silenceMs: number;
  openCover: () => void;
  handlePageTap: () => void;
  triggerExplain: () => Promise<void>;
  updateKeyterms: (terms: string[]) => void;
  onFlyleafConfigured: (companionName: string) => void;
  openFlyleaf: () => void;
  cancelFlyleaf: () => void;
  selectPage: (pageId: string) => void;
  createPage: () => void;
  openIndex: () => void;
}

export function usePannaMachine(): UsePannaMachineResult {
  const [state, dispatch] = useReducer(pannaReducer, INITIAL_STATE);
  const sessionIdRef = useRef<string>(createSessionId());
  const lineCounterRef = useRef(0);
  const fadeTimersRef = useRef<Map<string, number>>(new Map());
  const mountedRef = useRef(true);
  const explainingRef = useRef(false);
  const routeQueueRef = useRef<Promise<void>>(Promise.resolve());
  const sessionGenRef = useRef(0);
  const turnInFlightRef = useRef(false);
  const appStateRef = useRef<AppStateName>('READING');
  const storyHistoryRef = useRef<string[]>([]);
  const sessionConfiguredRef = useRef<boolean>(true);
  const companionNameRef = useRef<string>('Panna');

  // Half-duplex TTS abort & recall session state (kept in refs to avoid stale closures).
  const speechAbortRef = useRef<AbortController | null>(null);
  const speechSeqRef = useRef(0);
  const recallQuestionsRef = useRef<string[]>([]);
  const recallIndexRef = useRef(0);
  const recallClosingRef = useRef('');
  const lockedOverridesRef = useRef<Record<string, string>>({});
  const pronunciationHintsRef = useRef<Record<string, string>>({});
  const restoredRef = useRef(false);

  // Keep the ref synced with reducer state so async callbacks read the latest overrides.
  const syncLockedOverrides = useCallback((overrides: Record<string, string>) => {
    lockedOverridesRef.current = overrides;
    dispatch({ type: 'SET_LOCKED_OVERRIDES', overrides });
  }, []);

  const stateRef = useRef<PannaState>(state);
  stateRef.current = state;

  const audioRef = useRef<ReturnType<typeof useAudioStream> | null>(null);

  const scheduleFadeRemoval = useCallback((lineId: string) => {
    dispatch({ type: 'MARK_LINE_STATUS', id: lineId, status: 'fading' });
    const existingTimer = fadeTimersRef.current.get(lineId);
    if (existingTimer !== undefined) {
      window.clearTimeout(existingTimer);
    }
    const timer = window.setTimeout(() => {
      fadeTimersRef.current.delete(lineId);
      if (mountedRef.current) {
        dispatch({ type: 'REMOVE_LINE', id: lineId });
      }
    }, FADE_REMOVE_DELAY_MS);
    fadeTimersRef.current.set(lineId, timer);
  }, []);

  const setAppStateSync = useCallback((appState: AppStateName, dotState?: DotState) => {
    appStateRef.current = appState;
    dispatch({ type: 'SET_APP_STATE', appState, dotState });
  }, []);

  const isSessionActive = useCallback(
    (gen: number) => mountedRef.current && gen === sessionGenRef.current,
    []
  );

  const enqueueRouteTask = useCallback((task: (gen: number) => Promise<void>): Promise<void> => {
    const gen = sessionGenRef.current;
    const next = routeQueueRef.current
      .then(async () => {
        if (!mountedRef.current || gen !== sessionGenRef.current) {
          return;
        }
        await task(gen);
      })
      .catch((err: unknown) => {
        debugLog('[panna:route-queue:error]', err);
      });
    routeQueueRef.current = next;
    return next;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const timers = fadeTimersRef.current;
    return () => {
      mountedRef.current = false;
      sessionGenRef.current += 1;
      routeQueueRef.current = Promise.resolve();
      turnInFlightRef.current = false;
      explainingRef.current = false;
      storyHistoryRef.current = [];
      speechAbortRef.current?.abort();
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  // On mount: load the saved companion name and check whether a Sarvam key is configured.
  useEffect(() => {
    const profile = loadReaderProfile();
    companionNameRef.current = profile.companionName;
    dispatch({ type: 'SET_COMPANION_NAME', name: profile.companionName });
    if (typeof document !== 'undefined') {
      document.title = `${profile.companionName} · पन्ना`;
    }
    let cancelled = false;
    void (async () => {
      try {
        const response = await fetch('/api/session/status');
        if (!response.ok) {
          return;
        }
        const body = (await response.json()) as { configured?: boolean };
        if (!cancelled && mountedRef.current) {
          sessionConfiguredRef.current = Boolean(body.configured);
        }
      } catch {
        // If status check fails, assume configured so the app remains usable.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Persist text-only multi-page state (never audio) whenever it changes.
  useEffect(() => {
    const hasAnyLines = state.pages.some((page) => page.lines.length > 0);
    if (
      state.view === 'cover' &&
      !hasAnyLines &&
      state.storyGraph.characters.length === 0
    ) {
      return;
    }
    saveChapterState({
      version: 2,
      pages: state.pages,
      activePageId: state.activePageId,
      storyGraph: state.storyGraph,
      lockedNameOverrides: state.lockedNameOverrides,
      explanationLanguage: state.explanationLanguage,
    });
  }, [
    state.pages,
    state.activePageId,
    state.storyGraph,
    state.lockedNameOverrides,
    state.explanationLanguage,
    state.view,
  ]);

  const cancelActiveSpeech = useCallback(() => {
    speechSeqRef.current += 1;
    speechAbortRef.current?.abort();
    speechAbortRef.current = null;
    audioRef.current?.stopPlayback();
    audioRef.current?.setMuted(false);
  }, []);

  /**
   * Synthesize via POST /api/tts (bulbul:v4-flash) and play in memory with
   * strict half-duplex mic gating. Returns true if playback finished uninterrupted.
   */
  const speakText = useCallback(
    async (text: string, languageCode: ExplanationLanguage, gen?: number): Promise<boolean> => {
      const cleaned = text.trim();
      if (!cleaned || !mountedRef.current || (gen !== undefined && gen !== sessionGenRef.current)) {
        return false;
      }

      cancelActiveSpeech();
      const mySeq = speechSeqRef.current;
      const controller = new AbortController();
      speechAbortRef.current = controller;

      // Strictly gate outgoing mic PCM before synthesis/playback begins.
      audioRef.current?.setMuted(true);
      dispatch({ type: 'SET_DOT', dotState: 'speaking' });
      dispatch({ type: 'SET_NOTICE', notice: cleaned });

      let completed = false;
      try {
        const response = await fetch('/api/tts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            text: cleaned,
            language_code: languageCode,
            pace: 0.95,
            pronunciation_hints: pronunciationHintsRef.current,
          }),
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error(`TTS HTTP ${response.status}`);
        }
        if (
          !mountedRef.current ||
          speechSeqRef.current !== mySeq ||
          controller.signal.aborted ||
          (gen !== undefined && gen !== sessionGenRef.current)
        ) {
          return false;
        }
        if (response.body) {
          completed = (await audioRef.current?.playStreamAudio(response.body)) ?? false;
        } else {
          const wavBytes = await response.arrayBuffer();
          completed = (await audioRef.current?.playWavAudio(wavBytes)) ?? false;
        }
      } catch (err) {
        if (
          controller.signal.aborted ||
          speechSeqRef.current !== mySeq ||
          (gen !== undefined && gen !== sessionGenRef.current)
        ) {
          return false;
        }
        debugLog('[panna:tts:fallback]', err);
        completed = true;
      } finally {
        if (speechSeqRef.current === mySeq) {
          speechAbortRef.current = null;
          audioRef.current?.setMuted(false);
          if (mountedRef.current && (gen === undefined || gen === sessionGenRef.current)) {
            dispatch({
              type: 'SET_DOT',
              dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
            });
          }
        }
      }
      return completed;
    },
    [cancelActiveSpeech]
  );

  const finishCloseBook = useCallback(async (expectedGen?: number) => {
    if (expectedGen !== undefined && expectedGen !== sessionGenRef.current) {
      return;
    }
    const closeGen = sessionGenRef.current + 1;
    sessionGenRef.current = closeGen;
    routeQueueRef.current = Promise.resolve();
    turnInFlightRef.current = false;
    explainingRef.current = false;
    appStateRef.current = 'READING';
    storyHistoryRef.current = [];
    for (const timer of fadeTimersRef.current.values()) {
      window.clearTimeout(timer);
    }
    fadeTimersRef.current.clear();

    cancelActiveSpeech();
    recallQuestionsRef.current = [];
    recallIndexRef.current = 0;
    recallClosingRef.current = '';
    // Closing the book deletes saved chapter state so a refresh never resurrects it.
    clearChapterState();
    try {
      await postJson<unknown>('/api/story/reset', {
        session_id: sessionIdRef.current,
        keep_language: true,
      });
    } catch (err) {
      debugLog('[panna:reset:error]', err);
    }
    if (!isSessionActive(closeGen)) {
      return;
    }
    audioRef.current?.stop();
    dispatch({ type: 'CLOSE_TO_COVER' });
  }, [cancelActiveSpeech, isSessionActive]);

  const startRecallFlow = useCallback(async (gen: number) => {
    if (!isSessionActive(gen)) {
      return;
    }
    setAppStateSync('RECALL', 'thinking');
    const lang = stateRef.current.explanationLanguage;
    try {
      const recallRes = await postJson<RecallStartResponse>('/api/story/recall/start', {
        session_id: sessionIdRef.current,
      });
      debugLog('[panna:recall:start]', recallRes);
      if (!isSessionActive(gen)) {
        return;
      }
      recallClosingRef.current = recallRes.closing_message;
      recallQuestionsRef.current = recallRes.questions;
      recallIndexRef.current = 0;

      if (recallRes.questions.length === 0) {
        const done = await speakText(recallRes.closing_message, recallRes.explanation_language, gen);
        if (done && isSessionActive(gen)) {
          await finishCloseBook(gen);
        }
        return;
      }
      await speakText(recallRes.questions[0], recallRes.explanation_language, gen);
    } catch (err) {
      debugLog('[panna:recall:error]', err);
      if (!isSessionActive(gen)) {
        return;
      }
      const fallbackMessage = RECALL_START_FALLBACK_MESSAGES[lang];
      await speakText(fallbackMessage, lang, gen);
      if (isSessionActive(gen)) {
        setAppStateSync('READING', 'listening');
        dispatch({ type: 'SET_NOTICE', notice: fallbackMessage });
      }
    }
  }, [finishCloseBook, isSessionActive, setAppStateSync, speakText]);

  const handleRecallAnswer = useCallback(
    async (answerText: string, gen: number) => {
      if (!isSessionActive(gen)) {
        return;
      }
      const idx = recallIndexRef.current;
      const questions = recallQuestionsRef.current;
      const question = questions[idx];
      const lang = stateRef.current.explanationLanguage;

      if (!question) {
        await finishCloseBook(gen);
        return;
      }

      dispatch({ type: 'SET_DOT', dotState: 'thinking' });
      let feedbackText = '';
      let missedEvidenceLineId: string | null = null;
      try {
        const fbRes = await postJson<RecallFeedbackResponse>('/api/story/recall/feedback', {
          session_id: sessionIdRef.current,
          question,
          answer: answerText,
          question_index: idx,
        });
        debugLog('[panna:recall:feedback]', fbRes);
        feedbackText = fbRes.feedback;
        missedEvidenceLineId = selectEvidenceLineId(fbRes, stateRef.current.finalLines);
      } catch (err) {
        debugLog('[panna:recall:feedback:error]', err);
        feedbackText = RECALL_FALLBACK_FEEDBACK[lang];
      }

      if (!isSessionActive(gen) || appStateRef.current !== 'RECALL') {
        return;
      }

      // Missed answer: briefly flip back to the printed page and wash the exact evidence
      // sentence in vermilion while Panna speaks the gentle correction aloud.
      if (missedEvidenceLineId) {
        dispatch({ type: 'SET_VIEW', view: 'reading' });
        dispatch({ type: 'SET_EVIDENCE_LINE', lineId: missedEvidenceLineId });
      }

      const nextIdx = idx + 1;
      if (nextIdx < questions.length) {
        recallIndexRef.current = nextIdx;
        await speakText(`${feedbackText} ${questions[nextIdx]}`, lang, gen);
        // Fade the wash once the next question begins.
        if (isSessionActive(gen)) {
          dispatch({ type: 'SET_EVIDENCE_LINE', lineId: null });
        }
        return;
      }

      const closing = recallClosingRef.current;
      const finished = await speakText(closing ? `${feedbackText} ${closing}` : feedbackText, lang, gen);
      if (isSessionActive(gen)) {
        dispatch({ type: 'SET_EVIDENCE_LINE', lineId: null });
      }
      if (finished && isSessionActive(gen) && appStateRef.current === 'RECALL') {
        await finishCloseBook(gen);
      }
    },
    [finishCloseBook, isSessionActive, speakText]
  );

  const handleCloseConfirmationAnswer = useCallback(
    async (utterance: string, gen: number) => {
      if (!isSessionActive(gen)) {
        return;
      }
      dispatch({ type: 'SET_DOT', dotState: 'thinking' });
      try {
        const confirmRes = await postJson<ConfirmCloseResponse>('/api/intent/confirm-close', {
          session_id: sessionIdRef.current,
          utterance,
        });
        debugLog('[panna:confirm-close]', confirmRes);
        if (!isSessionActive(gen)) {
          return;
        }
        if (confirmRes.decision === 'yes') {
          await startRecallFlow(gen);
          return;
        }
      } catch (err) {
        debugLog('[panna:confirm-close:error]', err);
      }
      if (isSessionActive(gen)) {
        setAppStateSync('READING', 'listening');
        dispatch({ type: 'SET_NOTICE', notice: null });
      }
    },
    [isSessionActive, setAppStateSync, startRecallFlow]
  );

  const runExplain = useCallback(async (gen: number) => {
    if (!isSessionActive(gen) || explainingRef.current) {
      return;
    }
    explainingRef.current = true;
    const sessionId = sessionIdRef.current;
    dispatch({ type: 'SET_FOCUS', characterId: null, explanation: null });
    dispatch({ type: 'SET_DOT', dotState: 'thinking' });
    dispatch({ type: 'SET_NOTICE', notice: null });
    try {
      const explainRes = await postJson<StoryExplainResponse>('/api/story/explain', {
        session_id: sessionId,
        explanation_language: stateRef.current.explanationLanguage,
        app_state: appStateRef.current,
      });
      debugLog('[panna:story]', explainRes);
      if (!isSessionActive(gen)) {
        return;
      }
      dispatch({ type: 'SET_STORY_GRAPH', graph: explainRes.story_graph });
      syncLockedOverrides(explainRes.locked_name_overrides ?? {});
      dispatch({ type: 'SET_VIEW', view: 'map' });
      // Backend is the single authority for live WS keyterms push; keep local copy for future reconnects only.
      if (explainRes.keyterms.length > 0) {
        audioRef.current?.syncLocalKeyterms(explainRes.keyterms);
      }
      if (explainRes.recovered_from_error && explainRes.warning) {
        dispatch({ type: 'SET_NOTICE', notice: explainRes.warning });
        return;
      }
      const summaryText = explainRes.story_graph.summary_lines.join(' ').trim();
      if (summaryText) {
        await speakText(summaryText, explainRes.explanation_language, gen);
      }
    } catch (err) {
      debugLog('[panna:story:error]', err);
      if (isSessionActive(gen)) {
        dispatch({
          type: 'SET_NOTICE',
          notice: formatWhisperError(
            err,
            'Could not update the story map just now — keeping the previous view.'
          ),
        });
        if (stateRef.current.storyGraph.characters.length > 0) {
          dispatch({ type: 'SET_VIEW', view: 'map' });
        }
      }
    } finally {
      explainingRef.current = false;
      if (isSessionActive(gen) && stateRef.current.dotState === 'thinking') {
        dispatch({
          type: 'SET_DOT',
          dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
        });
      }
    }
  }, [isSessionActive, speakText, syncLockedOverrides]);

  const triggerExplain = useCallback(
    () => enqueueRouteTask((gen) => runExplain(gen)),
    [enqueueRouteTask, runExplain]
  );

  const handleNonStoryAction = useCallback(
    async (line: TranscriptLine, intentRes: IntentResponse, gen: number) => {
      if (!isSessionActive(gen)) {
        return;
      }
      const sessionId = sessionIdRef.current;

      switch (intentRes.intent) {
        case 'pause':
          cancelActiveSpeech();
          setAppStateSync('PAUSED', 'paused');
          dispatch({ type: 'SET_NOTICE', notice: null });
          return;

        case 'resume':
          cancelActiveSpeech();
          setAppStateSync('READING', 'listening');
          dispatch({ type: 'SET_FOCUS', characterId: null, explanation: null });
          dispatch({ type: 'SET_VIEW', view: 'reading' });
          dispatch({ type: 'SET_NOTICE', notice: null });
          return;

        case 'close': {
          const lang = stateRef.current.explanationLanguage;
          setAppStateSync('CONFIRM_CLOSE', 'thinking');
          await speakText(CLOSE_CONFIRM_PROMPTS[lang], lang, gen);
          return;
        }

        case 'change_language': {
          const requestedLang = intentRes.target_language ?? 'unsupported';
          dispatch({ type: 'SET_DOT', dotState: 'thinking' });
          try {
            const langRes = await postJson<StoryLanguageResponse>('/api/story/language', {
              session_id: sessionId,
              explanation_language: requestedLang,
            });
            debugLog('[panna:language]', langRes);
            if (!isSessionActive(gen)) {
              return;
            }
            if (!langRes.supported) {
              const polite =
                langRes.polite_message ??
                'That language is not available yet — keeping the current language.';
              await speakText(polite, langRes.explanation_language, gen);
              return;
            }
            dispatch({ type: 'SET_EXPLANATION_LANGUAGE', language: langRes.explanation_language });
            dispatch({ type: 'SET_STORY_GRAPH', graph: langRes.story_graph });
            syncLockedOverrides(langRes.locked_name_overrides ?? {});
            dispatch({ type: 'SET_NOTICE', notice: langRes.warning ?? null });
            // Re-arm saaras:v4 auto-LID so the sticky language resets after an explicit switch.
            audioRef.current?.updateSttConfig({ languageCode: 'auto' });
            if (langRes.story_graph.characters.length > 0 && stateRef.current.view === 'map') {
              dispatch({ type: 'SET_VIEW', view: 'map' });
            }
            if (langRes.story_graph.summary_lines.length > 0 && !langRes.recovered_from_error) {
              await speakText(
                langRes.story_graph.summary_lines.join(' '),
                langRes.explanation_language,
                gen
              );
            }
          } catch (err) {
            debugLog('[panna:language:error]', err);
            if (isSessionActive(gen)) {
              dispatch({
                type: 'SET_NOTICE',
                notice: formatWhisperError(
                  err,
                  'Could not switch language just now — keeping the current language.'
                ),
              });
            }
          } finally {
            if (isSessionActive(gen) && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'explain':
          await runExplain(gen);
          return;

        case 'who_is': {
          const target = intentRes.target_character ?? intentRes.target_character_id ?? line.text;
          dispatch({ type: 'SET_DOT', dotState: 'thinking' });
          try {
            const whoRes = await postJson<StoryWhoIsResponse>('/api/story/who-is', {
              session_id: sessionId,
              character: target,
              utterance: line.text,
            });
            debugLog('[panna:who-is]', whoRes);
            if (!isSessionActive(gen)) {
              return;
            }
            if (whoRes.character_id) {
              dispatch({
                type: 'SET_FOCUS',
                characterId: whoRes.character_id,
                explanation: whoRes.explanation,
              });
              dispatch({ type: 'SET_VIEW', view: 'map' });
            }
            if (whoRes.explanation) {
              await speakText(whoRes.explanation, whoRes.explanation_language, gen);
            }
          } catch (err) {
            debugLog('[panna:who-is:error]', err);
            if (isSessionActive(gen)) {
              dispatch({
                type: 'SET_NOTICE',
                notice: formatWhisperError(
                  err,
                  'Could not look up that character just now.'
                ),
              });
            }
          } finally {
            if (isSessionActive(gen) && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'fix_name': {
          dispatch({ type: 'SET_DOT', dotState: 'thinking' });
          try {
            const fixRes = await postJson<StoryFixNameResponse>('/api/story/fix-name', {
              session_id: sessionId,
              utterance: line.text,
            });
            debugLog('[panna:fix-name]', fixRes);
            if (!isSessionActive(gen)) {
              return;
            }
            dispatch({ type: 'SET_STORY_GRAPH', graph: fixRes.story_graph });
            syncLockedOverrides(fixRes.locked_name_overrides ?? {});
            if (fixRes.corrected_name && fixRes.pronunciation_hint) {
              pronunciationHintsRef.current = {
                ...pronunciationHintsRef.current,
                [fixRes.corrected_name]: fixRes.pronunciation_hint,
              };
            }
            // Backend is the single authority for live WS keyterms push; keep local copy for future reconnects only.
            if (fixRes.keyterms.length > 0) {
              audioRef.current?.syncLocalKeyterms(fixRes.keyterms);
            }
            // Speak a short localized confirmation so the reader hears the correction landed.
            if (fixRes.corrected_name) {
              const confirmLang = stateRef.current.explanationLanguage;
              const prefix = FIX_NAME_CONFIRMATION_PREFIX[confirmLang] ?? 'Got it — ';
              await speakText(`${prefix}${fixRes.corrected_name}.`, confirmLang, gen);
            }
          } catch (err) {
            debugLog('[panna:fix-name:error]', err);
            if (isSessionActive(gen)) {
              dispatch({
                type: 'SET_NOTICE',
                notice: formatWhisperError(
                  err,
                  'Could not update that name just now.'
                ),
              });
            }
          } finally {
            if (isSessionActive(gen) && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'define_word': {
          dispatch({ type: 'SET_DOT', dotState: 'thinking' });
          try {
            const requestedLanguage =
              intentRes.target_language && intentRes.target_language !== 'unsupported'
                ? intentRes.target_language
                : undefined;
            const defRes = await postJson<DefineWordResponse>('/api/story/define-word', {
              session_id: sessionId,
              utterance: line.text,
              ...(requestedLanguage ? { target_language: requestedLanguage } : {}),
            });
            debugLog('[panna:define-word]', defRes);
            if (!isSessionActive(gen)) {
              return;
            }
            const activeLines = stateRef.current.finalLines;
            const lineId = findWordLineId(
              activeLines,
              defRes.word,
              defRes.sentence_id ?? null
            );
            if (defRes.word && defRes.meaning) {
              dispatch({
                type: 'SET_WORD_NOTE',
                note: {
                  word: defRes.word,
                  meaning: defRes.meaning,
                  language: defRes.explanation_language,
                  sentenceId: defRes.sentence_id ?? null,
                  lineId,
                },
              });
              if (stateRef.current.view !== 'reading') {
                dispatch({ type: 'SET_VIEW', view: 'reading' });
              }
            }
            if (defRes.meaning) {
              await speakText(defRes.meaning, defRes.explanation_language, gen);
            }
          } catch (err) {
            debugLog('[panna:define-word:error]', err);
            if (isSessionActive(gen)) {
              dispatch({
                type: 'SET_NOTICE',
                notice: formatWhisperError(err, 'Could not look up that word just now.'),
              });
            }
          } finally {
            if (isSessionActive(gen) && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: appStateRef.current === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'create_page': {
          // Start a fresh blank page while preserving the reader's explanation language.
          cancelActiveSpeech();
          storyHistoryRef.current = [];
          for (const timer of fadeTimersRef.current.values()) {
            window.clearTimeout(timer);
          }
          fadeTimersRef.current.clear();
          try {
            await postJson<unknown>('/api/story/reset', {
              session_id: sessionId,
              keep_language: true,
            });
          } catch (err) {
            debugLog('[panna:reset:error]', err);
          }
          if (!isSessionActive(gen)) {
            return;
          }
          setAppStateSync('READING', 'listening');
          dispatch({ type: 'CREATE_PAGE' });
          return;
        }

        case 'go_to_index': {
          cancelActiveSpeech();
          setAppStateSync('READING', 'listening');
          dispatch({ type: 'OPEN_INDEX' });
          return;
        }

        case 'story':
          return;
      }
    },
    [cancelActiveSpeech, isSessionActive, runExplain, setAppStateSync, speakText, syncLockedOverrides]
  );

  const classifyAndRoute = useCallback(
    async (
      line: TranscriptLine,
      previousTwo: string[],
      activeAppState: AppStateName,
      gen: number,
      detectedLanguage: string | null = null,
      languageProbability: number | null = null,
      recentContext: string[] = []
    ) => {
      if (!isSessionActive(gen)) {
        return;
      }

      if (activeAppState === 'CONFIRM_CLOSE') {
        scheduleFadeRemoval(line.id);
        if (turnInFlightRef.current) {
          return;
        }
        turnInFlightRef.current = true;
        try {
          await handleCloseConfirmationAnswer(line.text, gen);
        } finally {
          if (gen === sessionGenRef.current) {
            turnInFlightRef.current = false;
          }
        }
        return;
      }

      if (activeAppState === 'RECALL') {
        scheduleFadeRemoval(line.id);
        if (turnInFlightRef.current) {
          return;
        }
        turnInFlightRef.current = true;
        try {
          await handleRecallAnswer(line.text, gen);
        } finally {
          if (gen === sessionGenRef.current) {
            turnInFlightRef.current = false;
          }
        }
        return;
      }

      const payload: IntentRequest = {
        session_id: sessionIdRef.current,
        current_sentence: line.text,
        previous_two_sentences: previousTwo,
        ...(recentContext.length > 0 ? { recent_context: recentContext } : {}),
        pause_ms: line.pauseMs,
        app_state: activeAppState,
        companion_name: companionNameRef.current,
        ...(detectedLanguage ? { detected_language: detectedLanguage } : {}),
        ...(languageProbability !== null ? { language_probability: languageProbability } : {}),
      };

      let intentRes: IntentResponse;
      try {
        intentRes = await postJson<IntentResponse>('/api/intent', payload);
        debugLog('[panna:intent]', {
          sentence: line.text,
          appState: activeAppState,
          response: intentRes,
        });
      } catch (err) {
        debugLog('[panna:intent:error]', err);
        if (!isSessionActive(gen)) {
          return;
        }
        if (activeAppState === 'PAUSED') {
          scheduleFadeRemoval(line.id);
        } else {
          storyHistoryRef.current.push(line.text);
          dispatch({ type: 'MARK_LINE_STATUS', id: line.id, status: 'story' });
        }
        dispatch({
          type: 'SET_CONNECTION_NOTICE',
          notice: formatWhisperError(
            err,
            'Voice command analysis temporarily unavailable — kept text on page.'
          ),
        });
        return;
      }

      if (!isSessionActive(gen)) {
        return;
      }

      if (intentRes.intent === 'story') {
        if (activeAppState === 'PAUSED') {
          scheduleFadeRemoval(line.id);
          return;
        }
        storyHistoryRef.current.push(line.text);
        dispatch({ type: 'MARK_LINE_STATUS', id: line.id, status: 'story' });
        // Voice auto-return: a narrative continuation while viewing the map folds back
        // to the printed page so the newly spoken line is visible (never while speaking).
        if (shouldAutoReturnToReading(stateRef.current.view, stateRef.current.dotState)) {
          dispatch({ type: 'SET_VIEW', view: 'reading' });
        }
        try {
          await postJson<unknown>('/api/story/paragraph', {
            session_id: sessionIdRef.current,
            text: line.text,
            pause_ms: line.pauseMs,
            sentence_id: line.id,
          });
        } catch (err) {
          debugLog('[panna:paragraph:error]', err);
          if (
            isSessionActive(gen) &&
            err instanceof ApiError &&
            (err.status === 413 ||
              err.code === 'session_limit_exceeded' ||
              err.status === 429 ||
              err.code === 'rate_limited')
          ) {
            dispatch({
              type: 'SET_NOTICE',
              notice: formatWhisperError(
                err,
                'Could not save that line just now — pausing briefly.'
              ),
            });
          }
        }
        return;
      }

      scheduleFadeRemoval(line.id);
      await handleNonStoryAction(line, intentRes, gen);
    },
    [
      handleCloseConfirmationAnswer,
      handleNonStoryAction,
      handleRecallAnswer,
      isSessionActive,
      scheduleFadeRemoval,
    ]
  );

  const handleServerEvent = useCallback(
    (event: ServerEvent) => {
      // Strictly ignore any late transcripts arriving during SPEAKING.
      if (stateRef.current.dotState === 'speaking' && (event.type === 'partial' || event.type === 'final')) {
        return;
      }

      if (event.type === 'partial') {
        const text = event.text.trim();
        if (!text) {
          return;
        }
        dispatch({ type: 'PARTIAL_TEXT', text });
        return;
      }

      if (event.type === 'final') {
        const text = event.text.trim();
        if (!text) {
          dispatch({ type: 'PARTIAL_TEXT', text: '' });
          return;
        }
        lineCounterRef.current += 1;
        const line: TranscriptLine = {
          id: `s${lineCounterRef.current}`,
          text,
          pauseMs: event.pause_ms,
          timestamp: event.timestamp,
          status: 'pending',
        };
        dispatch({ type: 'FINAL_LINE', line });

        const capturedAppState = appStateRef.current;
        const capturedRecallIndex = recallIndexRef.current;
        if (
          (capturedAppState === 'CONFIRM_CLOSE' || capturedAppState === 'RECALL') &&
          turnInFlightRef.current
        ) {
          scheduleFadeRemoval(line.id);
          return;
        }

        void enqueueRouteTask(async (gen) => {
          const latestAppState = appStateRef.current;
          // Drop stale rapid chunks queued across a CONFIRM_CLOSE -> RECALL transition or recall index step.
          if (
            (capturedAppState === 'CONFIRM_CLOSE' && latestAppState !== 'CONFIRM_CLOSE') ||
            (capturedAppState === 'RECALL' &&
              (latestAppState !== 'RECALL' || capturedRecallIndex !== recallIndexRef.current))
          ) {
            scheduleFadeRemoval(line.id);
            return;
          }
          const previousTwo = storyHistoryRef.current.slice(-2);
          const recentContext = storyHistoryRef.current.slice(-3);
          await classifyAndRoute(
            line,
            previousTwo,
            latestAppState,
            gen,
            event.language_code ?? null,
            event.language_probability ?? null,
            recentContext
          );
        });
        return;
      }

      if (event.type === 'status') {
        if (event.status === 'connected') {
          dispatch({ type: 'STATUS_CONNECTED' });
        } else if (event.status === 'reconnecting') {
          if (stateRef.current.dotState !== 'speaking') {
            dispatch({ type: 'SET_DOT', dotState: 'reconnecting' });
          }
          dispatch({ type: 'SET_NOTICE', notice: 'Listening paused — reconnecting softly…' });
        } else if (event.status === 'error') {
          dispatch({
            type: 'SET_NOTICE',
            notice: 'The connection grew quiet — your printed lines and map are safe.',
          });
        }
        return;
      }

      if (event.type === 'error') {
        if (event.code === 'missing_api_key' || event.code === 'invalid_api_key') {
          dispatch({ type: 'SET_DOT', dotState: 'sleeping' });
          dispatch({
            type: 'SET_NOTICE',
            notice:
              event.code === 'invalid_api_key'
                ? 'Your Sarvam API key was rejected — update backend/.env, then tap to retry.'
                : 'Add your Sarvam API key in backend/.env, then tap the page to begin.',
          });
          return;
        }
        dispatch({
          type: 'SET_NOTICE',
          notice: 'The ink paused briefly — waiting to resume.',
        });
      }
    },
    [classifyAndRoute, enqueueRouteTask, scheduleFadeRemoval]
  );

  const handleSleep = useCallback(() => {
    cancelActiveSpeech();
    dispatch({ type: 'SLEEP' });
  }, [cancelActiveSpeech]);

  const handleMicError = useCallback(
    (reason: 'denied' | 'missing' | 'unsupported' | 'unknown') => {
      // Never leave the ink dot pulsing as listening when mic access fails.
      dispatch({ type: 'PARTIAL_TEXT', text: '' });
      dispatch({ type: 'SET_DOT', dotState: 'sleeping' });
      if (reason === 'denied') {
        dispatch({
          type: 'SET_NOTICE',
          notice: 'Microphone access is paused — allow your microphone, then tap to begin.',
        });
        return;
      }
      if (reason === 'missing') {
        dispatch({
          type: 'SET_NOTICE',
          notice: 'No microphone was found — connect one, then tap the page.',
        });
        return;
      }
      if (reason === 'unsupported') {
        dispatch({
          type: 'SET_NOTICE',
          notice: 'This browser cannot capture live audio.',
        });
        return;
      }
      dispatch({
        type: 'SET_NOTICE',
        notice: 'Could not open the microphone — tap the page to try again.',
      });
    },
    []
  );

  const handleSocketTerminalClose = useCallback((code: number, reason: string) => {
    if (code === 1000 && reason === 'client_closed') {
      return;
    }
    dispatch({ type: 'PARTIAL_TEXT', text: '' });
    dispatch({ type: 'SET_DOT', dotState: 'sleeping' });
    if (code === 1000 && reason === 'session_timeout') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'This reading session reached its time limit — tap the page to reconnect.',
      });
      return;
    }
    if (code === 1008 && reason === 'too_many_connections') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'Too many open reading tabs — close one, then tap the page to retry.',
      });
      return;
    }
    if (code === 1008 && reason === 'forbidden_origin') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'This page address is not permitted for live listening.',
      });
      return;
    }
    if (code === 1008 && reason === 'invalid_session_id') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'Your reading session could not be verified — tap the page to restart.',
      });
      return;
    }
    if (code === 1008 && reason === 'missing_api_key') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'Add your Sarvam API key in backend/.env, then tap the page to begin.',
      });
      return;
    }
    if (code === 1008 && reason === 'unsupported_stt_model') {
      dispatch({
        type: 'SET_NOTICE',
        notice: 'Live listening is unavailable due to an unsupported model setting.',
      });
      return;
    }
    dispatch({
      type: 'SET_NOTICE',
      notice: 'Live listening paused — tap the page to reconnect.',
    });
  }, []);

  const handleSocketDrop = useCallback(() => {
    // Keep all printed story lines and story map intact while reconnecting.
    if (stateRef.current.dotState !== 'sleeping' && stateRef.current.dotState !== 'speaking') {
      dispatch({ type: 'SET_DOT', dotState: 'reconnecting' });
    }
    dispatch({
      type: 'SET_NOTICE',
      notice: 'Listening paused — reconnecting softly…',
    });
  }, []);

  const audio = useAudioStream({
    sessionId: sessionIdRef.current,
    onEvent: handleServerEvent,
    onSleep: handleSleep,
    onMicError: handleMicError,
    onSocketDrop: handleSocketDrop,
    onSocketTerminalClose: handleSocketTerminalClose,
  });
  audioRef.current = audio;

  const openCover = useCallback(() => {
    // First run without a configured Sarvam key: turn onto the Ex Libris flyleaf.
    if (!sessionConfiguredRef.current) {
      dispatch({ type: 'OPEN_FLYLEAF' });
      return;
    }
    sessionGenRef.current += 1;
    routeQueueRef.current = Promise.resolve();
    turnInFlightRef.current = false;
    explainingRef.current = false;
    appStateRef.current = 'READING';
    storyHistoryRef.current = [];
    const gen = sessionGenRef.current;

    const saved = restoredRef.current ? null : loadChapterState();
    restoredRef.current = true;

    if (
      saved &&
      (saved.pages.some((page) => page.lines.length > 0) ||
        saved.storyGraph.characters.length > 0)
    ) {
      const activePage =
        saved.pages.find((page) => page.id === saved.activePageId) ?? saved.pages[0];
      const storyLines = storyLinesFromSaved(activePage?.lines ?? []);
      // Repopulate Prism context so the first utterances after reload see real history.
      storyHistoryRef.current = storyLines.map((line) => line.text);
      lockedOverridesRef.current = saved.lockedNameOverrides;
      dispatch({
        type: 'RESTORE_CHAPTER',
        finalLines: storyLines,
        pages: saved.pages,
        activePageId: saved.activePageId,
        storyGraph: saved.storyGraph,
        explanationLanguage: saved.explanationLanguage,
        lockedNameOverrides: saved.lockedNameOverrides,
      });
      void audio.start([companionNameRef.current]);
      void (async () => {
        try {
          await postJson<unknown>('/api/story/restore', {
            session_id: sessionIdRef.current,
            explanation_language: saved.explanationLanguage,
            read_paragraphs: storyLines.map((line) => line.text),
            sentence_ids: storyLines.map((line) => line.id),
            story_graph: saved.storyGraph,
            locked_name_overrides: saved.lockedNameOverrides,
          });
        } catch (err) {
          debugLog('[panna:restore:error]', err);
        }
        if (!isSessionActive(gen)) {
          return;
        }
        const recap = buildPreviouslyRecap(saved.storyGraph, saved.explanationLanguage);
        if (recap) {
          await speakText(recap, saved.explanationLanguage, gen);
        }
      })();
      return;
    }

    dispatch({ type: 'OPEN_COVER' });
    void audio.start([companionNameRef.current]);
  }, [audio, isSessionActive, speakText]);

  const openFlyleaf = useCallback(() => {
    dispatch({ type: 'OPEN_FLYLEAF' });
  }, []);

  const cancelFlyleaf = useCallback(() => {
    dispatch({ type: 'SET_VIEW', view: 'cover' });
  }, []);

  const onFlyleafConfigured = useCallback(
    (companionName: string) => {
      const cleaned = companionName.trim().slice(0, 32) || 'Panna';
      sessionConfiguredRef.current = true;
      companionNameRef.current = cleaned;
      saveReaderProfile(cleaned);
      dispatch({ type: 'SET_COMPANION_NAME', name: cleaned });
      if (typeof document !== 'undefined') {
        document.title = `${cleaned} · पन्ना`;
      }
      // Continue into the reading page and open the mic stream.
      sessionGenRef.current += 1;
      routeQueueRef.current = Promise.resolve();
      turnInFlightRef.current = false;
      explainingRef.current = false;
      appStateRef.current = 'READING';
      storyHistoryRef.current = [];
      dispatch({ type: 'OPEN_COVER' });
      void audio.start([cleaned]);
    },
    [audio]
  );

  const handlePageTap = useCallback(() => {
    const current = stateRef.current;
    // Tap during SPEAKING: stop audio, drop buffer, unmute mic, return seamlessly to READING.
    if (current.dotState === 'speaking') {
      cancelActiveSpeech();
      turnInFlightRef.current = false;
      appStateRef.current = 'READING';
      recallQuestionsRef.current = [];
      recallIndexRef.current = 0;
      dispatch({ type: 'INTERRUPT_TO_READING' });
      return;
    }
    if (current.dotState === 'sleeping') {
      dispatch({ type: 'WAKE' });
      void audio.wake();
      return;
    }
    // Quiet tap-to-fold: while listening on the story map, a single tap returns to the page.
    if (shouldFoldMapOnTap(current.view, current.dotState)) {
      dispatch({ type: 'SET_VIEW', view: 'reading' });
    }
  }, [audio, cancelActiveSpeech]);

  const selectPage = useCallback((pageId: string) => {
    cancelActiveSpeech();
    appStateRef.current = 'READING';
    dispatch({ type: 'SELECT_PAGE', pageId });
  }, [cancelActiveSpeech]);

  const createPage = useCallback(() => {
    cancelActiveSpeech();
    appStateRef.current = 'READING';
    dispatch({ type: 'CREATE_PAGE' });
  }, [cancelActiveSpeech]);

  const openIndex = useCallback(() => {
    cancelActiveSpeech();
    appStateRef.current = 'READING';
    dispatch({ type: 'OPEN_INDEX' });
  }, [cancelActiveSpeech]);

  // Hidden Spacebar demo shortcut triggers `explain` immediately (no visible button).
  useEffect(() => {
    const onWindowKeyDown = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || event.repeat || event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      const current = stateRef.current;
      if (current.view === 'cover') {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
      ) {
        return;
      }
      event.preventDefault();
      if (current.dotState === 'sleeping' || current.dotState === 'speaking') {
        handlePageTap();
        return;
      }
      void triggerExplain();
    };

    window.addEventListener('keydown', onWindowKeyDown);
    return () => window.removeEventListener('keydown', onWindowKeyDown);
  }, [handlePageTap, triggerExplain]);

  return {
    view: state.view,
    dotState: state.dotState,
    appState: state.appState,
    explanationLanguage: state.explanationLanguage,
    finalLines: state.finalLines,
    pages: state.pages,
    activePageId: state.activePageId,
    partialText: state.partialText,
    storyGraph: state.storyGraph,
    focusedCharacterId: state.focusedCharacterId,
    focusedExplanation: state.focusedExplanation,
    connectionNotice: state.connectionNotice,
    evidenceLineId: state.evidenceLineId,
    wordNote: state.wordNote,
    lockedNameOverrides: state.lockedNameOverrides,
    companionName: state.companionName,
    silenceMs: audio.silenceMs,
    openCover,
    handlePageTap,
    triggerExplain,
    updateKeyterms: audio.syncLocalKeyterms,
    onFlyleafConfigured,
    openFlyleaf,
    cancelFlyleaf,
    selectPage,
    createPage,
    openIndex,
  };
}
