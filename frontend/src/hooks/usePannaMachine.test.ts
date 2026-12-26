import { describe, expect, it } from 'vitest';
import source from './usePannaMachine.ts?raw';
import {
  ApiError,
  INITIAL_STATE,
  buildPreviouslyRecap,
  formatWhisperError,
  pannaReducer,
  selectEvidenceLineId,
  shouldAutoReturnToReading,
  shouldFoldMapOnTap,
  storyLinesFromSaved,
} from './usePannaMachine';
import type { StoryGraph, TranscriptLine } from '../types/panna';

const EMPTY_GRAPH: StoryGraph = {
  characters: [],
  relationships: [],
  events: [],
  summary_lines: [],
};

const LINE: TranscriptLine = {
  id: 'l1',
  text: 'Ravi walked.',
  pauseMs: 0,
  timestamp: '2026-12-25T00:00:00Z',
  status: 'pending',
};

describe('pannaReducer', () => {
  it('opens the cover into reading/listening', () => {
    const next = pannaReducer(INITIAL_STATE, { type: 'OPEN_COVER' });
    expect(next.view).toBe('reading');
    expect(next.dotState).toBe('listening');
    expect(next.appState).toBe('READING');
  });

  it('sleeps and wakes preserving paused state', () => {
    const paused = pannaReducer(INITIAL_STATE, {
      type: 'SET_APP_STATE',
      appState: 'PAUSED',
      dotState: 'paused',
    });
    const slept = pannaReducer(paused, { type: 'SLEEP' });
    expect(slept.dotState).toBe('sleeping');
    expect(slept.partialText).toBe('');
    expect(slept.connectionNotice).not.toBeNull();

    const woke = pannaReducer(slept, { type: 'WAKE' });
    expect(woke.dotState).toBe('paused');
    expect(woke.connectionNotice).toBeNull();
  });

  it('shows the story map after explain and clears focus on interrupt', () => {
    const explained = pannaReducer(INITIAL_STATE, {
      type: 'SET_STORY_GRAPH',
      graph: EMPTY_GRAPH,
    });
    const onMap = pannaReducer(explained, { type: 'SET_VIEW', view: 'map' });
    expect(onMap.view).toBe('map');

    const focused = pannaReducer(onMap, {
      type: 'SET_FOCUS',
      characterId: 'c1',
      explanation: 'Ravi is the hero.',
    });
    expect(focused.focusedCharacterId).toBe('c1');

    const interrupted = pannaReducer(focused, { type: 'INTERRUPT_TO_READING' });
    expect(interrupted.view).toBe('reading');
    expect(interrupted.dotState).toBe('listening');
    expect(interrupted.focusedCharacterId).toBeNull();
  });

  it('enters CONFIRM_CLOSE then RECALL app states', () => {
    const confirming = pannaReducer(INITIAL_STATE, {
      type: 'SET_APP_STATE',
      appState: 'CONFIRM_CLOSE',
      dotState: 'thinking',
    });
    expect(confirming.appState).toBe('CONFIRM_CLOSE');

    const recalling = pannaReducer(confirming, {
      type: 'SET_APP_STATE',
      appState: 'RECALL',
      dotState: 'thinking',
    });
    expect(recalling.appState).toBe('RECALL');
    expect(recalling.dotState).toBe('thinking');
  });

  it('suppresses partial text while in CONFIRM_CLOSE or RECALL', () => {
    const confirming = pannaReducer(INITIAL_STATE, {
      type: 'SET_APP_STATE',
      appState: 'CONFIRM_CLOSE',
      dotState: 'thinking',
    });
    const withPartial = pannaReducer(confirming, { type: 'PARTIAL_TEXT', text: 'yes' });
    expect(withPartial.partialText).toBe('');
  });

  it('appends final lines and marks status', () => {
    const withLine = pannaReducer(INITIAL_STATE, { type: 'FINAL_LINE', line: LINE });
    expect(withLine.finalLines).toHaveLength(1);
    expect(withLine.partialText).toBe('');

    const marked = pannaReducer(withLine, {
      type: 'MARK_LINE_STATUS',
      id: 'l1',
      status: 'story',
    });
    expect(marked.finalLines[0].status).toBe('story');

    const removed = pannaReducer(marked, { type: 'REMOVE_LINE', id: 'l1' });
    expect(removed.finalLines).toHaveLength(0);
  });

  it('sets a mic-error dot state and clears it on STATUS_CONNECTED', () => {
    const errored = pannaReducer(INITIAL_STATE, {
      type: 'SET_DOT',
      dotState: 'reconnecting',
    });
    expect(errored.dotState).toBe('reconnecting');

    const connected = pannaReducer(errored, { type: 'STATUS_CONNECTED' });
    expect(connected.dotState).toBe('listening');
    expect(connected.connectionNotice).toBeNull();
  });

  it('closes to cover preserving explanation language', () => {
    const tamil = pannaReducer(INITIAL_STATE, {
      type: 'SET_EXPLANATION_LANGUAGE',
      language: 'ta-IN',
    });
    const closed = pannaReducer(tamil, { type: 'CLOSE_TO_COVER' });
    expect(closed.view).toBe('cover');
    expect(closed.explanationLanguage).toBe('ta-IN');
    expect(closed.finalLines).toEqual([]);
  });

  it('folds the story map back to reading via SET_VIEW', () => {
    const onMap = pannaReducer(INITIAL_STATE, { type: 'SET_VIEW', view: 'map' });
    expect(onMap.view).toBe('map');
    const folded = pannaReducer(onMap, { type: 'SET_VIEW', view: 'reading' });
    expect(folded.view).toBe('reading');
  });
});

