/*
 * AudioWorklet processor that downsamples arbitrary microphone sample rates
 * to 16 kHz mono signed 16-bit little-endian linear PCM in RAM only.
 * Never persists or logs audio samples.
 */

const TARGET_SAMPLE_RATE = 16000;
const CHUNK_SAMPLE_COUNT = 1024; // 64 ms at 16 kHz (2048 bytes per WS frame)

class PcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._ratio = sampleRate / TARGET_SAMPLE_RATE;
    this._chunk = new Int16Array(CHUNK_SAMPLE_COUNT);
    this._chunkIndex = 0;
    this._energySum = 0;
    this._accumSum = 0;
    this._accumCount = 0;
    this._nextStep = this._ratio;
    this._inputSeen = 0;
  }

  _emitChunk() {
    const buffer = new ArrayBuffer(CHUNK_SAMPLE_COUNT * 2);
    const view = new DataView(buffer);
    for (let i = 0; i < CHUNK_SAMPLE_COUNT; i += 1) {
      view.setInt16(i * 2, this._chunk[i], true);
    }
    const rms = Math.sqrt(this._energySum / CHUNK_SAMPLE_COUNT);
    this.port.postMessage({ pcm: buffer, rms }, [buffer]);
    this._chunkIndex = 0;
    this._energySum = 0;
  }

  _pushSample(floatSample) {
    const clamped = floatSample > 1 ? 1 : floatSample < -1 ? -1 : floatSample;
    this._energySum += clamped * clamped;
    this._chunk[this._chunkIndex] =
      clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
    this._chunkIndex += 1;

    if (this._chunkIndex >= CHUNK_SAMPLE_COUNT) {
      this._emitChunk();
    }
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0 || !input[0]) {
      return true;
    }

    const channel = input[0];
    for (let i = 0; i < channel.length; i += 1) {
      this._accumSum += channel[i];
      this._accumCount += 1;
      this._inputSeen += 1;

      if (this._inputSeen >= this._nextStep) {
        const averaged = this._accumCount > 0 ? this._accumSum / this._accumCount : 0;
        this._pushSample(averaged);
        this._accumSum = 0;
        this._accumCount = 0;
        this._nextStep += this._ratio;
      }
    }

    // Keep counters bounded during long reading sessions.
    if (this._inputSeen > 10000000) {
      this._nextStep -= this._inputSeen;
      this._inputSeen = 0;
    }

    return true;
  }
}

registerProcessor('panna-pcm-processor', PcmProcessor);
