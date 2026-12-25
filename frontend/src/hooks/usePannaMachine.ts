import { useCallback, useEffect, useReducer, useRef } from 'react';
import type {
  AppStateName,
  ConfirmCloseResponse,
  DotState,
  ExplanationLanguage,
  IntentRequest,
  IntentResponse,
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
} from '../types/panna';
import { useAudioStream } from './useAudioStream';

const FADE_REMOVE_DELAY_MS = 460;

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

const EMPTY_STORY_GRAPH: StoryGraph = {
  characters: [],
  relationships: [],
  events: [],
  summary_lines: [],
};

interface PannaState {
  view: PannaView;
  dotState: DotState;
  appState: AppStateName;
  explanationLanguage: ExplanationLanguage;
  finalLines: TranscriptLine[];
  partialText: string;
  storyGraph: StoryGraph;
  focusedCharacterId: string | null;
  focusedExplanation: string | null;
  connectionNotice: string | null;
}

type PannaAction =
  | { type: 'OPEN_COVER' }
  | { type: 'CLOSE_TO_COVER' }
  | { type: 'SET_VIEW'; view: PannaView }
  | { type: 'PARTIAL_TEXT'; text: string }
  | { type: 'FINAL_LINE'; line: TranscriptLine }
  | { type: 'MARK_LINE_STATUS'; id: string; status: TranscriptLine['status'] }
  | { type: 'REMOVE_LINE'; id: string }
  | { type: 'SET_APP_STATE'; appState: AppStateName; dotState?: DotState }
  | { type: 'SET_EXPLANATION_LANGUAGE'; language: ExplanationLanguage }
  | { type: 'SET_STORY_GRAPH'; graph: StoryGraph }
  | { type: 'SET_FOCUS'; characterId: string | null; explanation: string | null }
  | { type: 'SET_DOT'; dotState: DotState }
  | { type: 'SLEEP' }
  | { type: 'WAKE' }
  | { type: 'INTERRUPT_TO_READING' }
  | { type: 'SET_NOTICE'; notice: string | null }
  | { type: 'STATUS_CONNECTED' };

const INITIAL_STATE: PannaState = {
  view: 'cover',
  dotState: 'sleeping',
  appState: 'READING',
  explanationLanguage: 'hi-IN',
  finalLines: [],
  partialText: '',
  storyGraph: EMPTY_STORY_GRAPH,
  focusedCharacterId: null,
  focusedExplanation: null,
  connectionNotice: null,
};

function createSessionId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

