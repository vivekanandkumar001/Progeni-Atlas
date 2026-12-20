'use client';

import { useCallback, useEffect, useState, type CSSProperties } from 'react';

import { apiFetch } from '@/lib/api';

type RedFlag = { flag: string; count: number };
type Cohort = { cohort: string; sessions: number; avg_score: number };

type Analytics = {
  range_days: number;
  sessions: number;
  completed_sessions: number;
  completion_rate: number;
  avg_score: number | null;
  probe_rate: number;
  probe_score_avg: number | null;
  non_probe_score_avg: number | null;
  probe_score_lift: number | null;
  red_flag_clusters: RedFlag[];
  stage_coverage: Record<string, number>;
  proctoring_events: Record<string, number>;
  voice_cost_inr: number;
  voice_latency_ms: { p50: number | null; p95: number | null; samples: number };
  cohorts: Cohort[];
  cohorts_suppressed: number;
  privacy: string;
};

const RANGES = [7, 30, 90];

const card: CSSProperties = {
  background: '#fff',
  border: '1px solid #e4e7ec',
  borderRadius: 14,
  padding: 18,
};
const muted: CSSProperties = { color: '#667085', fontSize: 13 };
const kpiValue: CSSProperties = { fontSize: 26, fontWeight: 700, marginTop: 4, letterSpacing: '-0.4px' };
const th: CSSProperties = {
  textAlign: 'left',
  fontSize: 11,
  textTransform: 'uppercase',
  letterSpacing: '0.6px',
  color: '#667085',
  padding: '8px 10px',
  borderBottom: '1px solid #e4e7ec',
};
const td: CSSProperties = { padding: '9px 10px', borderBottom: '1px solid #f2f4f7', fontSize: 13 };

function pct(value: number | null | undefined): string {
  return value == null ? '—' : `${Math.round(value * 100)}%`;
}

function num(value: number | null | undefined, digits = 1, suffix = ''): string {
  return value == null ? '—' : `${value.toFixed(digits)}${suffix}`;
}

