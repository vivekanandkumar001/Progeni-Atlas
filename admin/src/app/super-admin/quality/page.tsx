'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Award, Download, Gauge, Scale, Target } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Pill,
  RefreshButton,
} from '@/components/super-admin/ui';
import { formatNumber, saFetch } from '@/lib/super-admin';

type RatingStatus = {
  completed_sessions: number;
  rated_pass_a: number;
  rated_pass_b: number;
  dual_rated: number;
  target_dual_rated: number;
  remaining: number;
  ready_for_icc: boolean;
};

type CalibrationReport = {
  sessions_seen?: number;
  dual_rated?: number;
  target_dual_rated?: number;
  overall_mean_pearson_r?: number | null;
  verdict?: string;
  ready_for_launch_claim?: boolean;
  per_dimension?: Record<string, { pairs?: number; pearson_r?: number | null; icc_2_1?: number | null }>;
};

type LlmHumanReport = {
  paired_sessions?: number;
  overall_mean_icc_2_1?: number | null;
  overall_mean_delta_llm_minus_human?: number | null;
  verdict?: string;
  interpretation?: string;
  per_dimension?: Record<string, {
    pairs?: number;
    pearson_r?: number | null;
    icc_2_1?: number | null;
    mean_delta_llm_minus_human?: number | null;
    mean_abs_error?: number | null;
  }>;
};

type ThresholdRow = {
  threshold: number;
  precision?: number | null;
  recall?: number | null;
  f1?: number | null;
  youden_j?: number | null;
  tp: number; fp: number; tn: number; fn: number;
};

type ThresholdReport = {
  verdict?: string;
  labeled_sessions?: number;
  min_required?: number;
  positive_rate?: number | null;
  recommended_threshold_f1?: number | null;
  recommended_threshold_youden?: number | null;
  current_thresholds?: number[];
  rows?: ThresholdRow[];
  note?: string;
};

type ParityRow = {
  group: string;
  total: number;
  meanScore?: number | null;
  labeled: number;
  selected: number;
  selectionRate?: number | null;
  impactRatio?: number | null;
  adverseImpactFlagged?: boolean;
};

type ParityReport = {
  slices?: Record<string, ParityRow[]>;
  note?: string;
};

type NpsReport = {
  total?: number;
  nps?: number | null;
  average?: number | null;
  promoters?: number;
  passives?: number;
  detractors?: number;
  comments?: Array<{ score?: number; comment?: string; created_at?: string }>;
};

type BiasRow = {
  group?: string;
  totalCandidates?: number;
  selectedCount?: number;
  selectionRate?: number;
  impactRatio?: number;
  adverseImpactViolated?: boolean;
};

type BiasReport = {
  total_completed_interviews?: number;
  grouped_by?: string;
  adverse_impact_table?: BiasRow[];
  four_fifths_threshold?: number;
  verdict?: string;
};

