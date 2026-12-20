'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Check, Inbox, Play, X } from 'lucide-react';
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
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, saFetch } from '@/lib/super-admin';

type ApprovalDecision = {
  by: string;
  by_email?: string;
  decision: string;
  note?: string;
  at: string;
};

type ApprovalRequest = {
  id: string;
  action: string;
  method: string;
  path: string;
  query?: string;
  payload?: Record<string, unknown>;
  summary?: string;
  reason?: string | null;
  status: string;
  requested_by: string;
  requested_by_email?: string;
  requested_by_name?: string;
  requested_at?: string;
  expires_at?: string;
  isExpired?: boolean;
  decided_at?: string;
  consumed_at?: string;
  decisions?: ApprovalDecision[];
};

const STATUS_TONE: Record<string, 'amber' | 'emerald' | 'rose' | 'neutral'> = {
  pending: 'amber',
  approved: 'emerald',
  rejected: 'rose',
  consumed: 'neutral',
};

const FILTERS = ['pending', 'approved', 'rejected', 'consumed', 'all'] as const;

export default function SuperAdminApprovalsPage() {
  const { toast } = useSuperAdmin();
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [currentUserId, setCurrentUserId] = useState('');
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>('pending');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<{
        success: boolean;
        approvals?: ApprovalRequest[];
        pendingCount?: number;
        currentUser?: { id?: string };
      }>(`/api/super-admin/approvals?status=${filter}`);
      setApprovals(Array.isArray(body.approvals) ? body.approvals : []);
      setPendingCount(Number(body.pendingCount) || 0);
      setCurrentUserId(String(body.currentUser?.id || ''));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load approvals.');
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  const decide = async (req: ApprovalRequest, decision: 'approve' | 'reject') => {
    const note = window.prompt(
      decision === 'approve' ? 'Approval note (optional):' : 'Why are you rejecting this request?',
      ''
    );
    if (note === null) return;
    setBusyId(req.id);
    try {
      const res = await saFetch<{ success: boolean; message?: string }>(
        `/api/super-admin/approvals/${req.id}/decision`,
        { method: 'POST', body: JSON.stringify({ decision, note }) }
      );
      toast(res.message || `Request ${decision}d.`, 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to record the decision.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const execute = async (req: ApprovalRequest) => {
    if (!window.confirm(`Execute approved action?\n\n${req.method} ${req.path}\n${req.summary || ''}`)) return;
    setBusyId(req.id);
    try {
      const url = req.path + (req.query ? `?${req.query}` : '');
      const res = await saFetch<{ success?: boolean; message?: string }>(url, {
        method: req.method,
        body: req.method === 'GET' ? undefined : JSON.stringify(req.payload || {}),
        headers: { 'X-Approval-Id': req.id },
      });
      toast(res.message || 'Approved action executed.', 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Execution failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const pendingMine = useMemo(
    () => approvals.filter((a) => a.status === 'pending' && a.requested_by === currentUserId).length,
    [approvals, currentUserId]
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Approvals (Maker-Checker)"
        description="High-risk actions need a second Super Admin. Requesting creates a pending approval; a different admin approves it, then the approved action can be executed exactly as requested."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      <div className="flex flex-wrap items-center gap-2">
        {FILTERS.map((status) => (
          <button
            key={status}
            type="button"
            onClick={() => setFilter(status)}
            className={`rounded-xl border px-3 py-1.5 text-[11px] font-semibold capitalize transition ${
              filter === status
                ? 'border-cyan-500/50 bg-cyan-500/15 text-accent-cyan'
                : 'border-line bg-surface-2 text-ink-muted hover:text-ink'
            }`}
          >
            {status}
            {status === 'pending' && pendingCount > 0 && (
              <span className="ml-1.5 rounded-full bg-amber-500/20 px-1.5 text-[10px] text-accent-amber">{pendingCount}</span>
            )}
          </button>
        ))}
      </div>

      <Card>
        <CardHeader
          title="Approval queue"
          subtitle={
            pendingMine > 0
              ? `${pendingMine} of your request(s) await another admin`
              : 'Requests you create need a different Super Admin to approve them'
          }
          icon={Inbox}
        />

        {loading && approvals.length === 0 ? (
          <TableSkeleton rows={5} cols={5} />
        ) : approvals.length === 0 ? (
          <EmptyState title="Nothing here" hint={`No ${filter === 'all' ? '' : filter} approval requests.`} icon={Inbox} />
        ) : (
          <div className="mt-4 space-y-3">
            {approvals.map((req) => {
              const isMine = req.requested_by === currentUserId;
              return (
                <div key={req.id} className="rounded-2xl border border-line bg-surface-2 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[11px] text-ink-faint">{req.id}</span>
                        <Pill tone={STATUS_TONE[req.status] || 'neutral'}>{req.status}</Pill>
                        {req.isExpired && req.status !== 'consumed' && <Pill tone="rose">expired</Pill>}
                        <span className="rounded bg-inset px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">{req.method}</span>
                      </div>
                      <p className="mt-1 text-sm font-bold text-ink">{req.summary || req.action}</p>
                      <p className="mt-0.5 break-all font-mono text-[10px] text-ink-faint">
                        {req.path}{req.query ? `?${req.query}` : ''}
                      </p>
                      <p className="mt-1 text-[11px] text-ink-muted">
                        Requested by <b className="text-ink">{req.requested_by_name || req.requested_by_email || req.requested_by}</b>
                        {' · '}{formatDateTime(req.requested_at) || '—'}
                        {req.expires_at ? ` · expires ${formatDateTime(req.expires_at)}` : ''}
                      </p>
                      {(req.decisions?.length ?? 0) > 0 && (
                        <div className="mt-2 space-y-1">
                          {req.decisions!.map((d, i) => (
                            <p key={i} className="text-[11px] text-ink-muted">
                              <b className={d.decision === 'approve' ? 'text-accent-emerald' : 'text-accent-rose'}>
                                {d.decision === 'approve' ? 'Approved' : 'Rejected'}
                              </b>{' '}
                              by {d.by_email || d.by} · {formatDateTime(d.at)}
                              {d.note ? ` — ${d.note}` : ''}
                            </p>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      {req.status === 'pending' && !req.isExpired && !isMine && (
                        <>
                          <GhostButton
                            icon={Check}
                            disabled={busyId === req.id}
                            onClick={() => void decide(req, 'approve')}
                            className="border-emerald-500/30 text-accent-emerald hover:bg-emerald-500/10"
                          >
                            Approve
                          </GhostButton>
                          <GhostButton
                            icon={X}
                            disabled={busyId === req.id}
                            onClick={() => void decide(req, 'reject')}
                            className="border-rose-500/30 text-accent-rose hover:bg-rose-500/10"
                          >
                            Reject
                          </GhostButton>
                        </>
                      )}
                      {req.status === 'pending' && isMine && (
                        <span className="text-[11px] text-accent-amber">Waiting for another admin…</span>
                      )}
                      {req.status === 'approved' && !req.isExpired && (
                        <GhostButton
                          icon={Play}
                          disabled={busyId === req.id}
                          onClick={() => void execute(req)}
                          className="border-cyan-500/30 text-accent-cyan hover:bg-cyan-500/10"
                        >
                          Execute
                        </GhostButton>
                      )}
                      {req.status === 'consumed' && (
                        <span className="text-[11px] text-ink-faint">Executed {formatDateTime(req.consumed_at) || ''}</span>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
