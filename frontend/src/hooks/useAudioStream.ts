import { useCallback, useEffect, useRef, useState } from 'react';
import type { ClientControlMessage, ServerEvent, SttMode } from '../types/panna';
import { SpeechGate } from '../lib/speechGate';

const TARGET_SAMPLE_RATE = 16000;
const CHUNK_SAMPLE_COUNT = 1024;
const DEFAULT_SLEEP_TIMEOUT_MS = 120_000;
const BACKOFF_SCHEDULE_MS = [1000, 2000, 4000, 8000, 10000] as const;
const MAX_KEYTERMS = 50;
const MAX_KEYTERM_LENGTH = 64;
const LOCAL_SPEECH_RMS_THRESHOLD = 0.025;
const PING_INTERVAL_MS = 25_000;
const MAX_WS_BUFFERED_BYTES = 65_536;

// Track AudioContexts that already registered /pcm-processor.js so waking never re-registers it.
const loadedWorkletContexts = new WeakSet<AudioContext>();

interface WorkletPcmMessage {
  pcm: ArrayBuffer;
  rms: number;
}

interface LegacyWindow extends Window {
  webkitAudioContext?: typeof AudioContext;
}

export interface UseAudioStreamOptions {
  sessionId: string;
  sleepTimeoutMs?: number;
  onEvent: (event: ServerEvent) => void;
  onSleep: () => void;
  onMicError: (reason: 'denied' | 'missing' | 'unsupported' | 'unknown') => void;
  onSocketDrop: (attempt: number, delayMs: number) => void;
  onSocketTerminalClose?: (code: number, reason: string) => void;
}

export interface UseAudioStreamResult {
  isStreaming: boolean;
  isSleeping: boolean;
  isMuted: boolean;
  silenceMs: number;
  lastSpeechAt: number | null;
  start: (initialKeyterms?: string[]) => Promise<void>;
  wake: () => Promise<void>;
  sleep: () => void;
  stop: () => void;
  setMuted: (muted: boolean) => void;
  playWavAudio: (wavBytes: ArrayBuffer) => Promise<boolean>;
  playStreamAudio: (stream: ReadableStream<Uint8Array>) => Promise<boolean>;
  stopPlayback: () => void;
  updateKeyterms: (terms: string[]) => void;
  syncLocalKeyterms: (terms: string[]) => void;
  updateSttConfig: (config: { languageCode?: string; mode?: SttMode }) => void;
}

/**
 * Immediately silence a streaming <audio> element so barge-in never leaks echo.
 * Detaches handlers, pauses, resets src, and reloads to release buffered audio.
 */
export function silenceAudioElement(audioEl: HTMLAudioElement | null): void {
  if (!audioEl) {
    return;
  }
  audioEl.onended = null;
  audioEl.onerror = null;
  try {
    audioEl.pause();
  } catch {
    // Ignore pause errors.
  }
  try {
    audioEl.removeAttribute('src');
    audioEl.load();
  } catch {
    // Ignore reset errors.
  }
}

export function sanitizeKeyterms(rawTerms: string[]): string[] {
  const seen = new Set<string>();
  const cleaned: string[] = [];

  for (const term of rawTerms) {
    const trimmed = term.trim().slice(0, MAX_KEYTERM_LENGTH);
    const dedupeKey = trimmed.toLowerCase();
    if (!trimmed || seen.has(dedupeKey)) {
      continue;
    }
    seen.add(dedupeKey);
    cleaned.push(trimmed);
    if (cleaned.length >= MAX_KEYTERMS) {
      break;
    }
  }

  return cleaned;
}

