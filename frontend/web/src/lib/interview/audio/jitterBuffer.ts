/**
 * Playback jitter buffer for agent audio frames.
 *
 * Pure TypeScript (no DOM) so it is unit-testable in Node. Frames carry a
 * monotonic `seq`; the buffer:
 *   - drops duplicates (already played or already queued),
 *   - re-orders frames that arrive early,
 *   - waits `targetMs` (or `targetFrames`) before starting playback,
 *   - skips forward after `gapTimeoutMs` instead of stalling forever,
 *   - counts underruns when playback starves after it had started.
 */

export interface JitterFrame {
  seq: number;
  pcm: Int16Array;
  tsMs?: number;
}

export interface JitterStats {
  received: number;
  played: number;
  duplicates: number;
  gaps: number;
  underruns: number;
  buffered: number;
  nextSeq: number | null;
}

export interface JitterBufferOptions {
  targetMs?: number;
  frameMs?: number;
  gapTimeoutMs?: number;
  maxFrames?: number;
}

const DEFAULTS: Required<JitterBufferOptions> = {
  targetMs: 100,
  frameMs: 20,
  gapTimeoutMs: 250,
  maxFrames: 200,
};

export class JitterBuffer {
  private readonly opts: Required<JitterBufferOptions>;
  private frames = new Map<number, JitterFrame>();
  private nextSeq: number | null = null;
  private highestSeen: number | null = null;
  private playedAny = false;
  private started = false;
  private firstBufferedAt: number | null = null;
  private starved = false;
  private flushed = false;
  private counters = { received: 0, played: 0, duplicates: 0, gaps: 0, underruns: 0 };

  constructor(options: JitterBufferOptions = {}) {
    this.opts = { ...DEFAULTS, ...options };
  }

  get targetFrames(): number {
    return Math.max(1, Math.round(this.opts.targetMs / this.opts.frameMs));
  }

  push(frame: JitterFrame, nowMs: number): boolean {
    this.counters.received += 1;
    if (this.frames.has(frame.seq)) {
      this.counters.duplicates += 1;
      return false;
    }
    if (this.nextSeq !== null && frame.seq < this.nextSeq && (this.playedAny || this.flushed)) {
      this.counters.duplicates += 1;
      return false;
    }
    if (this.frames.size >= this.opts.maxFrames) {
      // Overloaded: drop the oldest queued frame, never grow unbounded.
      const oldest = Math.min(...this.frames.keys());
      this.frames.delete(oldest);
      this.counters.gaps += 1;
    }
    this.frames.set(frame.seq, frame);
    this.highestSeen = this.highestSeen === null ? frame.seq : Math.max(this.highestSeen, frame.seq);
    if (this.nextSeq === null) this.nextSeq = frame.seq;
    else if (!this.playedAny && !this.flushed && frame.seq < this.nextSeq) this.nextSeq = frame.seq;
    if (this.firstBufferedAt === null) this.firstBufferedAt = nowMs;
    return true;
  }

  pull(nowMs: number): JitterFrame | null {
    if (this.nextSeq === null) return null;
    if (this.frames.size === 0) {
      this.started = false;
      if (this.playedAny && !this.starved) {
        this.starved = true;
        this.counters.underruns += 1;
      }
      return null;
    }
    this.starved = false;

    if (!this.frames.has(this.nextSeq)) {
      const minSeq = Math.min(...this.frames.keys());
      const waitedMs = nowMs - (this.firstBufferedAt ?? nowMs);
      if (minSeq > this.nextSeq && waitedMs >= this.opts.gapTimeoutMs) {
        this.counters.gaps += minSeq - this.nextSeq;
        this.nextSeq = minSeq;
      } else {
        return null;
      }
    }

    const prebuffered =
      this.started ||
      this.frames.size >= this.targetFrames ||
      (this.firstBufferedAt !== null && nowMs - this.firstBufferedAt >= this.opts.targetMs);
    if (!prebuffered) return null;

    const frame = this.frames.get(this.nextSeq)!;
    this.frames.delete(this.nextSeq);
    this.nextSeq += 1;
    this.started = true;
    this.playedAny = true;
    this.counters.played += 1;
    if (this.frames.size === 0) this.firstBufferedAt = null;
    return frame;
  }

  /** Drop queued audio after a barge-in / server cancel and re-arm prebuffering. */
  flush(): void {
    this.frames.clear();
    this.started = false;
    this.firstBufferedAt = null;
    this.starved = false;
    this.flushed = true;
    if (this.highestSeen !== null) {
      this.nextSeq = this.highestSeen + 1;
    }
  }

  stats(): JitterStats {
    return {
      ...this.counters,
      buffered: this.frames.size,
      nextSeq: this.nextSeq,
    };
  }

  reset(): void {
    this.frames.clear();
    this.nextSeq = null;
    this.highestSeen = null;
    this.playedAny = false;
    this.started = false;
    this.flushed = false;
    this.firstBufferedAt = null;
    this.starved = false;
    this.counters = { received: 0, played: 0, duplicates: 0, gaps: 0, underruns: 0 };
  }
}
