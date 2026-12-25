/**
 * Client-side RMS speech gate with a pre-roll ring buffer and post-speech hangover.
 *
 * Keeps `saaras:v4` from being billed for page turns, thinking pauses, or PAUSED
 * silence while never clipping the first syllable of resumed speech.
 */

export const SPEECH_GATE_PRE_ROLL_CHUNKS = 7; // ~448 ms at 64 ms/chunk
export const SPEECH_GATE_HANGOVER_CHUNKS = 28; // ~1.8 s at 64 ms/chunk
export const SPEECH_GATE_RMS_THRESHOLD = 0.02;

export interface SpeechGateOptions {
  rmsThreshold?: number;
  preRollChunks?: number;
  hangoverChunks?: number;
}

export class SpeechGate {
  private readonly rmsThreshold: number;
  private readonly preRollChunks: number;
  private readonly hangoverChunks: number;
  private active = false;
  private hangoverRemaining = 0;
  private preRoll: ArrayBuffer[] = [];

  constructor(options: SpeechGateOptions = {}) {
    this.rmsThreshold = options.rmsThreshold ?? SPEECH_GATE_RMS_THRESHOLD;
    this.preRollChunks = options.preRollChunks ?? SPEECH_GATE_PRE_ROLL_CHUNKS;
    this.hangoverChunks = options.hangoverChunks ?? SPEECH_GATE_HANGOVER_CHUNKS;
  }

  get isActive(): boolean {
    return this.active;
  }

  reset(): void {
    this.active = false;
    this.hangoverRemaining = 0;
    this.preRoll = [];
  }

  /**
   * Feed one PCM chunk. Returns the chunks to send over the WebSocket in order
   * (empty when gated/silent).
   */
  push(buffer: ArrayBuffer, rms: number): ArrayBuffer[] {
    if (rms >= this.rmsThreshold) {
      if (!this.active) {
        this.active = true;
        const flushed = [...this.preRoll, buffer];
        this.preRoll = [];
        this.hangoverRemaining = this.hangoverChunks;
        return flushed;
      }
      this.hangoverRemaining = this.hangoverChunks;
      return [buffer];
    }

    if (this.active) {
      if (this.hangoverRemaining > 0) {
        this.hangoverRemaining -= 1;
        return [buffer];
      }
      // Hangover expired: stop sending until speech resumes.
      this.active = false;
      return [];
    }

    // Gated/silent: keep the last N chunks so resumed speech is never clipped.
    this.preRoll.push(buffer);
    if (this.preRoll.length > this.preRollChunks) {
      this.preRoll.shift();
    }
    return [];
  }
}