export default function SuperAdminQualityPage() {
  const [status, setStatus] = useState<RatingStatus | null>(null);
  const [calibration, setCalibration] = useState<CalibrationReport | null>(null);
  const [llmHuman, setLlmHuman] = useState<LlmHumanReport | null>(null);
  const [validation, setValidation] = useState<{ thresholds: ThresholdReport; parity: ParityReport } | null>(null);
  const [nps, setNps] = useState<NpsReport | null>(null);
  const [bias, setBias] = useState<BiasReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, c, n, b, v] = await Promise.all([
        saFetch<RatingStatus & { success: boolean }>('/api/super-admin/transcript-ratings/status'),
        saFetch<{ success: boolean; report?: CalibrationReport; llm_vs_human?: LlmHumanReport }>('/api/super-admin/calibration'),
        saFetch<{ success: boolean } & NpsReport>('/api/super-admin/nps'),
        saFetch<{ success: boolean } & BiasReport>('/api/super-admin/data-governance/bias-audit'),
        saFetch<{ success: boolean; thresholds?: ThresholdReport; parity?: ParityReport }>('/api/super-admin/evaluation-validation'),
      ]);
      setStatus(s);
      setCalibration(c.report || {});
      setLlmHuman(c.llm_vs_human || null);
      setNps(n);
      setBias(b);
      setValidation({ thresholds: v.thresholds || {}, parity: v.parity || {} });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load quality metrics.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const progressPct = status && status.target_dual_rated > 0
    ? Math.min(100, Math.round((status.dual_rated / status.target_dual_rated) * 100))
    : 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Trust & Quality"
        description="Human-rater calibration, candidate NPS and selection-rate parity (NYC LL144 four-fifths rule)."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Transcript dual-rating progress" subtitle="Two independent human passes per completed session" icon={Target} />
          {status ? (
            <div className="mt-4 space-y-3">
              <div className="flex items-center justify-between text-xs">
                <span className="text-ink-muted">
                  {status.dual_rated} / {status.target_dual_rated} dual-rated
                </span>
                <Pill tone={status.ready_for_icc ? 'emerald' : 'amber'}>
                  {status.ready_for_icc ? 'Ready for ICC' : `${status.remaining} remaining`}
                </Pill>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-inset">
                <div className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-indigo-500" style={{ width: `${progressPct}%` }} />
              </div>
              <div className="grid grid-cols-2 gap-2 text-[11px] text-ink-muted sm:grid-cols-4">
                <span>Sessions: <b className="text-ink">{formatNumber(status.completed_sessions)}</b></span>
                <span>Pass A: <b className="text-ink">{status.rated_pass_a}</b></span>
                <span>Pass B: <b className="text-ink">{status.rated_pass_b}</b></span>
                <span>Dual: <b className="text-ink">{status.dual_rated}</b></span>
              </div>
              <a
                href="/api/super-admin/transcript-ratings/export.csv"
                className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface-2 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-3"
              >
                <Download className="h-3.5 w-3.5 text-accent-cyan" />
                Export rating CSV
              </a>
            </div>
          ) : (
            <EmptyState title="No rating data" hint="Dual-rating progress appears after completed sessions are rated." icon={Target} />
          )}
        </Card>

        <Card>
          <CardHeader
            title="Inter-rater calibration"
            subtitle="Pearson r between rating pass A and pass B"
            icon={Gauge}
            action={calibration?.verdict ? <Pill tone={calibration.verdict === 'CALIBRATED' ? 'emerald' : 'amber'}>{calibration.verdict}</Pill> : undefined}
          />
          {calibration && Object.keys(calibration.per_dimension || {}).length > 0 ? (
            <div className="mt-4 space-y-2">
              <p className="text-xs text-ink-muted">
                Overall mean r: <b className="text-ink">{calibration.overall_mean_pearson_r ?? '—'}</b> ·{' '}
                {calibration.dual_rated ?? 0} dual-rated sessions
              </p>
              {Object.entries(calibration.per_dimension || {}).map(([dimension, d]) => (
                <div key={dimension} className="flex items-center justify-between rounded-xl bg-surface-2 px-3 py-2 text-xs">
                  <span className="font-semibold text-ink-muted">{dimension}</span>
                  <span className="tabular-nums text-ink">
                    r = {d.pearson_r ?? '—'} <span className="text-ink-faint">({d.pairs ?? 0} pairs)</span>
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="Not enough dual-rated sessions" hint="Complete more paired ratings to compute calibration." icon={Gauge} />
          )}
        </Card>

        <Card>
          <CardHeader
            title="LLM vs human agreement"
            subtitle="Judge dimensions compared with averaged human passes (0–10)"
            icon={Scale}
            action={
              llmHuman?.verdict ? (
                <Pill tone={llmHuman.verdict === 'CALIBRATED' ? 'emerald' : llmHuman.verdict === 'INSUFFICIENT_DATA' ? 'neutral' : 'amber'}>
                  {llmHuman.verdict}
                </Pill>
              ) : undefined
            }
          />
          {llmHuman && Object.keys(llmHuman.per_dimension || {}).length > 0 ? (
            <div className="mt-4 space-y-2">
              <p className="text-xs text-ink-muted">
                Mean ICC: <b className="text-ink">{llmHuman.overall_mean_icc_2_1 ?? '—'}</b> · Mean delta (LLM − human):{' '}
                <b className="text-ink">
                  {llmHuman.overall_mean_delta_llm_minus_human != null
                    ? `${llmHuman.overall_mean_delta_llm_minus_human > 0 ? '+' : ''}${llmHuman.overall_mean_delta_llm_minus_human}`
                    : '—'}
                </b>{' '}
                · {llmHuman.paired_sessions ?? 0} paired sessions
              </p>
              {Object.entries(llmHuman.per_dimension || {}).map(([dimension, d]) => (
                <div key={dimension} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-surface-2 px-3 py-2 text-xs">
                  <span className="font-semibold text-ink-muted">{dimension}</span>
                  <span className="tabular-nums text-ink">
                    r = {d.pearson_r ?? '—'} · Δ ={' '}
                    {d.mean_delta_llm_minus_human != null
                      ? `${d.mean_delta_llm_minus_human > 0 ? '+' : ''}${d.mean_delta_llm_minus_human}`
                      : '—'}{' '}
                    · MAE = {d.mean_abs_error ?? '—'}{' '}
                    <span className="text-ink-faint">({d.pairs ?? 0} pairs)</span>
                  </span>
                </div>
              ))}
              {llmHuman.interpretation && <p className="text-[10px] text-ink-faint">{llmHuman.interpretation}</p>}
            </div>
          ) : (
            <EmptyState
              title="No paired LLM/human scores yet"
              hint="Rate completed sessions twice; the comparison appears once scorecards and human passes overlap."
              icon={Scale}
            />
          )}
        </Card>

        <Card>
          <CardHeader
            title="Candidate NPS"
            subtitle="Net promoter score from post-interview feedback"
            icon={Award}
            action={nps?.nps != null ? <Pill tone={(nps.nps ?? 0) >= 0 ? 'emerald' : 'rose'}>NPS {nps.nps}</Pill> : undefined}
          />
          <div className="mt-4 grid grid-cols-2 gap-2 text-center sm:grid-cols-4">
            {[
              { label: 'Responses', value: nps?.total ?? 0 },
              { label: 'Promoters', value: nps?.promoters ?? 0 },
              { label: 'Passives', value: nps?.passives ?? 0 },
              { label: 'Detractors', value: nps?.detractors ?? 0 },
            ].map((tile) => (
              <div key={tile.label} className="rounded-xl bg-surface-2 p-3">
                <p className="text-[10px] uppercase text-ink-faint">{tile.label}</p>
                <p className="mt-0.5 text-lg font-black tabular-nums text-ink">{tile.value}</p>
              </div>
            ))}
          </div>
          {(nps?.comments?.length ?? 0) > 0 && (
            <div className="mt-4 max-h-40 space-y-2 overflow-y-auto">
              {(nps?.comments ?? []).slice(0, 10).map((c, i) => (
                <div key={i} className="rounded-xl bg-surface-2 p-2.5 text-[11px] text-ink-muted">
                  <span className="mr-2 font-bold text-ink">{c.score ?? '—'}/10</span>
                  {c.comment || '(no comment)'}
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="Selection-rate parity" subtitle="Four-fifths adverse impact audit" icon={Scale} />
          {(bias?.adverse_impact_table?.length ?? 0) > 0 ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[420px] text-left text-xs">
                <thead>
                  <tr className="text-[9px] uppercase tracking-wider text-ink-faint">
                    <th className="pb-2 pr-3">Group</th>
                    <th className="pb-2 pr-3">Candidates</th>
                    <th className="pb-2 pr-3">Selected</th>
                    <th className="pb-2 pr-3">Rate</th>
                    <th className="pb-2">Impact ratio</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {(bias?.adverse_impact_table ?? []).map((row) => (
                    <tr key={row.group || 'group'}>
                      <td className="py-2 pr-3 text-ink-muted">{row.group || '—'}</td>
                      <td className="py-2 pr-3 tabular-nums text-ink-faint">{row.totalCandidates ?? 0}</td>
                      <td className="py-2 pr-3 tabular-nums text-ink-faint">{row.selectedCount ?? 0}</td>
                      <td className="py-2 pr-3 tabular-nums text-ink-muted">{((row.selectionRate ?? 0) * 100).toFixed(1)}%</td>
                      <td className="py-2">
                        <Pill tone={row.adverseImpactViolated ? 'rose' : 'emerald'}>
                          {(row.impactRatio ?? 1).toFixed(2)}
                        </Pill>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-[11px] text-ink-muted">{bias?.verdict}</p>
            </div>
          ) : (
            <EmptyState
              title="No cohort data yet"
              hint="Selection-rate ratios appear once completed interviews carry cohort tags."
              icon={Scale}
            />
          )}
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Threshold validation & parity"
          subtitle="Recommendation cut-offs checked against real recruiter decisions"
          icon={Target}
          action={
            validation?.thresholds?.verdict ? (
              <Pill tone={validation.thresholds.verdict === 'SUFFICIENT_DATA' ? 'emerald' : 'neutral'}>
                {validation.thresholds.verdict}
              </Pill>
            ) : undefined
          }
        />
        {validation ? (
          <div className="mt-4 space-y-4 text-xs">
            {validation.thresholds.verdict === 'SUFFICIENT_DATA' ? (
              <>
                <p className="text-ink-muted">
                  {validation.thresholds.labeled_sessions} labeled sessions · positive rate{' '}
                  {validation.thresholds.positive_rate != null ? `${(validation.thresholds.positive_rate * 100).toFixed(1)}%` : '—'} ·
                  recommended F1 cut-off <b className="text-ink">{validation.thresholds.recommended_threshold_f1 ?? '—'}</b>{' '}
                  (Youden J: {validation.thresholds.recommended_threshold_youden ?? '—'})
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[420px] text-left">
                    <thead>
                      <tr className="text-[9px] uppercase tracking-wider text-ink-faint">
                        <th className="pb-2 pr-3">Cut-off</th>
                        <th className="pb-2 pr-3">Precision</th>
                        <th className="pb-2 pr-3">Recall</th>
                        <th className="pb-2 pr-3">F1</th>
                        <th className="pb-2">Youden J</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line/60">
                      {(validation.thresholds.rows ?? [])
                        .filter((r) => r.threshold % 10 === 0 || (validation.thresholds.current_thresholds ?? []).includes(r.threshold))
                        .map((r) => (
                          <tr
                            key={r.threshold}
                            className={
                              (validation.thresholds.current_thresholds ?? []).includes(r.threshold)
                                ? 'font-bold text-ink'
                                : 'text-ink-muted'
                            }
                          >
                            <td className="py-1.5 pr-3 tabular-nums">{r.threshold}</td>
                            <td className="py-1.5 pr-3 tabular-nums">{r.precision ?? '—'}</td>
                            <td className="py-1.5 pr-3 tabular-nums">{r.recall ?? '—'}</td>
                            <td className="py-1.5 pr-3 tabular-nums">{r.f1 ?? '—'}</td>
                            <td className="py-1.5 tabular-nums">{r.youden_j ?? '—'}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
                <p className="text-[10px] text-ink-faint">{validation.thresholds.note}</p>
              </>
            ) : (
              <p className="text-ink-muted">{validation.thresholds.note || 'Not enough labeled sessions yet.'}</p>
            )}

            <div className="border-t border-line pt-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Selection parity by slice</p>
              <div className="mt-2 grid gap-3 md:grid-cols-2">
                {Object.entries(validation.parity.slices || {}).map(([slice, rows]) => (
                  <div key={slice} className="rounded-xl bg-surface-2 p-3">
                    <p className="mb-1 font-semibold capitalize text-ink-muted">{slice.replace(/_/g, ' ')}</p>
                    {rows.map((row) => (
                      <div key={row.group} className="flex items-center justify-between py-0.5 text-[11px]">
                        <span className="truncate text-ink-muted">{row.group}</span>
                        <span className="flex items-center gap-2 tabular-nums">
                          <span className="text-ink-faint">{row.labeled} labeled</span>
                          <Pill tone={row.adverseImpactFlagged ? 'rose' : 'emerald'}>
                            {(row.impactRatio ?? 1).toFixed(2)}
                          </Pill>
                        </span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
              {validation.parity.note && <p className="mt-2 text-[10px] text-ink-faint">{validation.parity.note}</p>}
            </div>
          </div>
        ) : null}
      </Card>

      {loading && (
        <p className="text-xs text-ink-muted" role="status">Loading quality metrics…</p>
      )}
    </div>
  );
}