describe('story map return helpers', () => {
  it('auto-returns to reading on a story continuation while on the map (not speaking)', () => {
    expect(shouldAutoReturnToReading('map', 'listening')).toBe(true);
    expect(shouldAutoReturnToReading('map', 'thinking')).toBe(true);
    expect(shouldAutoReturnToReading('map', 'paused')).toBe(true);
    expect(shouldAutoReturnToReading('map', 'sleeping')).toBe(true);
  });

  it('never auto-returns while speaking or when already on the reading page', () => {
    expect(shouldAutoReturnToReading('map', 'speaking')).toBe(false);
    expect(shouldAutoReturnToReading('reading', 'listening')).toBe(false);
    expect(shouldAutoReturnToReading('cover', 'listening')).toBe(false);
  });

  it('folds the map on tap only while listening', () => {
    expect(shouldFoldMapOnTap('map', 'listening')).toBe(true);
    expect(shouldFoldMapOnTap('map', 'speaking')).toBe(false);
    expect(shouldFoldMapOnTap('map', 'sleeping')).toBe(false);
    expect(shouldFoldMapOnTap('reading', 'listening')).toBe(false);
  });
});

describe('evidence highlighting and restore', () => {
  it('sets and clears the evidence line id', () => {
    const set = pannaReducer(INITIAL_STATE, { type: 'SET_EVIDENCE_LINE', lineId: 'l2' });
    expect(set.evidenceLineId).toBe('l2');
    const cleared = pannaReducer(set, { type: 'SET_EVIDENCE_LINE', lineId: null });
    expect(cleared.evidenceLineId).toBeNull();
  });

  it('restores chapter state into reading view', () => {
    const graph: StoryGraph = {
      characters: [
        { id: 'c1', canonical_name: 'Ravi', aliases: [], uncertain: false, short_bio: 'Boy' },
      ],
      relationships: [],
      events: [],
      summary_lines: ['रवि चला।'],
    };
    const restored = pannaReducer(INITIAL_STATE, {
      type: 'RESTORE_CHAPTER',
      finalLines: [LINE],
      storyGraph: graph,
      explanationLanguage: 'ta-IN',
    });
    expect(restored.view).toBe('reading');
    expect(restored.explanationLanguage).toBe('ta-IN');
    expect(restored.finalLines).toHaveLength(1);
    expect(restored.storyGraph.characters[0].canonical_name).toBe('Ravi');
  });

  it('builds a localized Previously recap from summary lines', () => {
    const graph: StoryGraph = {
      characters: [],
      relationships: [],
      events: [],
      summary_lines: ['Ravi found a key.', 'Meera waited.'],
    };
    expect(buildPreviouslyRecap(graph, 'en-IN')).toBe('Previously — Ravi found a key. Meera waited.');
    expect(buildPreviouslyRecap(graph, 'hi-IN')).toContain('पहले तक — ');
    expect(buildPreviouslyRecap({ ...graph, summary_lines: [] }, 'en-IN')).toBe('');
  });

  it('selects the evidence line only for a missed answer by stable sentence id', () => {
    const lines: TranscriptLine[] = [
      { ...LINE, id: 's1', text: 'Ravi found a key.' },
      { ...LINE, id: 's2', text: 'Meera waited.' },
    ];
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_id: 's1' }, lines)).toBe('s1');
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_id: 's2' }, lines)).toBe('s2');
    // Correct answers never highlight.
    expect(selectEvidenceLineId({ correct: true, evidence_sentence_id: 's1' }, lines)).toBeNull();
    // Unknown or missing ids are ignored.
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_id: 's99' }, lines)).toBeNull();
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_id: '' }, lines)).toBeNull();
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_id: null }, lines)).toBeNull();
  });

  it('keeps only confirmed story lines for restore history', () => {
    const lines: TranscriptLine[] = [
      { ...LINE, id: 's1', text: 'Ravi walked.', status: 'story' },
      { ...LINE, id: 's2', text: 'What happened?', status: 'pending' },
      { ...LINE, id: 's3', text: 'Tamil mein batao', status: 'fading' },
    ];
    expect(storyLinesFromSaved(lines).map((l) => l.id)).toEqual(['s1']);
  });

  it('restores locked name overrides into reducer state', () => {
    const restored = pannaReducer(INITIAL_STATE, {
      type: 'RESTORE_CHAPTER',
      finalLines: [LINE],
      storyGraph: EMPTY_GRAPH,
      explanationLanguage: 'hi-IN',
      lockedNameOverrides: { ravi: 'Raavi' },
    });
    expect(restored.lockedNameOverrides).toEqual({ ravi: 'Raavi' });
  });

  it('updates locked name overrides via SET_LOCKED_OVERRIDES', () => {
    const updated = pannaReducer(INITIAL_STATE, {
      type: 'SET_LOCKED_OVERRIDES',
      overrides: { meera: 'Meena' },
    });
    expect(updated.lockedNameOverrides).toEqual({ meera: 'Meena' });
  });
});

