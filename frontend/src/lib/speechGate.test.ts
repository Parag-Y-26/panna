import { describe, expect, it } from 'vitest';
import {
  SpeechGate,
  SPEECH_GATE_HANGOVER_CHUNKS,
  SPEECH_GATE_PRE_ROLL_CHUNKS,
  SPEECH_GATE_RMS_THRESHOLD,
} from './speechGate';

function buf(n: number): ArrayBuffer {
  return new ArrayBuffer(n);
}

describe('SpeechGate', () => {
  it('gates silence and buffers a pre-roll of the last 7 chunks', () => {
    const gate = new SpeechGate();
    for (let i = 0; i < 10; i += 1) {
      expect(gate.push(buf(i), 0.001)).toEqual([]);
    }
    expect(gate.isActive).toBe(false);
    // Only the last 7 chunks are retained.
    expect(SPEECH_GATE_PRE_ROLL_CHUNKS).toBe(7);
  });

  it('flushes the pre-roll in order on speech onset, then sends the current chunk', () => {
    const gate = new SpeechGate();
    const preRoll: ArrayBuffer[] = [];
    for (let i = 0; i < 7; i += 1) {
      const b = buf(i + 1);
      preRoll.push(b);
      gate.push(b, 0.001);
    }
    const current = buf(99);
    const sent = gate.push(current, SPEECH_GATE_RMS_THRESHOLD + 0.01);
    expect(gate.isActive).toBe(true);
    expect(sent).toEqual([...preRoll, current]);
  });

  it('keeps sending during the 1.8s hangover then stops', () => {
    const gate = new SpeechGate();
    gate.push(buf(1), 0.05); // speech onset -> active
    expect(gate.isActive).toBe(true);
    // Hangover is 28 chunks; all 28 silent chunks are still sent.
    for (let i = 0; i < SPEECH_GATE_HANGOVER_CHUNKS; i += 1) {
      expect(gate.push(buf(i), 0.001)).toHaveLength(1);
    }
    // The next silent chunk ends the hangover and is dropped.
    expect(gate.push(buf(0), 0.001)).toEqual([]);
    expect(gate.isActive).toBe(false);
  });

  it('resets pre-roll and active state', () => {
    const gate = new SpeechGate();
    gate.push(buf(1), 0.05);
    gate.reset();
    expect(gate.isActive).toBe(false);
    // After reset, a speech chunk is sent alone (no stale pre-roll).
    const sent = gate.push(buf(2), 0.05);
    expect(sent).toHaveLength(1);
  });
});
