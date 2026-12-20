'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { ClipboardList } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  GhostButton,
  PageHeader,
  Pill,
  RefreshButton,
  TableSkeleton,
} from '@/components/super-admin/ui';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, saFetch } from '@/lib/super-admin';

type CandidateRow = {
  sessionId: string;
  candidateName: string;
  jobTitle: string;
  overallScore?: number | null;
  hasPassA: boolean;
  hasPassB: boolean;
  raterA?: string | null;
  raterB?: string | null;
  ratedAt?: string | null;
  finishedAt?: string | null;
};

type RatingStatus = {
  completed_sessions: number;
  dual_rated: number;
  target_dual_rated: number;
  remaining: number;
  ready_for_icc: boolean;
};

const DIMENSIONS: Array<{ key: string; label: string }> = [
  { key: 'overall', label: 'Overall' },
  { key: 'relevance', label: 'Relevance' },
  { key: 'depth', label: 'Depth' },
  { key: 'correctness', label: 'Correctness' },
  { key: 'technicalDepth', label: 'Technical depth' },
  { key: 'systemArchitecture', label: 'System architecture' },
  { key: 'communication', label: 'Communication' },
  { key: 'problemSolving', label: 'Problem solving' },
];

const PAGE_SIZE = 25;

function buildPass(form: Record<string, string>): Record<string, number> | null {
  const pass: Record<string, number> = {};
  for (const { key } of DIMENSIONS) {
    const raw = (form[key] ?? '').trim();
    if (!raw) continue;
    const value = Number(raw);
    if (!Number.isFinite(value) || value < 0 || value > 10) continue;
    pass[key] = value;
  }
  return Object.keys(pass).length > 0 ? pass : null;
}