describe('persistence wiring (source invariants)', () => {
  it('clears saved chapter state inside finishCloseBook', () => {
    const closeBlock = source.slice(source.indexOf('const finishCloseBook'), source.indexOf('const startRecallFlow'));
    expect(closeBlock).toContain('clearChapterState()');
  });

  it('repopulates storyHistoryRef from restored story lines in openCover', () => {
    const openBlock = source.slice(source.indexOf('const openCover'), source.indexOf('const handlePageTap'));
    expect(openBlock).toContain('storyHistoryRef.current = storyLines.map((line) => line.text)');
    expect(openBlock).toContain('storyLinesFromSaved(activePage?.lines ?? [])');
  });

  it('surfaces /api/intent failures via SET_CONNECTION_NOTICE while keeping the line', () => {
    const catchBlock = source.slice(
      source.indexOf('[panna:intent:error]'),
      source.indexOf('if (intentRes.intent', source.indexOf('[panna:intent:error]'))
    );
    expect(catchBlock).toContain('SET_CONNECTION_NOTICE');
    expect(catchBlock).toContain('formatWhisperError');
    expect(catchBlock).toContain('Voice command analysis temporarily unavailable');
    expect(catchBlock).toContain('MARK_LINE_STATUS');
    expect(catchBlock).toContain("status: 'story'");
  });

  it('forwards detected language metadata into /api/intent', () => {
    expect(source).toContain('detected_language: detectedLanguage');
    expect(source).toContain('language_probability: languageProbability');
    expect(source).toContain('event.language_code ?? null');
    expect(source).toContain('event.language_probability ?? null');
  });

  it('re-arms saaras:v4 auto-LID after an explicit language switch', () => {
    const switchBlock = source.slice(
      source.indexOf("case 'change_language'"),
      source.indexOf("case 'explain'")
    );
    expect(switchBlock).toContain("updateSttConfig({ languageCode: 'auto' })");
  });

  it('routes create_page and go_to_index without keyword extraction', () => {
    expect(source).toContain("case 'create_page'");
    expect(source).toContain("case 'go_to_index'");
    expect(source).toContain("dispatch({ type: 'CREATE_PAGE' })");
    expect(source).toContain("dispatch({ type: 'OPEN_INDEX' })");
    expect(source).not.toContain('extractWordToDefine');
    expect(source).toContain('recent_context: recentContext');
    expect(source).toContain('storyHistoryRef.current.slice(-3)');
  });
});