export default function RecruiterAnalyticsPage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async (range: number) => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch(`/api/recruiter/analytics/interviews?days=${range}`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error || `Request failed (${res.status})`);
      setData(body as Analytics);
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : 'Could not load analytics.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(days);
  }, [days, load]);

  const exportCsv = () => {
    if (!data) return;
    const rows: Array<Array<string | number>> = [
      ['metric', 'value'],
      ['range_days', data.range_days],
      ['sessions', data.sessions],
      ['completion_rate', data.completion_rate],
      ['avg_score', data.avg_score ?? ''],
      ['probe_rate', data.probe_rate],
      ['probe_score_lift', data.probe_score_lift ?? ''],
      ['voice_cost_inr', data.voice_cost_inr],
      ['voice_p50_ms', data.voice_latency_ms.p50 ?? ''],
      ['voice_p95_ms', data.voice_latency_ms.p95 ?? ''],
    ];
    for (const cohort of data.cohorts) {
      rows.push([`cohort:${cohort.cohort}`, `${cohort.sessions} sessions / avg ${cohort.avg_score}`]);
    }
    const csv = rows.map((row) => row.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(',')).join('\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `interview-analytics-${data.range_days}d.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <main style={{ minHeight: '100vh', background: '#f8fafc', padding: '32px 20px 60px', fontFamily: 'system-ui, sans-serif' }}>
      <div style={{ maxWidth: 1120, margin: '0 auto' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div>
            <h1 style={{ fontSize: 28, margin: 0, letterSpacing: '-0.5px' }}>Interview Analytics</h1>
            <p style={{ ...muted, margin: '6px 0 0' }}>
              Aggregate quality, integrity and cost signals for your organisation.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            {RANGES.map((range) => (
              <button
                key={range}
                onClick={() => setDays(range)}
                style={{
                  padding: '8px 14px',
                  borderRadius: 8,
                  border: '1px solid ' + (days === range ? '#101828' : '#d0d5dd'),
                  background: days === range ? '#101828' : '#fff',
                  color: days === range ? '#fff' : '#344054',
                  cursor: 'pointer',
                  fontSize: 13,
                }}
              >
                {range}d
              </button>
            ))}
            <button
              onClick={exportCsv}
              disabled={!data}
              style={{
                padding: '8px 14px',
                borderRadius: 8,
                border: '1px solid #d0d5dd',
                background: '#fff',
                color: '#344054',
                cursor: data ? 'pointer' : 'not-allowed',
                fontSize: 13,
              }}
            >
              Export CSV
            </button>
          </div>
        </div>

        {loading && <div style={{ ...card, marginTop: 22, ...muted }}>Loading analytics…</div>}

        {!loading && error && (
          <div style={{ ...card, marginTop: 22, borderColor: '#fda29b', color: '#b42318' }}>
            {error}
          </div>
        )}

        {!loading && !error && data && (
          <>
            <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12, marginTop: 22 }}>
              <div style={card}><div style={muted}>Sessions</div><div style={kpiValue}>{data.sessions}</div><div style={muted}>{data.completed_sessions} completed</div></div>
              <div style={card}><div style={muted}>Completion</div><div style={kpiValue}>{pct(data.completion_rate)}</div></div>
              <div style={card}><div style={muted}>Avg score</div><div style={kpiValue}>{num(data.avg_score, 1)}</div></div>
              <div style={card}><div style={muted}>Probe rate</div><div style={kpiValue}>{pct(data.probe_rate)}</div><div style={muted}>lift {num(data.probe_score_lift, 2)}</div></div>
              <div style={card}><div style={muted}>Voice cost</div><div style={kpiValue}>₹{data.voice_cost_inr.toFixed(2)}</div></div>
              <div style={card}><div style={muted}>Voice latency</div><div style={kpiValue}>{num(data.voice_latency_ms.p50, 0, 'ms')}</div><div style={muted}>p95 {num(data.voice_latency_ms.p95, 0, 'ms')} · {data.voice_latency_ms.samples} samples</div></div>
            </section>

            <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 16, marginTop: 16 }}>
              <div style={card}>
                <h2 style={{ fontSize: 15, margin: '0 0 8px' }}>Red-flag clusters</h2>
                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                  <thead><tr><th style={th}>Flag</th><th style={th}>Count</th></tr></thead>
                  <tbody>
                    {data.red_flag_clusters.length === 0 && <tr><td style={td} colSpan={2}>No red flags</td></tr>}
                    {data.red_flag_clusters.map((item) => (
                      <tr key={item.flag}><td style={td}>{item.flag}</td><td style={td}>{item.count}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div style={card}>
                <h2 style={{ fontSize: 15, margin: '0 0 8px' }}>Stage coverage</h2>
                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                  <thead><tr><th style={th}>Stage</th><th style={th}>Turns</th></tr></thead>
                  <tbody>
                    {Object.entries(data.stage_coverage).map(([stage, count]) => (
                      <tr key={stage}><td style={td}>{stage}</td><td style={td}>{count}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div style={card}>
                <h2 style={{ fontSize: 15, margin: '0 0 8px' }}>Proctoring events</h2>
                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                  <thead><tr><th style={th}>Event</th><th style={th}>Count</th></tr></thead>
                  <tbody>
                    {Object.entries(data.proctoring_events).length === 0 && <tr><td style={td} colSpan={2}>None recorded</td></tr>}
                    {Object.entries(data.proctoring_events).map(([event, count]) => (
                      <tr key={event}><td style={td}>{event}</td><td style={td}>{count}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section style={{ ...card, marginTop: 16 }}>
              <h2 style={{ fontSize: 15, margin: '0 0 8px' }}>Role cohorts</h2>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead><tr><th style={th}>Cohort</th><th style={th}>Sessions</th><th style={th}>Avg score</th></tr></thead>
                <tbody>
                  {data.cohorts.length === 0 && (
                    <tr><td style={td} colSpan={3}>Not enough sessions for a comparable cohort.</td></tr>
                  )}
                  {data.cohorts.map((cohort) => (
                    <tr key={cohort.cohort}>
                      <td style={td}>{cohort.cohort}</td>
                      <td style={td}>{cohort.sessions}</td>
                      <td style={td}>{cohort.avg_score}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.cohorts_suppressed > 0 && (
                <p style={{ ...muted, marginTop: 10 }}>
                  {data.cohorts_suppressed} small cohort(s) suppressed for privacy.
                </p>
              )}
            </section>

            <p style={{ ...muted, marginTop: 18 }}>{data.privacy}</p>
          </>
        )}
      </div>
    </main>
  );
}