function pannaReducer(state: PannaState, action: PannaAction): PannaState {
  switch (action.type) {
    case 'OPEN_COVER':
      return {
        ...state,
        view: 'reading',
        appState: 'READING',
        dotState: 'listening',
        connectionNotice: null,
      };
    case 'CLOSE_TO_COVER':
      return {
        ...INITIAL_STATE,
        explanationLanguage: state.explanationLanguage,
      };
    case 'SET_VIEW':
      return {
        ...state,
        view: action.view,
      };
    case 'PARTIAL_TEXT':
      return {
        ...state,
        dotState:
          state.dotState === 'speaking' || state.dotState === 'reconnecting'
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
        ...state,
        partialText: '',
        finalLines: [...state.finalLines, action.line],
      };
    case 'MARK_LINE_STATUS':
      return {
        ...state,
        finalLines: state.finalLines.map((line) =>
          line.id === action.id ? { ...line, status: action.status } : line
        ),
      };
    case 'REMOVE_LINE':
      return {
        ...state,
        finalLines: state.finalLines.filter((line) => line.id !== action.id),
      };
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
      };
    case 'SET_NOTICE':
      return {
        ...state,
        connectionNotice: action.notice,
      };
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

async function postJson<TResponse>(url: string, body: unknown): Promise<TResponse> {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status} from ${url}`);
  }
  return (await response.json()) as TResponse;
}

export interface UsePannaMachineResult {
  view: PannaView;
  dotState: DotState;
  appState: AppStateName;
  explanationLanguage: ExplanationLanguage;
  finalLines: TranscriptLine[];
  partialText: string;
  storyGraph: StoryGraph;
  focusedCharacterId: string | null;
  focusedExplanation: string | null;
  connectionNotice: string | null;
  silenceMs: number;
  openCover: () => void;
  handlePageTap: () => void;
  triggerExplain: () => Promise<void>;
  updateKeyterms: (terms: string[]) => void;
}

export function usePannaMachine(): UsePannaMachineResult {
  const [state, dispatch] = useReducer(pannaReducer, INITIAL_STATE);
  const sessionIdRef = useRef<string>(createSessionId());
  const lineCounterRef = useRef(0);
  const fadeTimersRef = useRef<Map<string, number>>(new Map());
  const mountedRef = useRef(true);
  const explainingRef = useRef(false);

  // Half-duplex TTS abort & recall session state (kept in refs to avoid stale closures).
  const speechAbortRef = useRef<AbortController | null>(null);
  const speechSeqRef = useRef(0);
  const recallQuestionsRef = useRef<string[]>([]);
  const recallIndexRef = useRef(0);
  const recallClosingRef = useRef('');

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

  useEffect(() => {
    mountedRef.current = true;
    const timers = fadeTimersRef.current;
    return () => {
      mountedRef.current = false;
      speechAbortRef.current?.abort();
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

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
    async (text: string, languageCode: ExplanationLanguage): Promise<boolean> => {
      const cleaned = text.trim();
      if (!cleaned || !mountedRef.current) {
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
          }),
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error(`TTS HTTP ${response.status}`);
        }
        const wavBytes = await response.arrayBuffer();
        if (!mountedRef.current || speechSeqRef.current !== mySeq || controller.signal.aborted) {
          return false;
        }
        completed = (await audioRef.current?.playWavAudio(wavBytes)) ?? false;
      } catch (err) {
        if (controller.signal.aborted || speechSeqRef.current !== mySeq) {
          return false;
        }
        console.debug('[panna:tts:fallback]', err);
        completed = true;
      } finally {
        if (speechSeqRef.current === mySeq) {
          speechAbortRef.current = null;
          audioRef.current?.setMuted(false);
          if (mountedRef.current) {
            dispatch({
              type: 'SET_DOT',
              dotState: stateRef.current.appState === 'PAUSED' ? 'paused' : 'listening',
            });
          }
        }
      }
      return completed;
    },
    [cancelActiveSpeech]
  );

  const finishCloseBook = useCallback(async () => {
    cancelActiveSpeech();
    recallQuestionsRef.current = [];
    recallIndexRef.current = 0;
    recallClosingRef.current = '';
    try {
      await postJson<unknown>('/api/story/reset', {
        session_id: sessionIdRef.current,
        keep_language: true,
      });
    } catch (err) {
      console.debug('[panna:reset:error]', err);
    }
    audioRef.current?.stop();
    if (mountedRef.current) {
      dispatch({ type: 'CLOSE_TO_COVER' });
    }
  }, [cancelActiveSpeech]);

  const startRecallFlow = useCallback(async () => {
    dispatch({ type: 'SET_APP_STATE', appState: 'RECALL', dotState: 'thinking' });
    const lang = stateRef.current.explanationLanguage;
    try {
      const recallRes = await postJson<RecallStartResponse>('/api/story/recall/start', {
        session_id: sessionIdRef.current,
      });
      console.debug('[panna:recall:start]', recallRes);
      if (!mountedRef.current) {
        return;
      }
      recallClosingRef.current = recallRes.closing_message;
      recallQuestionsRef.current = recallRes.questions;
      recallIndexRef.current = 0;

      if (recallRes.questions.length === 0) {
        const done = await speakText(recallRes.closing_message, recallRes.explanation_language);
        if (done) {
          await finishCloseBook();
        }
        return;
      }
      await speakText(recallRes.questions[0], recallRes.explanation_language);
    } catch (err) {
      console.debug('[panna:recall:error]', err);
      await speakText(CLOSE_CONFIRM_PROMPTS[lang], lang);
      if (mountedRef.current) {
        dispatch({ type: 'SET_APP_STATE', appState: 'READING', dotState: 'listening' });
      }
    }
  }, [finishCloseBook, speakText]);

  const handleRecallAnswer = useCallback(
    async (answerText: string) => {
      const idx = recallIndexRef.current;
      const questions = recallQuestionsRef.current;
      const question = questions[idx];
      const lang = stateRef.current.explanationLanguage;

      if (!question) {
        await finishCloseBook();
        return;
      }

      dispatch({ type: 'SET_DOT', dotState: 'thinking' });
      let feedbackText = '';
      try {
        const fbRes = await postJson<RecallFeedbackResponse>('/api/story/recall/feedback', {
          session_id: sessionIdRef.current,
          question,
          answer: answerText,
          question_index: idx,
        });
        console.debug('[panna:recall:feedback]', fbRes);
        feedbackText = fbRes.feedback;
      } catch (err) {
        console.debug('[panna:recall:feedback:error]', err);
        feedbackText =
          lang === 'en-IN' ? 'Good try — thank you.' : 'बढ़िया कोशिश, धन्यवाद।';
      }

      if (!mountedRef.current || stateRef.current.appState !== 'RECALL') {
        return;
      }

      const nextIdx = idx + 1;
      if (nextIdx < questions.length) {
        recallIndexRef.current = nextIdx;
        await speakText(`${feedbackText} ${questions[nextIdx]}`, lang);
        return;
      }

      const closing = recallClosingRef.current;
      const finished = await speakText(closing ? `${feedbackText} ${closing}` : feedbackText, lang);
      if (finished && stateRef.current.appState === 'RECALL') {
        await finishCloseBook();
      }
    },
    [finishCloseBook, speakText]
  );

  const handleCloseConfirmationAnswer = useCallback(
    async (utterance: string) => {
      dispatch({ type: 'SET_DOT', dotState: 'thinking' });
      try {
        const confirmRes = await postJson<ConfirmCloseResponse>('/api/intent/confirm-close', {
          session_id: sessionIdRef.current,
          utterance,
        });
        console.debug('[panna:confirm-close]', confirmRes);
        if (!mountedRef.current) {
          return;
        }
        if (confirmRes.decision === 'yes') {
          await startRecallFlow();
          return;
        }
      } catch (err) {
        console.debug('[panna:confirm-close:error]', err);
      }
      if (mountedRef.current) {
        dispatch({ type: 'SET_APP_STATE', appState: 'READING', dotState: 'listening' });
        dispatch({ type: 'SET_NOTICE', notice: null });
      }
    },
    [startRecallFlow]
  );

  const triggerExplain = useCallback(async () => {
    if (explainingRef.current) {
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
        app_state: stateRef.current.appState,
      });
      console.debug('[panna:story]', explainRes);
      if (!mountedRef.current) {
        return;
      }
      dispatch({ type: 'SET_STORY_GRAPH', graph: explainRes.story_graph });
      dispatch({ type: 'SET_VIEW', view: 'map' });
      if (explainRes.keyterms.length > 0) {
        audioRef.current?.updateKeyterms(explainRes.keyterms);
      }
      if (explainRes.recovered_from_error && explainRes.warning) {
        dispatch({ type: 'SET_NOTICE', notice: explainRes.warning });
        return;
      }
      const summaryText = explainRes.story_graph.summary_lines.join(' ').trim();
      if (summaryText) {
        await speakText(summaryText, explainRes.explanation_language);
      }
    } catch (err) {
      console.debug('[panna:story:error]', err);
      if (mountedRef.current) {
        dispatch({
          type: 'SET_NOTICE',
          notice: 'Could not update the story map just now — keeping the previous view.',
        });
        if (stateRef.current.storyGraph.characters.length > 0) {
          dispatch({ type: 'SET_VIEW', view: 'map' });
        }
      }
    } finally {
      explainingRef.current = false;
      if (mountedRef.current && stateRef.current.dotState === 'thinking') {
        dispatch({
          type: 'SET_DOT',
          dotState: stateRef.current.appState === 'PAUSED' ? 'paused' : 'listening',
        });
      }
    }
  }, [speakText]);

  const handleNonStoryAction = useCallback(
    async (line: TranscriptLine, intentRes: IntentResponse) => {
      const sessionId = sessionIdRef.current;

      switch (intentRes.intent) {
        case 'pause':
          cancelActiveSpeech();
          dispatch({ type: 'SET_APP_STATE', appState: 'PAUSED', dotState: 'paused' });
          dispatch({ type: 'SET_NOTICE', notice: null });
          return;

        case 'resume':
          cancelActiveSpeech();
          dispatch({ type: 'SET_APP_STATE', appState: 'READING', dotState: 'listening' });
          dispatch({ type: 'SET_FOCUS', characterId: null, explanation: null });
          dispatch({ type: 'SET_VIEW', view: 'reading' });
          dispatch({ type: 'SET_NOTICE', notice: null });
          return;

        case 'close': {
          const lang = stateRef.current.explanationLanguage;
          dispatch({ type: 'SET_APP_STATE', appState: 'CONFIRM_CLOSE', dotState: 'thinking' });
          await speakText(CLOSE_CONFIRM_PROMPTS[lang], lang);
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
            console.debug('[panna:language]', langRes);
            if (!mountedRef.current) {
              return;
            }
            if (!langRes.supported) {
              const polite =
                langRes.polite_message ??
                'That language is not available yet — keeping the current language.';
              await speakText(polite, langRes.explanation_language);
              return;
            }
            dispatch({ type: 'SET_EXPLANATION_LANGUAGE', language: langRes.explanation_language });
            dispatch({ type: 'SET_STORY_GRAPH', graph: langRes.story_graph });
            dispatch({ type: 'SET_NOTICE', notice: langRes.warning ?? null });
            if (langRes.story_graph.characters.length > 0 && stateRef.current.view === 'map') {
              dispatch({ type: 'SET_VIEW', view: 'map' });
            }
            if (langRes.story_graph.summary_lines.length > 0 && !langRes.recovered_from_error) {
              await speakText(
                langRes.story_graph.summary_lines.join(' '),
                langRes.explanation_language
              );
            }
          } catch (err) {
            console.debug('[panna:language:error]', err);
            if (mountedRef.current) {
              dispatch({
                type: 'SET_NOTICE',
                notice: 'Could not switch language just now — keeping the current language.',
              });
            }
          } finally {
            if (mountedRef.current && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: stateRef.current.appState === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'explain':
          await triggerExplain();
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
            console.debug('[panna:who-is]', whoRes);
            if (!mountedRef.current) {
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
              await speakText(whoRes.explanation, whoRes.explanation_language);
            }
          } catch (err) {
            console.debug('[panna:who-is:error]', err);
          } finally {
            if (mountedRef.current && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: stateRef.current.appState === 'PAUSED' ? 'paused' : 'listening',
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
            console.debug('[panna:fix-name]', fixRes);
            if (!mountedRef.current) {
              return;
            }
            dispatch({ type: 'SET_STORY_GRAPH', graph: fixRes.story_graph });
            if (fixRes.keyterms.length > 0) {
              audioRef.current?.updateKeyterms(fixRes.keyterms);
            }
          } catch (err) {
            console.debug('[panna:fix-name:error]', err);
          } finally {
            if (mountedRef.current && stateRef.current.dotState === 'thinking') {
              dispatch({
                type: 'SET_DOT',
                dotState: stateRef.current.appState === 'PAUSED' ? 'paused' : 'listening',
              });
            }
          }
          return;
        }

        case 'story':
          return;
      }
    },
    [cancelActiveSpeech, speakText, triggerExplain]
  );

  const classifyAndRoute = useCallback(
    async (line: TranscriptLine, previousTwo: string[], activeAppState: AppStateName) => {
      if (activeAppState === 'CONFIRM_CLOSE') {
        scheduleFadeRemoval(line.id);
        await handleCloseConfirmationAnswer(line.text);
        return;
      }

      if (activeAppState === 'RECALL') {
        scheduleFadeRemoval(line.id);
        await handleRecallAnswer(line.text);
        return;
      }

      const payload: IntentRequest = {
        session_id: sessionIdRef.current,
        current_sentence: line.text,
        previous_two_sentences: previousTwo,
        pause_ms: line.pauseMs,
        app_state: activeAppState,
      };

      let intentRes: IntentResponse;
      try {
        intentRes = await postJson<IntentResponse>('/api/intent', payload);
        console.debug('[panna:intent]', {
          sentence: line.text,
          appState: activeAppState,
          response: intentRes,
        });
      } catch (err) {
        console.debug('[panna:intent:error]', err);
        if (!mountedRef.current) {
          return;
        }
        if (activeAppState === 'PAUSED') {
          scheduleFadeRemoval(line.id);
        } else {
          dispatch({ type: 'MARK_LINE_STATUS', id: line.id, status: 'story' });
        }
        return;
      }

      if (!mountedRef.current) {
        return;
      }

      if (intentRes.intent === 'story') {
        if (activeAppState === 'PAUSED') {
          scheduleFadeRemoval(line.id);
          return;
        }
        dispatch({ type: 'MARK_LINE_STATUS', id: line.id, status: 'story' });
        try {
          await postJson<unknown>('/api/story/paragraph', {
            session_id: sessionIdRef.current,
            text: line.text,
            pause_ms: line.pauseMs,
          });
        } catch (err) {
          console.debug('[panna:paragraph:error]', err);
        }
        return;
      }

      scheduleFadeRemoval(line.id);
      await handleNonStoryAction(line, intentRes);
    },
    [
      handleCloseConfirmationAnswer,
      handleNonStoryAction,
      handleRecallAnswer,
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
        const current = stateRef.current;
        const previousTwo = current.finalLines
          .filter((item) => item.status === 'story')
          .slice(-2)
          .map((item) => item.text);

        lineCounterRef.current += 1;
        const line: TranscriptLine = {
          id: `s${lineCounterRef.current}`,
          text,
          pauseMs: event.pause_ms,
          timestamp: event.timestamp,
          status: 'pending',
        };
        dispatch({ type: 'FINAL_LINE', line });
        void classifyAndRoute(line, previousTwo, current.appState);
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
    [classifyAndRoute]
  );

  const handleSleep = useCallback(() => {
    cancelActiveSpeech();
    dispatch({ type: 'SLEEP' });
  }, [cancelActiveSpeech]);

  const handleMicError = useCallback(
    (reason: 'denied' | 'missing' | 'unsupported' | 'unknown') => {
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
  });
  audioRef.current = audio;

  const openCover = useCallback(() => {
    dispatch({ type: 'OPEN_COVER' });
    void audio.start();
  }, [audio]);

  const handlePageTap = useCallback(() => {
    const current = stateRef.current;
    // Tap during SPEAKING: stop audio, drop buffer, unmute mic, return seamlessly to READING.
    if (current.dotState === 'speaking') {
      cancelActiveSpeech();
      recallQuestionsRef.current = [];
      recallIndexRef.current = 0;
      dispatch({ type: 'INTERRUPT_TO_READING' });
      return;
    }
    if (current.dotState === 'sleeping') {
      dispatch({ type: 'WAKE' });
      void audio.wake();
    }
  }, [audio, cancelActiveSpeech]);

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
    partialText: state.partialText,
    storyGraph: state.storyGraph,
    focusedCharacterId: state.focusedCharacterId,
    focusedExplanation: state.focusedExplanation,
    connectionNotice: state.connectionNotice,
    silenceMs: audio.silenceMs,
    openCover,
    handlePageTap,
    triggerExplain,
    updateKeyterms: audio.updateKeyterms,
  };
}