describe('multi-page reducer actions', () => {
  const STORY_LINE: TranscriptLine = { ...LINE, status: 'story' };

  it('CREATE_PAGE appends a blank page and makes it active', () => {
    const withLine = pannaReducer(INITIAL_STATE, { type: 'FINAL_LINE', line: STORY_LINE });
    const created = pannaReducer(withLine, { type: 'CREATE_PAGE' });
    expect(created.pages).toHaveLength(2);
    expect(created.pages[0].lines).toHaveLength(1);
    expect(created.pages[1].pageNumber).toBe(2);
    expect(created.pages[1].lines).toEqual([]);
    expect(created.activePageId).toBe(created.pages[1].id);
    expect(created.finalLines).toEqual([]);
    expect(created.view).toBe('reading');
  });

  it('SELECT_PAGE switches active lines and returns to reading', () => {
    const withLine = pannaReducer(INITIAL_STATE, { type: 'FINAL_LINE', line: STORY_LINE });
    const created = pannaReducer(withLine, { type: 'CREATE_PAGE' });
    const firstPageId = created.pages[0].id;
    const selected = pannaReducer(created, { type: 'SELECT_PAGE', pageId: firstPageId });
    expect(selected.activePageId).toBe(firstPageId);
    expect(selected.finalLines).toHaveLength(1);
    expect(selected.finalLines[0].text).toBe('Ravi walked.');
    expect(selected.view).toBe('reading');
  });

  it('OPEN_INDEX transitions to the index view without losing pages', () => {
    const withLine = pannaReducer(INITIAL_STATE, { type: 'FINAL_LINE', line: STORY_LINE });
    const indexed = pannaReducer(withLine, { type: 'OPEN_INDEX' });
    expect(indexed.view).toBe('index');
    expect(indexed.pages[0].lines).toHaveLength(1);
  });

  it('drops transient pending command lines when creating or opening the index', () => {
    const withPending = pannaReducer(INITIAL_STATE, { type: 'FINAL_LINE', line: LINE });
    const created = pannaReducer(withPending, { type: 'CREATE_PAGE' });
    expect(created.pages[0].lines).toEqual([]);
  });

  it('RESTORE_CHAPTER restores multiple pages and active page lines', () => {
    const page1 = {
      id: 'p1',
      pageNumber: 1,
      title: 'Ravi walked.',
      lines: [LINE],
      createdAt: 't',
      updatedAt: 't',
    };
    const page2 = {
      id: 'p2',
      pageNumber: 2,
      title: '',
      lines: [],
      createdAt: 't',
      updatedAt: 't',
    };
    const restored = pannaReducer(INITIAL_STATE, {
      type: 'RESTORE_CHAPTER',
      finalLines: [LINE],
      pages: [page1, page2],
      activePageId: 'p2',
      storyGraph: EMPTY_GRAPH,
      explanationLanguage: 'hi-IN',
    });
    expect(restored.pages).toHaveLength(2);
    expect(restored.activePageId).toBe('p2');
    expect(restored.finalLines).toEqual([]);
  });
});

describe('formatWhisperError', () => {
  it('distinguishes 401 invalid key, 429 rate limit, 502 upstream, and invalid_llm_json', () => {
    expect(formatWhisperError(new ApiError(401, 'invalid_api_key', 'bad', null), 'fallback')).toContain(
      'API key was rejected'
    );
    expect(formatWhisperError(new ApiError(429, 'rate_limited', 'slow', 3), 'fallback')).toContain(
      'wait 3s'
    );
    expect(formatWhisperError(new ApiError(502, 'prism_http_error', 'down', null), 'fallback')).toContain(
      'temporarily unavailable'
    );
    expect(formatWhisperError(new ApiError(502, 'invalid_llm_json', 'bad json', null), 'fallback')).toContain(
      'came back unclear'
    );
    expect(formatWhisperError(new Error('network'), 'fallback')).toBe('fallback');
  });
});
