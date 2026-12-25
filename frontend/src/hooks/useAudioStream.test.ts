import { describe, expect, it, vi } from 'vitest';
import { PcmDownsampler, sanitizeKeyterms, silenceAudioElement } from './useAudioStream';

describe('sanitizeKeyterms', () => {
  it('deduplicates case-insensitively and preserves first casing', () => {
    expect(sanitizeKeyterms(['Ravi', 'ravi', 'RAVI', 'Meera'])).toEqual(['Ravi', 'Meera']);
  });

  it('trims, drops empties, and truncates to 64 chars', () => {
    const long = 'x'.repeat(100);
    expect(sanitizeKeyterms(['  Ravi  ', '', '   ', long])).toEqual(['Ravi', 'x'.repeat(64)]);
  });

  it('caps at 50 unique terms', () => {
    const terms = Array.from({ length: 80 }, (_, i) => `term${i}`);
    expect(sanitizeKeyterms(terms)).toHaveLength(50);
  });
});

describe('PcmDownsampler', () => {
  it('emits 1024-sample 16-bit chunks after downsampling to 16 kHz', () => {
    const downsampler = new PcmDownsampler(48000);
    const chunks: Array<{ bytes: number; rms: number }> = [];
    // 48000 Hz -> 16 kHz is a 3:1 ratio. Feed enough input for one full chunk.
    const input = new Float32Array(1024 * 3);
    input.fill(0.5);
    downsampler.push(input, (pcm, rms) => chunks.push({ bytes: pcm.byteLength, rms }));

    expect(chunks).toHaveLength(1);
    expect(chunks[0].bytes).toBe(1024 * 2);
    expect(chunks[0].rms).toBeGreaterThan(0);
  });

  it('does not emit a chunk before 1024 output samples are accumulated', () => {
    const downsampler = new PcmDownsampler(16000);
    const chunks: number[] = [];
    downsampler.push(new Float32Array(512), (pcm) => chunks.push(pcm.byteLength));
    expect(chunks).toHaveLength(0);
  });
});

describe('silenceAudioElement (barge-in cleanup)', () => {
  it('pauses, detaches handlers, resets src and reloads the audio element', () => {
    const pause = vi.fn();
    const load = vi.fn();
    const removeAttribute = vi.fn();
    const audioEl = {
      onended: (() => undefined) as (() => void) | null,
      onerror: (() => undefined) as (() => void) | null,
      pause,
      load,
      removeAttribute,
    } as unknown as HTMLAudioElement;

    silenceAudioElement(audioEl);

    expect(pause).toHaveBeenCalledTimes(1);
    expect(removeAttribute).toHaveBeenCalledWith('src');
    expect(load).toHaveBeenCalledTimes(1);
    expect(audioEl.onended).toBeNull();
    expect(audioEl.onerror).toBeNull();
  });

  it('is a safe no-op for null', () => {
    expect(() => silenceAudioElement(null)).not.toThrow();
  });
});
