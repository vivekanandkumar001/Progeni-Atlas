'use client';

import React, { useState, useEffect, useRef } from 'react';
import { Wifi, RefreshCw } from 'lucide-react';
import { apiFetch } from '@/lib/api';

export type NetworkCheckStatus = 'PENDING' | 'RUNNING' | 'PASSED' | 'FAILED' | 'ERROR';

export interface NetworkMetrics {
  latencyMs: number;
  jitterMs: number;
  packetQuality: string;
  passed: boolean;
  status: NetworkCheckStatus;
  message: string;
}

interface NetworkJitterGaugeProps {
  autoStart?: boolean;
  onMetricsComplete?: (metrics: NetworkMetrics) => void;
}

export const NetworkJitterGauge: React.FC<NetworkJitterGaugeProps> = ({ autoStart = true, onMetricsComplete }) => {
  const [status, setStatus] = useState<NetworkCheckStatus>('PENDING');
  const [latency, setLatency] = useState<number | null>(null);
  const [jitter, setJitter] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const onMetricsRef = useRef(onMetricsComplete);
  onMetricsRef.current = onMetricsComplete;

  const runPingTest = React.useCallback(async () => {
    setStatus('RUNNING');
    setError(null);
    setLatency(null);
    setJitter(null);
    onMetricsRef.current?.({
      latencyMs: 0,
      jitterMs: 0,
      packetQuality: 'Unavailable',
      passed: false,
      status: 'RUNNING',
      message: 'Checking connection quality...',
    });

    // Five tiny, rate-limit-exempt probes to a route that does no database work,
    // so the measured RTT is the browser→API path only.
    const PING_COUNT = 5;
    const PING_TIMEOUT_MS = 2500;
    // Max allowable RTT threshold (3500ms allows mobile networks & Cloudflare tunnels to operate reliably)
    const MAX_ALLOWABLE_RTT_MS = 3500;

    const finish = (samples: number[]) => {
      const avg = Math.round(samples.reduce((a, b) => a + b, 0) / samples.length);
      const variation = Math.round(
        samples.slice(1).reduce((sum, ping, i) => sum + Math.abs(ping - samples[i]), 0) / (samples.length - 1)
      );

      setLatency(avg);
      setJitter(variation);

      const passed = avg <= MAX_ALLOWABLE_RTT_MS;
      const finalStatus: NetworkCheckStatus = passed ? 'PASSED' : 'FAILED';
      const msg = passed
        ? 'Connection looks good — your network is stable for the interview.'
        : 'Network latency too high. Try switching to a stronger Wi‑Fi connection.';

      setStatus(finalStatus);

      onMetricsRef.current?.({
        latencyMs: avg,
        jitterMs: variation,
        packetQuality: 'HTTP reachability measured',
        passed,
        status: finalStatus,
        message: msg,
      });
    };

    const pings: number[] = [];
    try {
      for (let i = 0; i < PING_COUNT; i++) {
        const start = performance.now();
        const res = await apiFetch('/api/ping', {
          cache: 'no-store',
          signal: AbortSignal.timeout(PING_TIMEOUT_MS),
        });
        if (!res.ok) throw new Error(`Ping returned HTTP ${res.status}`);
        await res.json().catch(() => undefined);
        pings.push(Math.round(performance.now() - start));

        // Publish live averages as samples arrive so the numbers show immediately
        // instead of leaving the card on "--" until all five probes finish.
        const partialAvg = Math.round(pings.reduce((a, b) => a + b, 0) / pings.length);
        setLatency(partialAvg);
        if (pings.length > 1) {
          setJitter(
            Math.round(
              pings.slice(1).reduce((sum, ping, idx) => sum + Math.abs(ping - pings[idx]), 0) / (pings.length - 1)
            )
          );
        }
      }
      finish(pings);
    } catch (err) {
      // Partial data is still useful: a slow/failed probe after two good ones
      // should report a real measurement rather than force a full retry.
      if (pings.length >= 2) {
        finish(pings);
        return;
      }
      const timedOut = err instanceof DOMException && err.name === 'TimeoutError';
      const errMsg = timedOut
        ? `Ping timed out after ${PING_TIMEOUT_MS} ms`
        : err instanceof Error
        ? err.message
        : 'Network test failed.';
      setError(errMsg);
      setStatus('ERROR');
      onMetricsRef.current?.({
        latencyMs: 0,
        jitterMs: 0,
        packetQuality: 'Error',
        passed: false,
        status: 'ERROR',
        message: `Network health check error: ${errMsg}`,
      });
    }
  }, []);

  useEffect(() => {
    if (autoStart) {
      void runPingTest();
    }
  }, [autoStart, runPingTest]);

  return (
    <section className="p-4 sm:p-5 space-y-4" aria-labelledby="connection-check-title">
      <div className="flex items-center justify-between border-b border-line pb-3">
        <div className="flex items-center gap-2.5">
          <Wifi
            className={`w-5 h-5 ${status === 'PASSED' ? 'text-accent-emerald' : status === 'FAILED' || status === 'ERROR' ? 'text-accent-rose' : 'text-accent-blue animate-pulse'}`}
          />
          <div>
            <h3 id="connection-check-title" className="text-sm font-bold text-ink">Connection Check</h3>
            <p className="text-[11px] text-ink-muted">
              {status === 'RUNNING'
                ? 'Checking connection quality...'
                : status === 'PASSED'
                ? 'Connection looks good — your network is stable for the interview.'
                : status === 'FAILED'
                ? 'Network latency too high. Try switching to a stronger Wi‑Fi connection.'
                : status === 'ERROR'
                ? 'Network health check error. Please check your connection and retry.'
                : 'Measurement pending'}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void runPingTest()}
          disabled={status === 'RUNNING'}
          className="p-2 rounded-xl bg-inset border border-line disabled:opacity-50 hover:bg-surface-3 transition-colors cursor-pointer"
          title="Re-run network test"
        >
          <RefreshCw className={`w-4 h-4 ${status === 'RUNNING' ? 'animate-spin text-accent-blue' : ''}`} />
        </button>
      </div>

      {error && <p className="text-xs text-accent-rose">Network test error: {error}</p>}

      <div className="flex gap-6 text-xs font-mono">
        <span className={latency !== null && latency > 3500 ? 'text-accent-rose font-bold' : 'text-ink-muted'}>
          Round trip: {latency === null ? '--' : `${latency} ms`}
        </span>
        <span className="text-ink-muted">Timing variation: {jitter === null ? '--' : `${jitter} ms`}</span>
      </div>
    </section>
  );
};