export default function SuperAdminRatingsPage() {
  const { toast } = useSuperAdmin();
  const [status, setStatus] = useState<RatingStatus | null>(null);
  const [items, setItems] = useState<CandidateRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [active, setActive] = useState<CandidateRow | null>(null);
  const [formA, setFormA] = useState<Record<string, string>>({});
  const [formB, setFormB] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, c] = await Promise.all([
        saFetch<{ success: boolean } & RatingStatus>('/api/super-admin/transcript-ratings/status'),
        saFetch<{ success: boolean; items?: CandidateRow[]; total?: number }>(
          `/api/super-admin/transcript-ratings/candidates?status=${filter}&page=${page}&limit=${PAGE_SIZE}`
        ),
      ]);
      setStatus(s);
      setItems(Array.isArray(c.items) ? c.items : []);
      setTotal(Number(c.total) || 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load rating queue.');
    } finally {
      setLoading(false);
    }
  }, [filter, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const openRating = (row: CandidateRow) => {
    setActive(row);
    setFormA({});
    setFormB({});
    setNotes('');
  };

  const submitRating = async () => {
    if (!active) return;
    const passA = buildPass(formA);
    const passB = buildPass(formB);
    if (!passA && !passB) {
      toast('Enter at least one score (0–10) for pass A or B.', 'error');
      return;
    }
    setSaving(true);
    try {
      await saFetch(`/api/super-admin/transcript-ratings/${active.sessionId}`, {
        method: 'POST',
        body: JSON.stringify({
          ...(passA ? { rating_pass_a: passA } : {}),
          ...(passB ? { rating_pass_b: passB } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
        }),
      });
      toast('Rating stored.', 'success');
      setActive(null);
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to store rating.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const renderPassInputs = (
    label: string,
    form: Record<string, string>,
    setForm: React.Dispatch<React.SetStateAction<Record<string, string>>>
  ) => (
    <div className="rounded-xl border border-line bg-surface-2 p-3">
      <p className="text-[11px] font-bold text-ink">{label}</p>
      <div className="mt-2 grid grid-cols-2 gap-2">
        {DIMENSIONS.map((d) => (
          <label key={d.key} className="text-[10px] text-ink-muted">
            {d.label}
            <Input
              type="number"
              min={0}
              max={10}
              step={0.5}
              value={form[d.key] ?? ''}
              onChange={(e) => setForm((f) => ({ ...f, [d.key]: e.target.value }))}
              placeholder="0–10"
            />
          </label>
        ))}
      </div>
    </div>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Transcript Ratings"
        description="Two independent human passes per completed interview. These ratings calibrate the LLM judge (ICC/Pearson) and never expose candidate passwords or PII."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      {status && (
        <Card>
          <CardHeader title="Calibration progress" subtitle="Target before any hiring-facing calibration claim" icon={ClipboardList} />
          <div className="mt-4 flex flex-wrap items-center gap-4 text-xs">
            <Pill tone={status.ready_for_icc ? 'emerald' : 'amber'}>
              {status.dual_rated} / {status.target_dual_rated} dual-rated
            </Pill>
            <span className="text-ink-muted">{status.completed_sessions} completed sessions</span>
            <span className="text-ink-muted">{status.remaining} remaining</span>
            <div className="h-2 min-w-[160px] flex-1 overflow-hidden rounded-full bg-inset">
              <div
                className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-indigo-500"
                style={{ width: `${status.target_dual_rated ? Math.min(100, Math.round((status.dual_rated / status.target_dual_rated) * 100)) : 0}%` }}
              />
            </div>
          </div>
        </Card>
      )}

      <Card>
        <CardHeader
          title="Rating queue"
          subtitle="Pass A and Pass B should come from different raters for independence"
          icon={ClipboardList}
          action={
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setPage(1);
              }}
              aria-label="Filter rating queue"
              className="cursor-pointer rounded-xl border border-line bg-inset px-3 py-1.5 text-xs text-ink outline-none"
            >
              <option value="all">All completed</option>
              <option value="unrated">Unrated</option>
              <option value="partial">Partially rated</option>
              <option value="dual">Dual rated</option>
            </select>
          }
        />

        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-ink-faint">
                <th className="pb-2 pr-4 font-bold">Session</th>
                <th className="pb-2 pr-4 font-bold">Candidate</th>
                <th className="pb-2 pr-4 font-bold">Role</th>
                <th className="pb-2 pr-4 font-bold">Score</th>
                <th className="pb-2 pr-4 font-bold">Pass A</th>
                <th className="pb-2 pr-4 font-bold">Pass B</th>
                <th className="pb-2 text-right font-bold">Action</th>
              </tr>
            </thead>
            <tbody>
              {loading && items.length === 0 ? (
                <TableSkeleton rows={6} cols={7} />
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={7}>
                    <EmptyState title="Nothing to rate" hint="Completed interviews appear here." icon={ClipboardList} />
                  </td>
                </tr>
              ) : (
                items.map((row) => (
                  <tr key={row.sessionId} className="border-t border-line/60 align-middle">
                    <td className="py-3 pr-4 font-mono text-xs text-ink-muted">{row.sessionId.slice(0, 8)}</td>
                    <td className="py-3 pr-4 text-xs font-semibold text-ink">{row.candidateName}</td>
                    <td className="max-w-[180px] truncate py-3 pr-4 text-xs text-ink-muted" title={row.jobTitle}>{row.jobTitle}</td>
                    <td className="py-3 pr-4 text-xs tabular-nums text-ink">{row.overallScore ?? '—'}</td>
                    <td className="py-3 pr-4">
                      <Pill tone={row.hasPassA ? 'emerald' : 'neutral'}>{row.hasPassA ? 'rated' : 'pending'}</Pill>
                      {row.raterA && <p className="mt-1 max-w-[140px] truncate text-[10px] text-ink-faint" title={row.raterA}>{row.raterA}</p>}
                    </td>
                    <td className="py-3 pr-4">
                      <Pill tone={row.hasPassB ? 'emerald' : 'neutral'}>{row.hasPassB ? 'rated' : 'pending'}</Pill>
                      {row.raterB && <p className="mt-1 max-w-[140px] truncate text-[10px] text-ink-faint" title={row.raterB}>{row.raterB}</p>}
                    </td>
                    <td className="py-3 text-right">
                      <GhostButton icon={ClipboardList} onClick={() => openRating(row)}>
                        Rate
                      </GhostButton>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {total > 0 && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line/60 pt-3 text-xs text-ink-muted">
            <p>
              Page <span className="font-semibold text-ink">{page}</span> of {totalPages} · {total} sessions
            </p>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page <= 1 || loading}
                className="cursor-pointer rounded-lg border border-line bg-surface-2 px-3 py-1.5 font-semibold text-ink hover:border-cyan-500/40 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={page >= totalPages || loading}
                className="cursor-pointer rounded-lg border border-line bg-surface-2 px-3 py-1.5 font-semibold text-ink hover:border-cyan-500/40 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </Card>

      {active && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget && !saving) setActive(null);
          }}
        >
          <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl">
            <div className="flex items-start justify-between border-b border-line p-5">
              <div>
                <h3 className="font-bold text-ink">Rate transcript</h3>
                <p className="text-[11px] text-ink-muted">
                  {active.candidateName} · {active.jobTitle} · {active.sessionId.slice(0, 8)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActive(null)}
                disabled={saving}
                aria-label="Close rating dialog"
                className="rounded-lg border border-line p-1.5 text-ink-muted hover:bg-surface-2 hover:text-ink"
              >
                ×
              </button>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {renderPassInputs('Pass A', formA, setFormA)}
              {renderPassInputs('Pass B', formB, setFormB)}
              <div>
                <label className="mb-1 block text-[11px] text-ink-muted">Notes (optional, shared)</label>
                <textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full rounded-xl border border-line bg-inset px-3 py-2 text-xs text-ink outline-none focus:border-cyan-500"
                  placeholder="Why these scores? Evidence from the transcript…"
                />
              </div>
              <p className="text-[10px] text-ink-faint">
                Scores are 0–10 per dimension. Leave a pass empty to skip it. Existing passes are overwritten only when re-submitted.
              </p>
            </div>

            <div className="flex justify-end gap-2 border-t border-line p-4">
              <Button variant="ghost" onClick={() => setActive(null)} disabled={saving}>
                Cancel
              </Button>
              <Button onClick={() => void submitRating()} isLoading={saving}>
                Save rating
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
