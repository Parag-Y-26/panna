import { describe, expect, it } from 'vitest';
import {
  INITIAL_STATE,
  buildPreviouslyRecap,
  extractWordToDefine,
  pannaReducer,
  selectEvidenceLineId,
  shouldAutoReturnToReading,
  shouldFoldMapOnTap,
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

  it('selects the evidence line only for a missed answer with a valid index', () => {
    const lines: TranscriptLine[] = [
      { ...LINE, id: 'l1', text: 'Ravi found a key.' },
      { ...LINE, id: 'l2', text: 'Meera waited.' },
    ];
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_index: 0 }, lines)).toBe('l1');
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_index: 1 }, lines)).toBe('l2');
    // Correct answers never highlight.
    expect(selectEvidenceLineId({ correct: true, evidence_sentence_index: 0 }, lines)).toBeNull();
    // Out-of-range or missing indices are ignored.
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_index: 9 }, lines)).toBeNull();
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_index: -1 }, lines)).toBeNull();
    expect(selectEvidenceLineId({ correct: false, evidence_sentence_index: null }, lines)).toBeNull();
  });

  it('extracts the target word from define-word utterances', () => {
    expect(extractWordToDefine('What does lantern mean?')).toBe('lantern');
    expect(extractWordToDefine('Lantern ka matlab kya hai?')).toBe('Lantern');
    expect(extractWordToDefine('What is the meaning of dhundh?')).toBe('dhundh');
    expect(extractWordToDefine('Ya shabdacha arth kay?')).toBe('shabdacha');
  });
});
