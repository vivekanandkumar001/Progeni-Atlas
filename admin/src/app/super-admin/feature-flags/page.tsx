'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Flag } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Pill,
  RefreshButton,
  TableSkeleton,
} from '@/components/super-admin/ui';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, saFetch } from '@/lib/super-admin';

type FeatureFlag = {
  key: string;
  enabled: boolean;
  default: boolean;
  description: string;
  updated_at?: string | null;
  updated_by?: string | null;
  is_default: boolean;
};

export default function SuperAdminFeatureFlagsPage() {
  const { toast } = useSuperAdmin();
  const [flags, setFlags] = useState<FeatureFlag[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<{ success: boolean; flags?: FeatureFlag[] }>('/api/super-admin/feature-flags');
      setFlags(Array.isArray(body.flags) ? body.flags : []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load feature flags.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggle = async (flag: FeatureFlag) => {
    const next = !flag.enabled;
    if (!window.confirm(`${next ? 'Enable' : 'Disable'} "${flag.key}"?\n\n${flag.description}`)) return;
    setBusyKey(flag.key);
    try {
      await saFetch(`/api/super-admin/feature-flags/${encodeURIComponent(flag.key)}`, {
        method: 'PUT',
        body: JSON.stringify({ enabled: next }),
      });
      toast(`${flag.key} ${next ? 'enabled' : 'disabled'}.`, 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not update the flag.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Feature Flags & Kill Switches"
        description="Runtime toggles for rollouts and incident kill switches. Flags are stored in MongoDB, cached for a few seconds and applied without a redeploy."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      <Card>
        <CardHeader title="Platform flags" subtitle="A missing override uses the safe code default" icon={Flag} />
        {loading ? (
          <div className="mt-4">
            <TableSkeleton rows={5} cols={3} />
          </div>
        ) : flags.length === 0 ? (
          <EmptyState title="No feature flags" icon={Flag} />
        ) : (
          <ul className="mt-4 divide-y divide-line">
            {flags.map((flag) => (
              <li key={flag.key} className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink">
                    <span className="font-mono">{flag.key}</span>
                    <Pill tone={flag.enabled ? 'emerald' : 'neutral'}>{flag.enabled ? 'on' : 'off'}</Pill>
                    {flag.is_default && <span className="text-[11px] font-normal text-ink-faint">default</span>}
                  </p>
                  <p className="mt-0.5 text-xs text-ink-muted">{flag.description}</p>
                  {flag.updated_at && (
                    <p className="mt-0.5 text-[11px] text-ink-faint">
                      Updated {formatDateTime(flag.updated_at)}
                      {flag.updated_by ? ` by ${flag.updated_by}` : ''}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => void toggle(flag)}
                  disabled={busyKey === flag.key}
                  className={`shrink-0 cursor-pointer rounded-xl border px-4 py-2 text-xs font-semibold transition-colors disabled:opacity-50 ${
                    flag.enabled
                      ? 'border-rose-500/30 bg-rose-500/10 text-accent-rose hover:bg-rose-500/20'
                      : 'border-emerald-500/30 bg-emerald-500/10 text-accent-emerald hover:bg-emerald-500/20'
                  }`}
                >
                  {busyKey === flag.key ? 'Saving…' : flag.enabled ? 'Disable' : 'Enable'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
