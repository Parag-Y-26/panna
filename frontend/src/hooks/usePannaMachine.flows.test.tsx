// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import type { ServerEvent } from '../types/panna';

const audioState: {
  onEvent: ((event: ServerEvent) => void) | null;
  start: ReturnType<typeof vi.fn>;
} = {
  onEvent: null,
  start: vi.fn(),
};

vi.mock('./useAudioStream', () => ({
  useAudioStream: (options: { onEvent: (event: ServerEvent) => void }) => {
    audioState.onEvent = options.onEvent;
    return {
      isStreaming: false,
      isSleeping: false,
      isMuted: false,
      silenceMs: 0,
      lastSpeechAt: null,
      start: audioState.start,
      wake: vi.fn(async () => undefined),
      sleep: vi.fn(),
      stop: vi.fn(),
      setMuted: vi.fn(),
      playWavAudio: vi.fn(async () => true),
      playStreamAudio: vi.fn(async () => true),
      stopPlayback: vi.fn(),
      updateKeyterms: vi.fn(),
      syncLocalKeyterms: vi.fn(),
      updateSttConfig: vi.fn(),
    };
  },
}));

import { usePannaMachine, type UsePannaMachineResult } from './usePannaMachine';

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

function intentResponse(intent: string, confidence: number): Record<string, unknown> {
  return {
    intent,
    raw_intent: intent,
    confidence,
    threshold: 0.7,
    used_fallback: false,
    probabilities: { [intent]: confidence, story: 1 - confidence },
    target_language: null,
    target_language_confidence: null,
    target_character: null,
    target_character_id: null,
    target_character_confidence: null,
    detected_language: null,
    language_probability: null,
  };
}

let container: HTMLDivElement;
let root: Root;
let latest: UsePannaMachineResult | null = null;

function Harness() {
  latest = usePannaMachine();
  return null;
}

async function flush(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function mountMachine(): Promise<void> {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => {
    root.render(<Harness />);
  });
  await flush();
}

async function openBook(): Promise<void> {
  await act(async () => {
    latest?.openCover();
  });
  await flush();
}

function emitFinal(text: string, pauseMs = 0): void {
  act(() => {
    audioState.onEvent?.({
      type: 'final',
      text,
      pause_ms: pauseMs,
      language_code: 'mr-IN',
      language_probability: 0.9,
      timestamp: '2026-12-25T00:00:00Z',
    });
  });
}

function installFetch(
  handler: (url: string, init?: RequestInit) => Promise<Response> | Response
): ReturnType<typeof vi.fn> {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    return handler(url, init);
  });
  vi.stubGlobal('fetch', mock);
  return mock;
}

beforeEach(() => {
  latest = null;
  audioState.onEvent = null;
  audioState.start.mockClear();
  window.localStorage.clear();
});