function buildSttWebSocketUrl(): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws/stt`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

export function parseServerEvent(raw: string): ServerEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }

  if (!isRecord(parsed) || typeof parsed.type !== 'string') {
    return null;
  }

  const timestamp = typeof parsed.timestamp === 'string' ? parsed.timestamp : new Date().toISOString();

  if (parsed.type === 'partial' || parsed.type === 'final') {
    if (typeof parsed.text !== 'string') {
      return null;
    }
    const pauseMs = typeof parsed.pause_ms === 'number' && Number.isFinite(parsed.pause_ms)
      ? Math.max(0, Math.round(parsed.pause_ms))
      : 0;
    const languageCode =
      typeof parsed.language_code === 'string'
        ? parsed.language_code
        : typeof parsed.language === 'string'
          ? parsed.language
          : null;
    const rawProbability =
      typeof parsed.language_probability === 'number'
        ? parsed.language_probability
        : typeof parsed.language_confidence === 'number'
          ? parsed.language_confidence
          : null;
    const languageProbability =
      rawProbability !== null && Number.isFinite(rawProbability)
        ? Math.max(0, Math.min(1, rawProbability))
        : null;
    return {
      type: parsed.type,
      text: parsed.text,
      pause_ms: pauseMs,
      language_code: languageCode,
      language_probability: languageProbability,
      timestamp,
    };
  }

  if (parsed.type === 'status') {
    if (
      parsed.status !== 'connected' &&
      parsed.status !== 'reconnecting' &&
      parsed.status !== 'error'
    ) {
      return null;
    }
    const message = typeof parsed.message === 'string' ? parsed.message : undefined;
    return message !== undefined
      ? { type: 'status', status: parsed.status, message, timestamp }
      : { type: 'status', status: parsed.status, timestamp };
  }

  if (parsed.type === 'error') {
    if (typeof parsed.code !== 'string' || typeof parsed.message !== 'string') {
      return null;
    }
    return { type: 'error', code: parsed.code, message: parsed.message, timestamp };
  }

  return null;
}

function isWorkletPcmMessage(data: unknown): data is WorkletPcmMessage {
  return (
    isRecord(data) &&
    data.pcm instanceof ArrayBuffer &&
    typeof data.rms === 'number' &&
    Number.isFinite(data.rms)
  );
}

export class PcmDownsampler {
  private readonly ratio: number;
  private readonly chunk = new Int16Array(CHUNK_SAMPLE_COUNT);
  private chunkIndex = 0;
  private energySum = 0;
  private accumSum = 0;
  private accumCount = 0;
  private nextStep: number;
  private inputSeen = 0;

  constructor(inputSampleRate: number) {
    this.ratio = Math.max(1, inputSampleRate / TARGET_SAMPLE_RATE);
    this.nextStep = this.ratio;
  }

  push(input: Float32Array, onChunk: (pcm: ArrayBuffer, rms: number) => void): void {
    for (let i = 0; i < input.length; i += 1) {
      this.accumSum += input[i];
      this.accumCount += 1;
      this.inputSeen += 1;

      if (this.inputSeen >= this.nextStep) {
        const averaged = this.accumCount > 0 ? this.accumSum / this.accumCount : 0;
        const clamped = averaged > 1 ? 1 : averaged < -1 ? -1 : averaged;
        this.energySum += clamped * clamped;
        this.chunk[this.chunkIndex] =
          clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
        this.chunkIndex += 1;

        if (this.chunkIndex >= CHUNK_SAMPLE_COUNT) {
          const buffer = new ArrayBuffer(CHUNK_SAMPLE_COUNT * 2);
          const view = new DataView(buffer);
          for (let j = 0; j < CHUNK_SAMPLE_COUNT; j += 1) {
            view.setInt16(j * 2, this.chunk[j], true);
          }
          const rms = Math.sqrt(this.energySum / CHUNK_SAMPLE_COUNT);
          onChunk(buffer, rms);
          this.chunkIndex = 0;
          this.energySum = 0;
        }

        this.accumSum = 0;
        this.accumCount = 0;
        this.nextStep += this.ratio;
      }
    }

    if (this.inputSeen > 10_000_000) {
      this.nextStep -= this.inputSeen;
      this.inputSeen = 0;
    }
  }
}

function getAudioContextConstructor(): typeof AudioContext | null {
  const win = window as LegacyWindow;
  return window.AudioContext ?? win.webkitAudioContext ?? null;
}

function classifyMicError(err: unknown): 'denied' | 'missing' | 'unsupported' | 'unknown' {
  if (err instanceof DOMException) {
    if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
      return 'denied';
    }
    if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
      return 'missing';
    }
    if (err.name === 'NotSupportedError') {
      return 'unsupported';
    }
  }
  return 'unknown';
}

/**
 * Streams 16 kHz mono signed 16-bit little-endian PCM directly from the mic
 * to `/ws/stt` purely in RAM. Never persists audio bytes anywhere.
 */
export function useAudioStream(options: UseAudioStreamOptions): UseAudioStreamResult {
  const { sessionId, sleepTimeoutMs = DEFAULT_SLEEP_TIMEOUT_MS } = options;

  const [isStreaming, setIsStreaming] = useState(false);
  const [isSleeping, setIsSleeping] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [silenceMs, setSilenceMs] = useState(0);
  const [lastSpeechAt, setLastSpeechAt] = useState<number | null>(null);

  const callbacksRef = useRef(options);
  callbacksRef.current = options;

  const mountedRef = useRef(true);
  const activeRef = useRef(false);
  const sleepingRef = useRef(false);
  const mutedRef = useRef(false);
  const fatalErrorRef = useRef(false);
  const reconnectAttemptRef = useRef(0);
  const lastSpeechAtRef = useRef<number | null>(null);
  const keytermsRef = useRef<string[]>([]);
  const sttConfigRef = useRef<{ languageCode?: string; mode?: SttMode }>({});

  const wsRef = useRef<WebSocket | null>(null);
  const wsInitSentRef = useRef(false);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const playbackTokenRef = useRef(0);
  const playbackSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const playbackResolveRef = useRef<((completed: boolean) => void) | null>(null);
  const activeAudioElRef = useRef<HTMLAudioElement | null>(null);
  const activeObjectUrlRef = useRef<string | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const sourceNodeRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | null>(null);
  const scriptNodeRef = useRef<ScriptProcessorNode | null>(null);
  const speechGateRef = useRef<SpeechGate>(new SpeechGate());
  const muteGainRef = useRef<GainNode | null>(null);

  const reconnectTimerRef = useRef<number | null>(null);
  const silenceTimerRef = useRef<number | null>(null);
  const pingTimerRef = useRef<number | null>(null);

  const clearTimers = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (silenceTimerRef.current !== null) {
      window.clearInterval(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
    if (pingTimerRef.current !== null) {
      window.clearInterval(pingTimerRef.current);
      pingTimerRef.current = null;
    }
  }, []);

  const teardownAudioNodes = useCallback(() => {
    if (workletNodeRef.current) {
      workletNodeRef.current.port.onmessage = null;
      workletNodeRef.current.disconnect();
      workletNodeRef.current = null;
    }
    if (scriptNodeRef.current) {
      scriptNodeRef.current.onaudioprocess = null;
      scriptNodeRef.current.disconnect();
      scriptNodeRef.current = null;
    }
    if (muteGainRef.current) {
      muteGainRef.current.disconnect();
      muteGainRef.current = null;
    }
    if (sourceNodeRef.current) {
      sourceNodeRef.current.disconnect();
      sourceNodeRef.current = null;
    }
    if (mediaStreamRef.current) {
      for (const track of mediaStreamRef.current.getTracks()) {
        track.stop();
      }
      mediaStreamRef.current = null;
    }
  }, []);

  const closeSocket = useCallback(() => {
    wsInitSentRef.current = false;
    const socket = wsRef.current;
    wsRef.current = null;
    if (!socket) {
      return;
    }
    socket.onopen = null;
    socket.onmessage = null;
    socket.onerror = null;
    socket.onclose = null;
    if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
      socket.close(1000, 'client_closed');
    }
  }, []);

  const recordSpeechActivity = useCallback(() => {
    const now = Date.now();
    lastSpeechAtRef.current = now;
    if (mountedRef.current) {
      setLastSpeechAt(now);
      setSilenceMs(0);
    }
  }, []);

  const sendControlMessage = useCallback((message: ClientControlMessage) => {
    const socket = wsRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return;
    }
    if (message.type !== 'init' && !wsInitSentRef.current) {
      return;
    }
    socket.send(JSON.stringify(message));
  }, []);

  const stopPlayback = useCallback(() => {
    playbackTokenRef.current += 1;
    const source = playbackSourceRef.current;
    playbackSourceRef.current = null;
    if (source) {
      source.onended = null;
      try {
        source.stop();
      } catch {
        // Ignore if already ended.
      }
      try {
        source.disconnect();
      } catch {
        // Ignore disconnect errors.
      }
      // Drop reference immediately so decoded audio buffer is garbage-collected.
      source.buffer = null;
    }
    // Immediately silence any streaming <audio> element (barge-in must not leak echo).
    const audioEl = activeAudioElRef.current;
    activeAudioElRef.current = null;
    silenceAudioElement(audioEl);
    const objectUrl = activeObjectUrlRef.current;
    activeObjectUrlRef.current = null;
    if (objectUrl) {
      try {
        URL.revokeObjectURL(objectUrl);
      } catch {
        // Ignore revoke errors.
      }
    }
    const resolver = playbackResolveRef.current;
    playbackResolveRef.current = null;
    if (resolver) {
      resolver(false);
    }
  }, []);

  const setMuted = useCallback((muted: boolean) => {
    mutedRef.current = muted;
    if (mountedRef.current) {
      setIsMuted(muted);
    }
    if (!muted) {
      recordSpeechActivity();
    }
  }, [recordSpeechActivity]);

  const playWavAudio = useCallback(
    async (wavBytes: ArrayBuffer): Promise<boolean> => {
      stopPlayback();
      const token = ++playbackTokenRef.current;
      const AudioCtxCtor = getAudioContextConstructor();
      if (!AudioCtxCtor) {
        return false;
      }
      let ctx = audioCtxRef.current;
      if (!ctx || ctx.state === 'closed') {
        ctx = new AudioCtxCtor();
        audioCtxRef.current = ctx;
      }
      if (ctx.state === 'suspended') {
        await ctx.resume().catch(() => undefined);
      }
      if (!mountedRef.current || playbackTokenRef.current !== token) {
        return false;
      }

      // Copy into a fresh buffer so callers never share detached ArrayBuffers.
      const copy = wavBytes.slice(0);
      let decoded: AudioBuffer;
      try {
        decoded = await ctx.decodeAudioData(copy);
      } catch {
        return false;
      }

      if (!mountedRef.current || playbackTokenRef.current !== token) {
        return false;
      }

      return new Promise<boolean>((resolve) => {
        const source = ctx.createBufferSource();
        source.buffer = decoded;
        source.connect(ctx.destination);
        playbackSourceRef.current = source;
        playbackResolveRef.current = resolve;

        source.onended = () => {
          if (playbackSourceRef.current === source) {
            playbackSourceRef.current = null;
          }
          try {
            source.disconnect();
          } catch {
            // Ignore.
          }
          source.buffer = null;
          const activeResolver = playbackResolveRef.current;
          playbackResolveRef.current = null;
          if (activeResolver) {
            activeResolver(true);
          }
        };

        try {
          source.start(0);
        } catch {
          playbackSourceRef.current = null;
          playbackResolveRef.current = null;
          source.buffer = null;
          resolve(false);
        }
      });
    },
    [stopPlayback]
  );

  /**
   * Play a streaming MP3 response so audio starts on the first chunk.
   * Uses MediaSource + <audio> when available; otherwise buffers and decodes.
   */
  const playStreamAudio = useCallback(
    async (stream: ReadableStream<Uint8Array>): Promise<boolean> => {
      stopPlayback();
      const token = ++playbackTokenRef.current;

      const canStream =
        typeof window !== 'undefined' &&
        typeof window.MediaSource !== 'undefined' &&
        typeof window.Audio !== 'undefined' &&
        typeof window.MediaSource.isTypeSupported === 'function' &&
        window.MediaSource.isTypeSupported('audio/mpeg');

      if (canStream) {
        const mediaSource = new window.MediaSource();
        const objectUrl = URL.createObjectURL(mediaSource);
        const audioEl = new window.Audio();
        audioEl.src = objectUrl;
        audioEl.preload = 'auto';
        activeAudioElRef.current = audioEl;
        activeObjectUrlRef.current = objectUrl;

        return new Promise<boolean>((resolve) => {
          let settled = false;
          const finish = (completed: boolean) => {
            if (settled) {
              return;
            }
            settled = true;
            silenceAudioElement(audioEl);
            if (activeAudioElRef.current === audioEl) {
              activeAudioElRef.current = null;
            }
            if (activeObjectUrlRef.current === objectUrl) {
              activeObjectUrlRef.current = null;
            }
            URL.revokeObjectURL(objectUrl);
            const resolver = playbackResolveRef.current;
            playbackResolveRef.current = null;
            if (resolver) {
              resolver(completed);
            }
            resolve(completed);
          };

          playbackResolveRef.current = finish;
          playbackSourceRef.current = null;

          audioEl.onended = () => finish(true);
          audioEl.onerror = () => finish(false);

          mediaSource.addEventListener('sourceopen', () => {
            const sourceBuffer = mediaSource.addSourceBuffer('audio/mpeg');
            const reader = stream.getReader();
            let started = false;

            const pump = async () => {
              try {
                while (true) {
                  if (playbackTokenRef.current !== token) {
                    await reader.cancel().catch(() => undefined);
                    finish(false);
                    return;
                  }
                  const { done, value } = await reader.read();
                  if (done) {
                    if (mediaSource.readyState === 'open') {
                      try {
                        mediaSource.endOfStream();
                      } catch {
                        // Ignore.
                      }
                    }
                    return;
                  }
                  if (!value || value.byteLength === 0) {
                    continue;
                  }
                  await new Promise<void>((res) => {
                    const onUpdate = () => {
                      sourceBuffer.removeEventListener('updateend', onUpdate);
                      res();
                    };
                    sourceBuffer.addEventListener('updateend', onUpdate);
                    try {
                      sourceBuffer.appendBuffer(value as BufferSource);
                    } catch {
                      sourceBuffer.removeEventListener('updateend', onUpdate);
                      res();
                    }
                  });
                  if (!started) {
                    started = true;
                    void audioEl.play().catch(() => undefined);
                  }
                }
              } catch {
                finish(false);
              }
            };
            void pump();
          });

          // If the stream never opens, fail gracefully.
          window.setTimeout(() => {
            if (!settled && playbackTokenRef.current !== token) {
              finish(false);
            }
          }, 0);
        });
      }

      // Fallback: buffer the whole stream and decode as one clip.
      const chunks: Uint8Array[] = [];
      const reader = stream.getReader();
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            break;
          }
          if (value && value.byteLength > 0) {
            chunks.push(value);
          }
        }
      } catch {
        return false;
      }
      if (playbackTokenRef.current !== token) {
        return false;
      }
      const total = chunks.reduce((sum, c) => sum + c.byteLength, 0);
      const merged = new Uint8Array(total);
      let offset = 0;
      for (const c of chunks) {
        merged.set(c, offset);
        offset += c.byteLength;
      }
      return playWavAudio(merged.buffer);
    },
    [playWavAudio, stopPlayback]
  );

  const sendPcmChunk = useCallback(
    (buffer: ArrayBuffer, rms: number) => {
      // Half-duplex gate: strictly drop outgoing mic PCM while Panna is speaking or before init.
      if (!activeRef.current || sleepingRef.current || mutedRef.current || !wsInitSentRef.current) {
        speechGateRef.current.reset();
        return;
      }
      if (rms >= LOCAL_SPEECH_RMS_THRESHOLD) {
        recordSpeechActivity();
      }
      // Client-side RMS speech gate: only send during speech + 1.8s hangover, flushing
      // the pre-roll buffer on speech onset so the first syllable is never clipped.
      const chunksToSend = speechGateRef.current.push(buffer, rms);
      if (chunksToSend.length === 0) {
        return;
      }
      const socket = wsRef.current;
      if (socket && socket.readyState === WebSocket.OPEN) {
        if (socket.bufferedAmount > MAX_WS_BUFFERED_BYTES) {
          return;
        }
        for (const chunk of chunksToSend) {
          socket.send(chunk);
        }
      }
    },
    [recordSpeechActivity]
  );

  const sleep = useCallback(() => {
    if (sleepingRef.current) {
      return;
    }
    sleepingRef.current = true;
    activeRef.current = false;
    stopPlayback();
    clearTimers();
    closeSocket();
    teardownAudioNodes();
    if (audioCtxRef.current && audioCtxRef.current.state === 'running') {
      void audioCtxRef.current.suspend().catch(() => undefined);
    }
    if (mountedRef.current) {
      setIsStreaming(false);
      setIsSleeping(true);
    }
    callbacksRef.current.onSleep();
  }, [clearTimers, closeSocket, stopPlayback, teardownAudioNodes]);

  const stop = useCallback(() => {
    activeRef.current = false;
    sleepingRef.current = false;
    mutedRef.current = false;
    fatalErrorRef.current = false;
    stopPlayback();
    clearTimers();
    closeSocket();
    teardownAudioNodes();
    if (audioCtxRef.current) {
      const ctx = audioCtxRef.current;
      audioCtxRef.current = null;
      void ctx.close().catch(() => undefined);
    }
    if (mountedRef.current) {
      setIsStreaming(false);
      setIsSleeping(false);
      setIsMuted(false);
      setSilenceMs(0);
    }
  }, [clearTimers, closeSocket, stopPlayback, teardownAudioNodes]);

  const connectSocket = useCallback(() => {
    if (!activeRef.current || sleepingRef.current || fatalErrorRef.current) {
      return;
    }

    closeSocket();

    const socket = new WebSocket(buildSttWebSocketUrl());
    socket.binaryType = 'arraybuffer';
    wsInitSentRef.current = false;
    wsRef.current = socket;

    socket.onopen = () => {
      if (wsRef.current !== socket) {
        return;
      }
      // Send session_id + initial keyterms in the first control frame (never in the URL).
      socket.send(
        JSON.stringify({
          type: 'init',
          session_id: sessionId,
          keyterms: keytermsRef.current,
          ...(sttConfigRef.current.languageCode
            ? { language_code: sttConfigRef.current.languageCode }
            : {}),
          ...(sttConfigRef.current.mode ? { mode: sttConfigRef.current.mode } : {}),
        })
      );
      wsInitSentRef.current = true;
      if (pingTimerRef.current !== null) {
        window.clearInterval(pingTimerRef.current);
      }
      pingTimerRef.current = window.setInterval(() => {
        sendControlMessage({ type: 'ping' });
      }, PING_INTERVAL_MS);
    };

    socket.onmessage = (messageEvent: MessageEvent<unknown>) => {
      if (wsRef.current !== socket || typeof messageEvent.data !== 'string') {
        return;
      }
      const event = parseServerEvent(messageEvent.data);
      if (!event) {
        return;
      }

      if (event.type === 'status' && event.status === 'connected') {
        reconnectAttemptRef.current = 0;
      }

      if ((event.type === 'partial' || event.type === 'final')) {
        // Drop any late in-flight transcripts while half-duplex gate is muted.
        if (mutedRef.current) {
          return;
        }
        if (event.text.trim().length > 0) {
          recordSpeechActivity();
        }
      }

      if (event.type === 'error' && (event.code === 'missing_api_key' || event.code === 'invalid_api_key')) {
        fatalErrorRef.current = true;
        sleepingRef.current = true;
        activeRef.current = false;
        clearTimers();
        closeSocket();
        teardownAudioNodes();
        if (audioCtxRef.current && audioCtxRef.current.state === 'running') {
          void audioCtxRef.current.suspend().catch(() => undefined);
        }
        if (mountedRef.current) {
          setIsStreaming(false);
          setIsSleeping(true);
        }
      }

      callbacksRef.current.onEvent(event);
    };

    socket.onerror = () => {
      // onclose handles backoff cleanly without double-reporting.
    };

    socket.onclose = (closeEvent: CloseEvent) => {
      if (wsRef.current === socket) {
        wsRef.current = null;
        wsInitSentRef.current = false;
      }
      if (pingTimerRef.current !== null) {
        window.clearInterval(pingTimerRef.current);
        pingTimerRef.current = null;
      }
      if (!activeRef.current || sleepingRef.current || fatalErrorRef.current) {
        return;
      }

      const reason = closeEvent.reason || '';
      const isTerminalClose =
        closeEvent.code === 1008 ||
        (closeEvent.code === 1000 &&
          (reason === 'session_timeout' || reason === 'client_closed'));
      if (isTerminalClose) {
        fatalErrorRef.current = true;
        sleepingRef.current = true;
        activeRef.current = false;
        clearTimers();
        teardownAudioNodes();
        if (audioCtxRef.current && audioCtxRef.current.state === 'running') {
          void audioCtxRef.current.suspend().catch(() => undefined);
        }
        if (mountedRef.current) {
          setIsStreaming(false);
          setIsSleeping(true);
        }
        callbacksRef.current.onSocketTerminalClose?.(closeEvent.code, reason);
        return;
      }

      const attempt = reconnectAttemptRef.current;
      const delayMs = BACKOFF_SCHEDULE_MS[Math.min(attempt, BACKOFF_SCHEDULE_MS.length - 1)];
      reconnectAttemptRef.current = attempt + 1;
      callbacksRef.current.onSocketDrop(attempt + 1, delayMs);

      reconnectTimerRef.current = window.setTimeout(() => {
        reconnectTimerRef.current = null;
        connectSocket();
      }, delayMs);
    };
  }, [clearTimers, closeSocket, recordSpeechActivity, sendControlMessage, sessionId, teardownAudioNodes]);

  const startSilenceWatchdog = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearInterval(silenceTimerRef.current);
    }
    silenceTimerRef.current = window.setInterval(() => {
      if (!activeRef.current || sleepingRef.current || mutedRef.current || lastSpeechAtRef.current === null) {
        return;
      }
      const elapsed = Date.now() - lastSpeechAtRef.current;
      if (mountedRef.current) {
        setSilenceMs(elapsed);
      }
      if (elapsed >= sleepTimeoutMs) {
        sleep();
      }
    }, 1000);
  }, [sleep, sleepTimeoutMs]);

  const attachAudioCapture = useCallback(
    async (audioCtx: AudioContext, stream: MediaStream) => {
      const source = audioCtx.createMediaStreamSource(stream);
      sourceNodeRef.current = source;

      // Silent sink keeps ScriptProcessorNode ticking without audible speaker feedback.
      const muteGain = audioCtx.createGain();
      muteGain.gain.value = 0;
      muteGainRef.current = muteGain;

      if (typeof audioCtx.audioWorklet !== 'undefined') {
        try {
          if (!loadedWorkletContexts.has(audioCtx)) {
            await audioCtx.audioWorklet.addModule('/pcm-processor.js');
            loadedWorkletContexts.add(audioCtx);
          }
          if (!mountedRef.current || !activeRef.current) {
            return;
          }
          const workletNode = new AudioWorkletNode(audioCtx, 'panna-pcm-processor');
          workletNode.port.onmessage = (msg: MessageEvent<unknown>) => {
            if (isWorkletPcmMessage(msg.data)) {
              sendPcmChunk(msg.data.pcm, msg.data.rms);
            }
          };
          source.connect(workletNode);
          workletNode.connect(muteGain);
          muteGain.connect(audioCtx.destination);
          workletNodeRef.current = workletNode;
          return;
        } catch {
          // Fall through to ScriptProcessorNode fallback cleanly.
        }
      }

      if (!mountedRef.current || !activeRef.current) {
        return;
      }

      const bufferSize = 4096;
      const scriptNode = audioCtx.createScriptProcessor(bufferSize, 1, 1);
      const downsampler = new PcmDownsampler(audioCtx.sampleRate);
      scriptNode.onaudioprocess = (audioEvent: AudioProcessingEvent) => {
        const channel = audioEvent.inputBuffer.getChannelData(0);
        downsampler.push(channel, sendPcmChunk);
      };
      source.connect(scriptNode);
      scriptNode.connect(muteGain);
      muteGain.connect(audioCtx.destination);
      scriptNodeRef.current = scriptNode;
    },
    [sendPcmChunk]
  );

  const openAudioAndSocket = useCallback(async () => {
    const AudioCtxCtor = getAudioContextConstructor();
    if (!AudioCtxCtor || !navigator.mediaDevices?.getUserMedia) {
      callbacksRef.current.onMicError('unsupported');
      return;
    }

    // Create/resume AudioContext synchronously within the user gesture stack.
    let audioCtx = audioCtxRef.current;
    if (!audioCtx || audioCtx.state === 'closed') {
      audioCtx = new AudioCtxCtor();
      audioCtxRef.current = audioCtx;
    }
    const resumePromise =
      audioCtx.state === 'suspended' ? audioCtx.resume().catch(() => undefined) : Promise.resolve();

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      if (mountedRef.current) {
        activeRef.current = false;
        setIsStreaming(false);
        callbacksRef.current.onMicError(classifyMicError(err));
      }
      return;
    }

    await resumePromise;

    if (!mountedRef.current || !activeRef.current || sleepingRef.current) {
      for (const track of stream.getTracks()) {
        track.stop();
      }
      return;
    }

    mediaStreamRef.current = stream;
    await attachAudioCapture(audioCtx, stream);

    if (!mountedRef.current || !activeRef.current || sleepingRef.current) {
      teardownAudioNodes();
      return;
    }

    recordSpeechActivity();
    if (mountedRef.current) {
      setIsStreaming(true);
      setIsSleeping(false);
    }
    startSilenceWatchdog();
    connectSocket();
  }, [attachAudioCapture, connectSocket, recordSpeechActivity, startSilenceWatchdog, teardownAudioNodes]);

  const start = useCallback(
    async (initialKeyterms?: string[]) => {
      if (initialKeyterms) {
        keytermsRef.current = sanitizeKeyterms(initialKeyterms);
      }
      fatalErrorRef.current = false;
      sleepingRef.current = false;
      activeRef.current = true;
      reconnectAttemptRef.current = 0;
      clearTimers();
      closeSocket();
      teardownAudioNodes();
      await openAudioAndSocket();
    },
    [clearTimers, closeSocket, openAudioAndSocket, teardownAudioNodes]
  );

  const wake = useCallback(async () => {
    fatalErrorRef.current = false;
    sleepingRef.current = false;
    activeRef.current = true;
    reconnectAttemptRef.current = 0;
    if (mountedRef.current) {
      setIsSleeping(false);
    }
    clearTimers();
    closeSocket();
    teardownAudioNodes();
    await openAudioAndSocket();
  }, [clearTimers, closeSocket, openAudioAndSocket, teardownAudioNodes]);

  const syncLocalKeyterms = useCallback((terms: string[]) => {
    keytermsRef.current = sanitizeKeyterms(terms);
  }, []);

  const updateKeyterms = useCallback(
    (terms: string[]) => {
      const cleaned = sanitizeKeyterms(terms);
      keytermsRef.current = cleaned;
      sendControlMessage({ type: 'update_keyterms', keyterms: cleaned });
    },
    [sendControlMessage]
  );

  const updateSttConfig = useCallback(
    (config: { languageCode?: string; mode?: SttMode }) => {
      const next: { languageCode?: string; mode?: SttMode } = {};
      if (config.languageCode) {
        next.languageCode = config.languageCode;
      }
      if (config.mode) {
        next.mode = config.mode;
      }
      sttConfigRef.current = next;
      sendControlMessage({
        type: 'update_stt_config',
        ...(next.languageCode ? { language_code: next.languageCode } : {}),
        ...(next.mode ? { mode: next.mode } : {}),
      });
    },
    [sendControlMessage]
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stop();
    };
  }, [stop]);

  return {
    isStreaming,
    isSleeping,
    isMuted,
    silenceMs,
    lastSpeechAt,
    start,
    wake,
    sleep,
    stop,
    setMuted,
    playWavAudio,
    playStreamAudio,
    stopPlayback,
    updateKeyterms,
    syncLocalKeyterms,
    updateSttConfig,
  };
}
