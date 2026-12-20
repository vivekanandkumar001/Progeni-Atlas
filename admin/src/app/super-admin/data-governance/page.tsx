'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Database, FileLock2, ScrollText, ShieldCheck, Trash2 } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  GhostButton,
  PageHeader,
  Pill,
  RefreshButton,
  StatCard,
  StatSkeleton,
} from '@/components/super-admin/ui';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, formatNumber, saFetch, type DataGovernance } from '@/lib/super-admin';

type DeletionRequest = {
  id?: string;
  _id?: string;
  candidate_email?: string;
  email?: string;
  user_id?: string;
  status?: string;
  created_at?: string;
};

const OBJECT_ICON: Record<string, typeof Database> = {
  resumes: FileLock2,
  scorecards: ScrollText,
  interviews: Database,
  audit_events: ShieldCheck,
};

export default function SuperAdminDataGovernancePage() {
  const { toast } = useSuperAdmin();
  const [data, setData] = useState<DataGovernance | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [requests, setRequests] = useState<DeletionRequest[]>([]);
  const [requestsError, setRequestsError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [retentionRunning, setRetentionRunning] = useState(false);
  const [retentionReport, setRetentionReport] = useState<Record<string, unknown> | null>(null);

  const loadRequests = useCallback(async () => {
    setRequestsError(null);
    try {
      const body = await saFetch<{ success: boolean; requests?: DeletionRequest[] }>(
        '/api/super-admin/data-deletion-requests'
      );
      setRequests(Array.isArray(body.requests) ? body.requests : []);
    } catch (e) {
      setRequestsError(e instanceof Error ? e.message : 'Unable to load deletion requests.');
    }
  }, []);

  const runRetention = async (dryRun: boolean) => {
    if (!dryRun && !window.confirm('Apply retention policies now? This can delete/redact data permanently.')) return;
    setRetentionRunning(true);
    try {
      const body = await saFetch<{ success: boolean; report?: Record<string, unknown> }>(
        '/api/super-admin/data-governance/retention/run',
        { method: 'POST', body: JSON.stringify({ dry_run: dryRun }) }
      );
      setRetentionReport(body.report || {});
      toast(dryRun ? 'Retention dry-run complete.' : 'Retention policies applied.', 'success');
      if (!dryRun) await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Retention run failed.', 'error');
    } finally {
      setRetentionRunning(false);
    }
  };

  const fulfillRequest = async (req: DeletionRequest) => {
    const id = req.id || req._id;
    if (!id) return;
    const who = req.candidate_email || req.email || req.user_id || id;
    if (!window.confirm(`Fulfill deletion request for ${who}? This redacts PII and purges related data.`)) return;
    setBusyId(id);
    try {
      await saFetch(`/api/super-admin/data-deletion-requests/${id}/fulfill`, { method: 'POST' });
      toast('Deletion request fulfilled.', 'success');
      await Promise.all([load(), loadRequests()]);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to fulfill deletion request.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<DataGovernance & { success: boolean }>('/api/super-admin/data-governance');
      setData(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load data governance summary.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadRequests();
  }, [loadRequests]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Data Governance"
        description="Retention posture and sensitive-data inventory. Only aggregate counts are returned — never resumes, transcripts, recordings or PII."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {loading && !data ? (
          <>
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
          </>
        ) : (
          (data?.objects || []).map((o) => {
            const Icon = OBJECT_ICON[o.key] || Database;
            return <StatCard key={o.key} label={o.label} value={formatNumber(o.count)} icon={Icon} tone="cyan" />;
          })
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Retention & access policy" subtitle="What happens to sensitive data" icon={FileLock2} />
          <div className="mt-4 space-y-3">
            {(data?.retention || []).length === 0 ? (
              <EmptyState title="No policy data" icon={FileLock2} />
            ) : (
              data!.retention.map((r) => (
                <div key={r.key} className="rounded-xl bg-surface-2 p-3">
                  <p className="text-xs font-bold text-ink">{r.label}</p>
                  <p className="mt-1 text-[11px] leading-5 text-ink-muted">{r.policy}</p>
                </div>
              ))
            )}
          </div>
          {data?.deletionNote && (
            <div className="mt-4 rounded-xl bg-amber-500/5 p-3 text-[11px] text-accent-amber">
              {data.deletionNote}
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="Guardrails" subtitle="Non-negotiable controls" icon={ShieldCheck} />
          <ul className="mt-4 space-y-2 text-xs text-ink-muted">
            <li>• Organization data export requires explicit authorization and is audited.</li>
            <li>• Candidate recordings are reason-gated and access-audited.</li>
            <li>• Deletion runs as a privacy workflow, never a raw console delete.</li>
            <li>• This surface exposes counts only, so it cannot become an exfiltration path.</li>
          </ul>
          <div className="mt-4 flex flex-wrap gap-2">
            <Pill tone="emerald">Counts only</Pill>
            <Pill tone="amber">Reason-gated</Pill>
            <Pill tone="violet">Audited</Pill>
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Privacy operations" subtitle="Retention runs and candidate deletion requests" icon={Trash2} />
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <GhostButton onClick={() => void runRetention(true)} disabled={retentionRunning}>
            {retentionRunning ? 'Running…' : 'Retention dry run'}
          </GhostButton>
          <GhostButton
            onClick={() => void runRetention(false)}
            disabled={retentionRunning}
            className="border-rose-500/30 text-accent-rose hover:bg-rose-500/10"
          >
            Apply retention now
          </GhostButton>
        </div>
        {retentionReport && (
          <pre className="mt-3 max-h-56 overflow-auto rounded-xl bg-surface-2 p-3 text-[10px] text-ink-muted">
            {JSON.stringify(retentionReport, null, 2)}
          </pre>
        )}

        <div className="mt-5 border-t border-line pt-4">
          <div className="flex items-center justify-between">
            <p className="text-xs font-bold text-ink">Candidate deletion requests</p>
            <Pill tone="neutral">{requests.length} shown</Pill>
          </div>
          {requestsError && <ErrorBanner message={requestsError} />}
          {requests.length === 0 ? (
            <div className="mt-2">
              <EmptyState
                title="No deletion requests"
                hint="Candidate right-to-be-forgotten requests appear here."
                icon={Trash2}
              />
            </div>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-xs">
                <thead>
                  <tr className="text-[9px] uppercase tracking-wider text-ink-faint">
                    <th className="pb-2 pr-3">Request</th>
                    <th className="pb-2 pr-3">Candidate</th>
                    <th className="pb-2 pr-3">Status</th>
                    <th className="pb-2 pr-3">Created</th>
                    <th className="pb-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {requests.map((r) => {
                    const rid = r.id || r._id || '';
                    return (
                      <tr key={rid}>
                        <td className="max-w-[140px] truncate py-2 pr-3 font-mono text-ink-faint" title={rid}>{rid || '—'}</td>
                        <td className="py-2 pr-3 text-ink-muted">{r.candidate_email || r.email || r.user_id || '—'}</td>
                        <td className="py-2 pr-3"><Pill tone={r.status === 'fulfilled' ? 'emerald' : 'amber'}>{r.status || 'pending'}</Pill></td>
                        <td className="py-2 pr-3 text-ink-faint">{formatDateTime(r.created_at) || '—'}</td>
                        <td className="py-2 text-right">
                          <GhostButton
                            icon={Trash2}
                            disabled={busyId === rid || r.status === 'fulfilled'}
                            onClick={() => void fulfillRequest(r)}
                            className="border-rose-500/30 text-accent-rose hover:bg-rose-500/10"
                          >
                            {r.status === 'fulfilled' ? 'Done' : 'Fulfill'}
                          </GhostButton>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}