afterEach(() => {
  act(() => {
    root?.unmount();
  });
  container?.remove();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('usePannaMachine intent flows', () => {
  it.each([
    [401, { detail: { code: 'invalid_api_key', message: 'bad key' } }, 'API key was rejected'],
    [429, { detail: { code: 'rate_limited', message: 'slow down' } }, 'Pausing briefly'],
    [502, { detail: { code: 'prism_http_error', message: 'upstream down' } }, 'temporarily unavailable'],
  ])(
    'surfaces HTTP %i from /api/intent as a visible notice while preserving the spoken line',
    async (status, body, expectedNotice) => {
      installFetch((url) => {
        if (url === '/api/session/status') {
          return jsonResponse({ configured: true, source: 'server_env' });
        }
        if (url === '/api/intent') {
          return jsonResponse(body, status, status === 429 ? { 'Retry-After': '3' } : {});
        }
        if (url === '/api/story/paragraph') {
          return jsonResponse({ ok: true });
        }
        return jsonResponse({});
      });
      await mountMachine();
      await openBook();

      emitFinal('Ravi walked to the river.');
      await flush();

      expect(latest?.connectionNotice).toContain(expectedNotice);
      expect(latest?.finalLines).toHaveLength(1);
      expect(latest?.finalLines[0].text).toBe('Ravi walked to the river.');
      expect(latest?.finalLines[0].status).toBe('story');
    }
  );

  it('create_page discards the command utterance, adds a blank page, and stays in reading', async () => {
    installFetch((url) => {
      if (url === '/api/session/status') {
        return jsonResponse({ configured: true, source: 'server_env' });
      }
      if (url === '/api/intent') {
        return jsonResponse(intentResponse('create_page', 0.92));
      }
      return jsonResponse({});
    });
    await mountMachine();
    await openBook();

    const initialPageId = latest?.activePageId;
    emitFinal('Create a new page.');
    await flush();

    expect(latest?.view).toBe('reading');
    expect(latest?.pages).toHaveLength(2);
    expect(latest?.pages[0].lines).toEqual([]);
    expect(latest?.pages[1].lines).toEqual([]);
    expect(latest?.activePageId).not.toBe(initialPageId);
    expect(latest?.activePageId).toBe(latest?.pages[1].id);
    expect(latest?.finalLines).toEqual([]);
  });

  it('go_to_index discards the command utterance, opens the index, and selecting a page returns to reading', async () => {
    installFetch((url) => {
      if (url === '/api/session/status') {
        return jsonResponse({ configured: true, source: 'server_env' });
      }
      if (url === '/api/intent') {
        return jsonResponse(intentResponse('go_to_index', 0.91));
      }
      return jsonResponse({});
    });
    await mountMachine();
    await openBook();

    const firstPageId = latest?.activePageId ?? '';
    emitFinal('Show me all my pages.');
    await flush();

    expect(latest?.view).toBe('index');
    expect(latest?.finalLines).toEqual([]);
    expect(latest?.pages[0].lines).toEqual([]);

    await act(async () => {
      latest?.selectPage(firstPageId);
    });
    await flush();

    expect(latest?.view).toBe('reading');
    expect(latest?.activePageId).toBe(firstPageId);
  });

  it('define_word highlights the word on the page and shows a sticky note in the requested language', async () => {
    let defineBody: Record<string, unknown> = {};
    let intentCalls = 0;
    installFetch((url, init) => {
      if (url === '/api/session/status') {
        return jsonResponse({ configured: true, source: 'server_env' });
      }
      if (url === '/api/intent') {
        intentCalls += 1;
        if (intentCalls === 1) {
          return jsonResponse(intentResponse('story', 0.96));
        }
        return jsonResponse({
          ...intentResponse('define_word', 0.94),
          target_language: 'hi-IN',
        });
      }
      if (url === '/api/story/define-word') {
        defineBody = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
        return jsonResponse({
          session_id: 'x',
          word: 'lantern',
          meaning: 'लालटेन एक छोटा दीपक है।',
          explanation_language: 'hi-IN',
          sentence_id: 's1',
          recovered_from_error: false,
        });
      }
      return jsonResponse({});
    });
    await mountMachine();
    await openBook();

    emitFinal('Ravi held a small lantern in the fog.');
    await flush();
    expect(latest?.finalLines).toHaveLength(1);

    emitFinal('Lantern ka matlab Hindi mein batao.');
    await flush();

    expect(defineBody.target_language).toBe('hi-IN');
    expect(latest?.wordNote).toEqual({
      word: 'lantern',
      meaning: 'लालटेन एक छोटा दीपक है।',
      language: 'hi-IN',
      sentenceId: 's1',
      lineId: 's1',
    });
    expect(latest?.view).toBe('reading');
    // The command utterance fades out; only the story line remains as story prose.
    expect(
      latest?.finalLines.filter((line) => line.status === 'story').map((line) => line.text)
    ).toEqual(['Ravi held a small lantern in the fog.']);
  });

  it('keeps the spoken line on page when /api/intent is slow and then succeeds as story', async () => {
    const pendingIntent = deferred<Response>();
    installFetch((url) => {
      if (url === '/api/session/status') {
        return jsonResponse({ configured: true, source: 'server_env' });
      }
      if (url === '/api/intent') {
        return pendingIntent.promise;
      }
      return jsonResponse({});
    });
    await mountMachine();
    await openBook();

    emitFinal('Meera waited by the bridge.');
    await flush();
    expect(latest?.finalLines).toHaveLength(1);

    pendingIntent.resolve(jsonResponse(intentResponse('story', 0.95)));
    await flush();

    expect(latest?.finalLines).toHaveLength(1);
    expect(latest?.finalLines[0].status).toBe('story');
    expect(latest?.connectionNotice).toBeNull();
  });
});
