/**
 * PCM capture AudioWorklet.
 *
 * Downsamples the microphone stream to 16 kHz mono and emits 20 ms frames as
 * transferable Int16Array (320 samples = 640 bytes), exactly the payload the
 * agent WebSocket protocol expects. It replaces the MediaRecorder/blob path.
 */
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.targetRate = opts.targetSampleRate || 16000;
    this.frameMs = opts.frameMs || 20;
    // `sampleRate` is a global in the AudioWorklet scope.
    this.ratio = sampleRate / this.targetRate;
    this.frameSamples = Math.round((this.targetRate * this.frameMs) / 1000);
    this.buffer = new Float32Array(this.frameSamples);
    this.filled = 0;
    this.acc = 0;
    this.accCount = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i += 1) {
      this.acc += channel[i];
      this.accCount += 1;
      if (this.accCount >= this.ratio) {
        // Box-filter decimation: average over the source samples in this step.
        this.buffer[this.filled] = this.acc / this.accCount;
        this.filled += 1;
        this.acc = 0;
        this.accCount = 0;
        if (this.filled === this.frameSamples) {
          const pcm = new Int16Array(this.frameSamples);
          for (let j = 0; j < this.frameSamples; j += 1) {
            const sample = Math.max(-1, Math.min(1, this.buffer[j]));
            pcm[j] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
          }
          this.port.postMessage(pcm, [pcm.buffer]);
          this.filled = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('pcm-capture-processor', PcmCaptureProcessor);
