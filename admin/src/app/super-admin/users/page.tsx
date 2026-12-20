'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Brain, Coins, Eye, Gift, KeyRound, Mail, ShieldCheck, Trash2, UserCog, UserPlus, UserX, Users } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  GhostButton,
  PageHeader,
  Pill,
  RefreshButton,
  SearchInput,
  TableSkeleton,
} from '@/components/super-admin/ui';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, initialsOf, saFetch, type BillingAccount, type PlatformUser } from '@/lib/super-admin';

type UsersResponse = { success: boolean; users?: PlatformUser[] };

type CreditMode = 'grant' | 'recharge';

type CreditAccountSummary = Pick<
  BillingAccount,
  | 'id'
  | 'orgId'
  | 'userId'
  | 'accountName'
  | 'currency'
  | 'availableBalanceUsd'
  | 'availableBalanceFormatted'
  | 'paidCreditsUsd'
  | 'promotionalCreditsUsd'
  | 'consumedCreditsUsd'
  | 'status'
  | 'tier'
>;

const roleTone: Record<string, 'cyan' | 'violet' | 'emerald' | 'neutral'> = {
  super_admin: 'violet',
  recruiter: 'cyan',
  candidate: 'emerald',
};

type UserAptitudeAttempt = {
  sessionId: string | null;
  templateId: string | null;
  templateTitle: string;
  status: string;
  overallScore?: number | null;
  accuracyPercent?: number | null;
  percentile?: number | null;
  trustScore?: number | null;
  integrityVerdict?: string | null;
  startedAt?: string | null;
  completedAt?: string | null;
  durationMinutes?: number | null;
  terminatedReason?: string | null;
};

type UserAptitudeResponse = {  success: boolean;
  user?: { id: string; email?: string | null; name?: string | null; role?: string | null; status?: string | null };
  summary?: {
    attempts: number;
    completed: number;
    inProgress: number;
    terminated: number;
    bestScore: number | null;
    avgScore: number | null;
    avgAccuracy: number | null;
    avgTrust: number | null;
    bestPercentile: number | null;
  };
  sections?: { section: string; attempted: number; correct: number; accuracy: number }[];
  attempts?: UserAptitudeAttempt[];
};

type PermissionModule = { module: string; permissions: { key: string; label: string }[] };

type UserPermissionsResponse = {
  success: boolean;
  user?: { id: string; email?: string | null; role?: string };
  registry?: PermissionModule[];
  effective?: string[];
  grants?: string[];
  denies?: string[];
};

export default function SuperAdminUsersPage() {
  const { user: currentUser, toast } = useSuperAdmin();
  const [users, setUsers] = useState<PlatformUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [busyId, setBusyId] = useState<string | null>(null);

  // Credit console (Option 2: inline grant/recharge from the users directory)
  const [creditUser, setCreditUser] = useState<PlatformUser | null>(null);
  const [creditMode, setCreditMode] = useState<CreditMode>('grant');
  const [creditAccount, setCreditAccount] = useState<CreditAccountSummary | null>(null);
  const [creditLoading, setCreditLoading] = useState(false);
  const [creditAccountError, setCreditAccountError] = useState<string | null>(null);
  const [creditAmount, setCreditAmount] = useState('');
  const [creditReference, setCreditReference] = useState('');
  const [creditReason, setCreditReason] = useState('');
  const [creditSaving, setCreditSaving] = useState(false);

  // Per-user aptitude profile modal
  const [aptitudeUser, setAptitudeUser] = useState<PlatformUser | null>(null);
  const [aptitudeData, setAptitudeData] = useState<UserAptitudeResponse | null>(null);
  const [aptitudeLoading, setAptitudeLoading] = useState(false);
  const [aptitudeError, setAptitudeError] = useState<string | null>(null);

  // Create-user modal (the console never sets or reveals passwords: the new
  // account receives the standard password-reset OTP by email).
  const [createOpen, setCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState({ fullName: '', email: '', role: 'candidate', orgId: '' });
  const [creating, setCreating] = useState(false);

  // Per-user permission overrides (RBAC grants/denies)
  const [permUser, setPermUser] = useState<PlatformUser | null>(null);
  const [permData, setPermData] = useState<UserPermissionsResponse | null>(null);
  const [permLoading, setPermLoading] = useState(false);
  const [permError, setPermError] = useState<string | null>(null);
  const [permDraft, setPermDraft] = useState<Record<string, 'default' | 'grant' | 'deny'>>({});
  const [permSaving, setPermSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<UsersResponse>('/api/super-admin/users?limit=500');
      setUsers(Array.isArray(body.users) ? body.users : []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load users.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams(window.location.search);
      const role = params.get('role');
      if (role && ['candidate', 'recruiter', 'super_admin'].includes(role)) {
        setRoleFilter(role);
      }
    }
  }, []);

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    return users.filter((u) => {
      if (roleFilter !== 'all' && u.role !== roleFilter) return false;
      if (statusFilter !== 'all' && u.status !== statusFilter) return false;
      if (!term) return true;
      return (
        (u.email || '').toLowerCase().includes(term) ||
        (u.fullName || '').toLowerCase().includes(term) ||
        (u.organizationName || '').toLowerCase().includes(term)
      );
    });
  }, [users, search, roleFilter, statusFilter]);

  const mutate = async (target: PlatformUser, payload: { role?: string; status?: string }, label: string) => {
    setBusyId(target.id);
    try {
      // Status changes go through the dedicated /status endpoint; /role is
      // reserved for actual role changes (which the UI does not expose).
      const endpoint = payload.status
        ? `/api/super-admin/users/${target.id}/status`
        : `/api/super-admin/users/${target.id}/role`;
      await saFetch(endpoint, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
      toast(`${label} recorded and audited.`, 'success');
      await load();
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Update failed.';
      setError(message);
      toast(message, 'error');
    } finally {
      setBusyId(null);
    }
  };

  const toggleStatus = (target: PlatformUser) => {
    if (target.role === 'super_admin') {
      toast('The primary Super Admin account cannot be suspended.', 'error');
      return;
    }
    const suspended = target.status === 'suspended';
    const next = suspended ? 'active' : 'suspended';
    if (!window.confirm(`Set ${target.email} to ${next}?`)) return;
    void mutate(target, { status: next }, `Account ${next}`);
  };

  const handleCreateUser = async () => {
    if (!createForm.fullName.trim() || !createForm.email.trim()) {
      toast('Full name and email are required.', 'error');
      return;
    }
    setCreating(true);
    try {
      const res = await saFetch<{
        success: boolean;
        message: string;
        resetEmailSent?: boolean;
        resetEmailError?: string;
      }>('/api/super-admin/users', {
        method: 'POST',
        body: JSON.stringify({
          fullName: createForm.fullName.trim(),
          email: createForm.email.trim(),
          role: createForm.role,
          orgId: createForm.orgId.trim() || undefined,
        }),
      });
      toast(
        res.resetEmailSent === false
          ? `User created, but the reset email failed: ${res.resetEmailError || 'email not configured'}`
          : res.message || 'User created.',
        res.resetEmailSent === false ? 'error' : 'success'
      );
      setCreateOpen(false);
      setCreateForm({ fullName: '', email: '', role: 'candidate', orgId: '' });
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to create user.', 'error');
    } finally {
      setCreating(false);
    }
  };

  const sendPasswordReset = async (target: PlatformUser) => {
    if (!window.confirm(`Send a password reset code to ${target.email}?`)) return;
    setBusyId(target.id);
    try {
      const res = await saFetch<{ success: boolean; message?: string }>(
        `/api/super-admin/users/${target.id}/send-password-reset`,
        { method: 'POST' }
      );
      toast(res.message || 'Reset code sent.', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to send reset code.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const impersonate = async (target: PlatformUser) => {
    if (!window.confirm(`Open a read-only support view as ${target.email}?`)) return;
    setBusyId(target.id);
    try {
      const res = await saFetch<{ success: boolean; url: string; message?: string }>(
        `/api/super-admin/users/${target.id}/impersonate`,
        { method: 'POST' }
      );
      if (res.url) window.open(res.url, '_blank', 'noopener,noreferrer');
      toast(res.message || 'Impersonation link opened.', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to start impersonation.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const deleteUser = async (target: PlatformUser) => {
    if (!window.confirm(`Delete ${target.email}? The account is disabled and all sessions are revoked.`)) return;
    setBusyId(target.id);
    try {
      const res = await saFetch<{ success: boolean; message?: string }>(
        `/api/super-admin/users/${target.id}`,
        { method: 'DELETE' }
      );
      toast(res.message || 'User deleted.', 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to delete user.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const openPermissions = async (target: PlatformUser) => {
    setPermUser(target);
    setPermData(null);
    setPermError(null);
    setPermDraft({});
    setPermLoading(true);
    try {
      const res = await saFetch<UserPermissionsResponse>(`/api/super-admin/users/${target.id}/permissions`);
      setPermData(res);
      const draft: Record<string, 'default' | 'grant' | 'deny'> = {};
      for (const p of res.grants || []) draft[p] = 'grant';
      for (const p of res.denies || []) draft[p] = 'deny';
      setPermDraft(draft);
    } catch (e) {
      setPermError(e instanceof Error ? e.message : 'Unable to load permissions.');
    } finally {
      setPermLoading(false);
    }
  };

  const savePermissions = async () => {
    if (!permUser) return;
    const grants = Object.entries(permDraft).filter(([, v]) => v === 'grant').map(([k]) => k);
    const denies = Object.entries(permDraft).filter(([, v]) => v === 'deny').map(([k]) => k);
    setPermSaving(true);
    try {
      const res = await saFetch<{ success: boolean; message?: string }>(
        `/api/super-admin/users/${permUser.id}/permissions`,
        { method: 'PUT', body: JSON.stringify({ grants, denies }) }
      );
      toast(res.message || 'Permissions saved.', 'success');
      setPermUser(null);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to save permissions.', 'error');
    } finally {
      setPermSaving(false);
    }
  };

  // Resolve the billing account that belongs to the selected platform user.
  // Recruiter/candidate accounts are user-scoped, so we match on userId first
  // and fall back to the tenant account of the user's organization, auto-provisioning
  // if not yet linked.
  const loadCreditAccount = useCallback(async (target: PlatformUser) => {
    setCreditLoading(true);
    setCreditAccountError(null);
    setCreditAccount(null);
    try {
      const res = await saFetch<{
        success: boolean;
        accounts?: CreditAccountSummary[];
        account?: CreditAccountSummary;
      }>(`/api/super-admin/billing/accounts?user_id=${encodeURIComponent(target.id)}`);

      const accounts = Array.isArray(res.accounts) ? res.accounts : [];
      const match =
        res.account ||
        accounts.find((a) => a.userId && a.userId === target.id) ||
        (target.orgId ? accounts.find((a) => a.orgId && a.orgId === target.orgId) : undefined) ||
        accounts[0] ||
        null;

      setCreditAccount(match);
      if (!match) {
        setCreditAccountError(
          `No billing account could be resolved for ${target.fullName || target.email}.`
        );
      }
    } catch (e) {
      setCreditAccountError(e instanceof Error ? e.message : 'Unable to resolve the billing account.');
    } finally {
      setCreditLoading(false);
    }
  }, []);

  const openCreditConsole = (target: PlatformUser, mode: CreditMode = 'grant') => {
    setCreditUser(target);
    setCreditMode(mode);
    setCreditAmount('');
    setCreditReference('');
    setCreditReason('');
    setCreditAccountError(null);
    void loadCreditAccount(target);
  };

  const closeCreditConsole = () => {
    if (creditSaving) return;
    setCreditUser(null);
    setCreditAccount(null);
    setCreditAccountError(null);
  };

  const openAptitude = useCallback(async (target: PlatformUser) => {
    setAptitudeUser(target);
    setAptitudeData(null);
    setAptitudeError(null);
    setAptitudeLoading(true);
    try {
      const body = await saFetch<UserAptitudeResponse>(
        `/api/super-admin/users/${encodeURIComponent(target.id)}/aptitude`
      );
      setAptitudeData(body);
    } catch (e) {
      setAptitudeError(e instanceof Error ? e.message : 'Unable to load aptitude history.');
    } finally {
      setAptitudeLoading(false);
    }
  }, []);

  const closeAptitude = () => {
    setAptitudeUser(null);
    setAptitudeData(null);
    setAptitudeError(null);
  };

  const submitCredit = async () => {
    if (!creditUser || !creditAccount) return;
    const amountNum = parseFloat(creditAmount);
    if (!amountNum || amountNum <= 0) {
      toast('Enter a valid credit amount greater than zero.', 'error');
      return;
    }
    if (creditMode === 'recharge' && !creditReference.trim()) {
      toast('Payment reference / transaction ID is required for a paid recharge.', 'error');
      return;
    }
    if (creditReason.trim().length < 10) {
      toast('Reason must be at least 10 characters.', 'error');
      return;
    }

    setCreditSaving(true);
    try {
      const path =
        creditMode === 'recharge'
          ? `/api/super-admin/billing/accounts/${creditAccount.id}/recharge`
          : `/api/super-admin/billing/accounts/${creditAccount.id}/grant`;

      const res = await saFetch<{ success: boolean; message: string }>(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          amount: amountNum,
          ...(creditMode === 'recharge' ? { paymentReference: creditReference.trim() } : {}),
          notes: creditReason.trim(),
          idempotencyKey: `${creditMode === 'recharge' ? 'rech' : 'grant'}-${Date.now()}-${Math.random()
            .toString(36)
            .substring(2, 9)}`,
        }),
      });

      if (res.success) {
        toast(res.message || 'Credits updated successfully.', 'success');
        setCreditAmount('');
        setCreditReference('');
        setCreditReason('');
        await loadCreditAccount(creditUser);
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Failed to update credits.';
      toast(message, 'error');
    } finally {
      setCreditSaving(false);
    }
  };

  const counts = useMemo(() => {
    const byRole: Record<string, number> = {};
    for (const u of users) byRole[u.role] = (byRole[u.role] || 0) + 1;
    return byRole;
  }, [users]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Users & Accounts"
        description="Manage candidate, recruiter and admin accounts. Super Admin can never view or set a user's password — only secure self-service recovery is permitted."
        actions={
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={() => setCreateOpen(true)}>
              <UserPlus className="mr-1.5 h-3.5 w-3.5" />
              New user
            </Button>
            <RefreshButton onClick={load} loading={loading} />
          </div>
        }
      />

      {error && <ErrorBanner message={error} />}

      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <p className="text-xs text-ink-muted">Total accounts</p>
          <p className="mt-2 text-2xl font-black tabular-nums text-ink">{users.length}</p>
        </Card>
        <Card>
          <p className="text-xs text-ink-muted">Recruiters / Admins</p>
          <p className="mt-2 text-2xl font-black tabular-nums text-ink">
            {(counts.recruiter || 0) + (counts.admin || 0)}
          </p>
        </Card>
        <Card>
          <p className="text-xs text-ink-muted">Super Admins</p>
          <p className="mt-2 text-2xl font-black tabular-nums text-accent-violet">{counts.super_admin || 0}</p>
        </Card>
      </div>

      <Card>
        <CardHeader title="Account directory" subtitle="Account status and lifecycle oversight" icon={Users} />

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <SearchInput value={search} onChange={setSearch} placeholder="Search by name, email or organization…" className="min-w-[240px] flex-1" />
          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            aria-label="Filter by role"
            className="cursor-pointer rounded-xl border border-line bg-inset px-3 py-1.5 text-xs text-ink outline-none"
          >
            <option value="all">All roles</option>
            <option value="candidate">Candidate</option>
            <option value="recruiter">Recruiter</option>
            <option value="super_admin">Super Admin</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
            className="cursor-pointer rounded-xl border border-line bg-inset px-3 py-1.5 text-xs text-ink outline-none"
          >
            <option value="all">All statuses</option>
            <option value="active">Active</option>
            <option value="suspended">Suspended</option>
          </select>
        </div>

        <div className="mt-5 overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-ink-faint">
                <th className="pb-2 pr-4 font-bold">Account</th>
                <th className="pb-2 pr-4 font-bold">Organization</th>
                <th className="pb-2 pr-4 font-bold">Role</th>
                <th className="pb-2 pr-4 font-bold">Status</th>
                <th className="pb-2 pr-4 font-bold">Created</th>
                <th className="pb-2 text-right font-bold">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading && users.length === 0 ? (
                <TableSkeleton rows={8} cols={6} />
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={6}>
                    <EmptyState title="No accounts match" hint="Try a different search or filter." />
                  </td>
                </tr>
              ) : (
                filtered.map((u) => {
                  const isSuperAdminAccount = u.role === 'super_admin';
                  const self = currentUser?.id && currentUser.id === u.id;
                  const suspended = u.status === 'suspended';
                  return (
                    <tr key={u.id} className="border-t border-line/60 align-middle">
                      <td className="py-3 pr-4">
                        <div className="flex items-center gap-2.5">
                          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-cyan-400 to-indigo-500 text-[11px] font-black text-white">
                            {initialsOf(u.fullName || u.email)}
                          </span>
                          <div className="min-w-0">
                            <p className="truncate font-semibold text-ink">
                              {u.fullName || u.email.split('@')[0]}
                              {self && <span className="ml-2 text-[10px] font-bold uppercase text-accent-cyan">You</span>}
                            </p>
                            <p className="truncate text-[11px] text-ink-faint">{u.email}</p>
                          </div>
                        </div>
                      </td>
                      <td className="py-3 pr-4 text-ink-muted">{u.organizationName || '—'}</td>
                      <td className="py-3 pr-4">
                        {isSuperAdminAccount ? (
                          <Pill tone="violet">
                            <ShieldCheck className="mr-1 inline-block h-3.5 w-3.5" />
                            Super Admin (Owner)
                          </Pill>
                        ) : (
                          <Pill tone={roleTone[u.role] || 'neutral'}>{u.role.replace(/_/g, ' ')}</Pill>
                        )}
                      </td>
                      <td className="py-3 pr-4">
                        <Pill tone={suspended ? 'rose' : 'emerald'}>
                          <span className={`h-1.5 w-1.5 rounded-full ${suspended ? 'bg-rose-500' : 'bg-emerald-500'}`} />
                          {u.status || 'unknown'}
                        </Pill>
                      </td>
                      <td className="py-3 pr-4 text-xs text-ink-faint">{formatDateTime(u.createdAt)}</td>
                      <td className="py-3">
                        <div className="flex items-center justify-end gap-2">
                          {isSuperAdminAccount ? (
                            <>
                              <span className="inline-flex items-center gap-1.5 rounded-lg border border-violet-500/30 bg-violet-500/10 px-3 py-1.5 text-xs font-semibold text-accent-violet">
                                <ShieldCheck className="h-3.5 w-3.5" />
                                Protected Account
                              </span>
                              {!self && (
                                <GhostButton
                                  icon={UserCog}
                                  disabled={busyId === u.id}
                                  onClick={() => void openPermissions(u)}
                                  className="border-violet-500/30 text-accent-violet hover:bg-violet-500/10"
                                >
                                  Permissions
                                </GhostButton>
                              )}
                            </>
                          ) : (
                            <>
                              <GhostButton
                                icon={Brain}
                                disabled={busyId === u.id}
                                onClick={() => void openAptitude(u)}
                                className="border-violet-500/30 text-accent-violet hover:bg-violet-500/10"
                              >
                                Aptitude
                              </GhostButton>
                              <GhostButton
                                icon={Coins}
                                disabled={busyId === u.id}
                                onClick={() => openCreditConsole(u, 'grant')}
                                className="border-cyan-500/30 text-accent-cyan hover:bg-cyan-500/10"
                              >
                                Credits
                              </GhostButton>
                              <GhostButton
                                icon={suspended ? ShieldCheck : UserX}
                                disabled={self || busyId === u.id}
                                onClick={() => toggleStatus(u)}
                                className={suspended
                                  ? 'border-emerald-500/30 text-accent-emerald hover:bg-emerald-500/10'
                                  : 'border-rose-500/30 text-accent-rose hover:bg-rose-500/10'}
                              >
                                {suspended ? 'Activate' : 'Suspend'}
                              </GhostButton>
                              <GhostButton
                                icon={Mail}
                                disabled={busyId === u.id}
                                onClick={() => void sendPasswordReset(u)}
                                className="border-amber-500/30 text-accent-amber hover:bg-amber-500/10"
                              >
                                Reset email
                              </GhostButton>
                              <GhostButton
                                icon={Trash2}
                                disabled={self || busyId === u.id}
                                onClick={() => void deleteUser(u)}
                                className="border-rose-500/30 text-accent-rose hover:bg-rose-500/10"
                              >
                                Delete
                              </GhostButton>
                              <GhostButton
                                icon={UserCog}
                                disabled={self || busyId === u.id}
                                onClick={() => void openPermissions(u)}
                                className="border-violet-500/30 text-accent-violet hover:bg-violet-500/10"
                              >
                                Permissions
                              </GhostButton>
                              <GhostButton
                                icon={Eye}
                                disabled={busyId === u.id}
                                onClick={() => void impersonate(u)}
                                className="border-cyan-500/30 text-accent-cyan hover:bg-cyan-500/10"
                              >
                                Impersonate
                              </GhostButton>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader title="Password policy" subtitle="Enforced platform-wide" icon={KeyRound} />
          <ul className="mt-4 space-y-2 text-xs text-ink-muted">
            <li>• Super Admin cannot read or manually assign passwords.</li>
            <li>• Only secure, self-service recovery flows (OTP / email) reset credentials.</li>
            <li>• Password hashes are never exposed through any admin endpoint.</li>
          </ul>
        </Card>
        <Card>
          <CardHeader title="Account safeguards" subtitle="Enforced platform-wide" icon={UserCog} />
          <ul className="mt-4 space-y-2 text-xs text-ink-muted">
            <li>• You cannot suspend your own account — self-lockout is blocked server-side.</li>
            <li>• Primary Super Admin account is permanently protected and immutable.</li>
            <li>• Every action records actor, target, timestamp, and audit trail.</li>
          </ul>
        </Card>
      </div>

      {/* CREDIT CONSOLE — inline grant / paid recharge for any user */}
      {creditUser && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeCreditConsole();
          }}
        >
          <div className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                {creditMode === 'recharge' ? (
                  <Coins className="h-5 w-5 text-accent-emerald" />
                ) : (
                  <Gift className="h-5 w-5 text-accent-violet" />
                )}
                <div>
                  <h3 className="font-bold text-ink">Add credits</h3>
                  <p className="text-[11px] text-ink-muted">
                    {creditUser.fullName || creditUser.email}
                    {creditUser.organizationName ? ` · ${creditUser.organizationName}` : ''}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={closeCreditConsole}
                className="rounded-lg border border-line p-1.5 text-ink-muted hover:bg-surface-2 hover:text-ink"
                aria-label="Close credit console"
              >
                ×
              </button>
            </div>

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={() => setCreditMode('grant')}
                className={`flex-1 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                  creditMode === 'grant'
                    ? 'border-violet-500/40 bg-violet-500/15 text-accent-violet'
                    : 'border-line bg-surface-2 text-ink-muted hover:text-ink'
                }`}
              >
                Grant promotional credits
              </button>
              <button
                type="button"
                onClick={() => setCreditMode('recharge')}
                className={`flex-1 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                  creditMode === 'recharge'
                    ? 'border-emerald-500/40 bg-emerald-500/15 text-accent-emerald'
                    : 'border-line bg-surface-2 text-ink-muted hover:text-ink'
                }`}
              >
                Record paid recharge
              </button>
            </div>

            {creditLoading ? (
              <p className="mt-5 text-xs text-ink-muted">Resolving billing account…</p>
            ) : creditAccountError ? (
              <div className="mt-5 space-y-3">
                <ErrorBanner message={creditAccountError} />
                {creditUser && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void loadCreditAccount(creditUser)}
                  >
                    Provision &amp; Retry
                  </Button>
                )}
              </div>
            ) : creditAccount ? (
              <>
                <div className="mt-5 grid gap-3 rounded-xl bg-surface-2 p-3 text-xs sm:grid-cols-2">
                  <div>
                    <p className="text-ink-faint">Account</p>
                    <p className="font-semibold text-ink">
                      {creditAccount.accountName || creditAccount.id}
                    </p>
                  </div>
                  <div>
                    <p className="text-ink-faint">Scope</p>
                    <p className="font-semibold text-ink">
                      {creditAccount.orgId ? creditAccount.tier || 'Organization' : 'User account'}
                    </p>
                  </div>
                  <div>
                    <p className="text-ink-faint">Available balance</p>
                    <p className="font-semibold text-ink">
                      {creditAccount.availableBalanceFormatted ||
                        `₹${(creditAccount.availableBalanceUsd ?? 0).toFixed(2)}`}
                    </p>
                  </div>
                  <div>
                    <p className="text-ink-faint">Paid / Promo</p>
                    <p className="font-semibold text-ink">
                      ₹{(creditAccount.paidCreditsUsd ?? 0).toFixed(2)} / ₹
                      {(creditAccount.promotionalCreditsUsd ?? 0).toFixed(2)}
                    </p>
                  </div>
                </div>

                <div className="mt-4 space-y-3 text-xs">
                  <div>
                    <label className="mb-1 block text-ink-muted">
                      Credit amount (₹ INR) *
                    </label>
                    <Input
                      type="number"
                      value={creditAmount}
                      onChange={(e) => setCreditAmount(e.target.value)}
                      placeholder="500.00"
                    />
                  </div>
                  {creditMode === 'recharge' && (
                    <div>
                      <label className="mb-1 block text-ink-muted">
                        Payment reference (transaction ID / wire ref) *
                      </label>
                      <Input
                        value={creditReference}
                        onChange={(e) => setCreditReference(e.target.value)}
                        placeholder="pi_3MtwBwLkdIwHu7ix28a3tqZ0"
                      />
                    </div>
                  )}
                  <div>
                    <label className="mb-1 block text-ink-muted">
                      Reason (min 10 characters) *
                    </label>
                    <textarea
                      rows={3}
                      value={creditReason}
                      onChange={(e) => setCreditReason(e.target.value)}
                      placeholder={
                        creditMode === 'recharge'
                          ? 'Enterprise monthly credit package recharge approved via verified bank wire…'
                          : 'Pilot evaluation credits granted by Super Admin…'
                      }
                      className="w-full rounded-xl border border-line bg-inset px-3 py-2 text-ink outline-none focus:border-cyan-500"
                    />
                  </div>
                </div>

                <div className="mt-5 flex justify-end gap-2">
                  <Button variant="ghost" onClick={closeCreditConsole} disabled={creditSaving}>
                    Cancel
                  </Button>
                  <Button onClick={() => void submitCredit()} isLoading={creditSaving}>
                    {creditMode === 'recharge' ? 'Confirm recharge' : 'Grant credits'}
                  </Button>
                </div>
              </>
            ) : null}
          </div>
        </div>
      )}

      {/* Aptitude profile — per-user attempts, aggregates and section accuracy */}
      {aptitudeUser && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeAptitude();
          }}
        >
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl">
            <div className="flex items-start justify-between border-b border-line p-5">
              <div className="flex items-center gap-2">
                <Brain className="h-5 w-5 text-accent-violet" />
                <div>
                  <h3 className="font-bold text-ink">Aptitude profile</h3>
                  <p className="text-[11px] text-ink-muted">
                    {aptitudeUser.fullName || aptitudeUser.email}
                    {aptitudeUser.organizationName ? ` · ${aptitudeUser.organizationName}` : ''}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={closeAptitude}
                aria-label="Close aptitude profile"
                className="rounded-lg border border-line p-1.5 text-ink-muted hover:bg-surface-2 hover:text-ink"
              >
                ×
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {aptitudeLoading ? (
                <p className="text-xs text-ink-muted">Loading aptitude history…</p>
              ) : aptitudeError ? (
                <ErrorBanner message={aptitudeError} />
              ) : aptitudeData ? (
                <div className="space-y-5">
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                    {[
                      { label: 'Attempts', value: aptitudeData.summary?.attempts ?? 0, sub: `${aptitudeData.summary?.completed ?? 0} completed` },
                      { label: 'Best score', value: aptitudeData.summary?.bestScore != null ? `${aptitudeData.summary.bestScore}%` : '—', sub: `avg ${aptitudeData.summary?.avgScore ?? '—'}%` },
                      { label: 'Best percentile', value: aptitudeData.summary?.bestPercentile != null ? `${aptitudeData.summary.bestPercentile}th` : '—', sub: 'norm pool' },
                      { label: 'Avg accuracy', value: aptitudeData.summary?.avgAccuracy != null ? `${aptitudeData.summary.avgAccuracy}%` : '—', sub: 'correct / attempted' },
                      { label: 'Avg trust', value: aptitudeData.summary?.avgTrust != null ? `${aptitudeData.summary.avgTrust}/100` : '—', sub: 'integrity' },
                      { label: 'Terminated', value: aptitudeData.summary?.terminated ?? 0, sub: `${aptitudeData.summary?.inProgress ?? 0} in progress` },
                    ].map((tile) => (
                      <div key={tile.label} className="rounded-xl bg-surface-2 p-3 text-center">
                        <p className="text-[10px] uppercase text-ink-faint">{tile.label}</p>
                        <p className="mt-0.5 text-lg font-black tabular-nums text-ink">{tile.value}</p>
                        <p className="text-[9px] text-ink-faint">{tile.sub}</p>
                      </div>
                    ))}
                  </div>

                  {(aptitudeData.sections?.length ?? 0) > 0 && (
                    <div>
                      <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Section accuracy (pooled)</p>
                      <div className="mt-2 space-y-2">
                        {(aptitudeData.sections ?? []).map((section) => (
                          <div key={section.section}>
                            <div className="flex items-baseline justify-between text-[10px]">
                              <span className="font-semibold text-ink-muted">{section.section}</span>
                              <span className="tabular-nums text-ink-faint">
                                {section.correct}/{section.attempted} · {section.accuracy}%
                              </span>
                            </div>
                            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-inset">
                              <div
                                className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-indigo-500"
                                style={{ width: `${Math.min(100, section.accuracy)}%` }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Attempt history</p>
                    {(aptitudeData.attempts?.length ?? 0) === 0 ? (
                      <EmptyState
                        title="No aptitude attempts"
                        hint="This user has not attempted any aptitude test yet."
                        icon={Brain}
                      />
                    ) : (
                      <div className="mt-2 overflow-x-auto">
                        <table className="w-full min-w-[620px] text-left text-xs">
                          <thead>
                            <tr className="border-b border-line text-[9px] uppercase tracking-wider text-ink-faint">
                              <th className="pb-2 pr-3">Date</th>
                              <th className="pb-2 pr-3">Track</th>
                              <th className="pb-2 pr-3">Status</th>
                              <th className="pb-2 pr-3">Score</th>
                              <th className="pb-2 pr-3">Accuracy</th>
                              <th className="pb-2 pr-3">Trust</th>
                              <th className="pb-2">Report</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line/60">
                            {(aptitudeData.attempts ?? []).map((attempt) => (
                              <tr key={attempt.sessionId ?? `${attempt.startedAt}-${attempt.templateTitle}`}>
                                <td className="py-2 pr-3 text-ink-faint">{formatDateTime(attempt.startedAt) || '—'}</td>
                                <td className="max-w-[160px] truncate py-2 pr-3 text-ink-muted" title={attempt.templateTitle}>
                                  {attempt.templateTitle}
                                </td>
                                <td className="py-2 pr-3">
                                  <Pill tone={attempt.status === 'completed' ? 'emerald' : attempt.status === 'terminated' ? 'rose' : 'cyan'}>
                                    {attempt.status.replace(/_/g, ' ')}
                                  </Pill>
                                </td>
                                <td className="py-2 pr-3 tabular-nums font-semibold text-ink">
                                  {attempt.overallScore != null ? `${attempt.overallScore}%` : '—'}
                                </td>
                                <td className="py-2 pr-3 tabular-nums text-ink-muted">
                                  {attempt.accuracyPercent != null ? `${attempt.accuracyPercent}%` : '—'}
                                </td>
                                <td className="py-2 pr-3 tabular-nums text-ink-muted">{attempt.trustScore ?? '—'}</td>
                                <td className="py-2">
                                  {attempt.status === 'completed' && attempt.sessionId ? (
                                    <a
                                      href={`/candidate/aptitude/test/${attempt.sessionId}/report`}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="font-semibold text-accent-cyan hover:underline"
                                    >
                                      View
                                    </a>
                                  ) : (
                                    <span className="text-ink-faint">—</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      )}

      {/* CREATE USER — account is provisioned without a password; the owner
          receives the standard password-reset OTP by email. */}
      {createOpen && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget && !creating) setCreateOpen(false);
          }}
        >
          <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <UserPlus className="h-5 w-5 text-accent-cyan" />
                <div>
                  <h3 className="font-bold text-ink">New user</h3>
                  <p className="text-[11px] text-ink-muted">No password is set or shown here.</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                disabled={creating}
                aria-label="Close new user dialog"
                className="rounded-lg border border-line p-1.5 text-ink-muted hover:bg-surface-2 hover:text-ink"
              >
                ×
              </button>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-ink-muted">Full name *</label>
                <Input
                  value={createForm.fullName}
                  onChange={(e) => setCreateForm((f) => ({ ...f, fullName: e.target.value }))}
                  placeholder="Aarav Sharma"
                />
              </div>
              <div>
                <label className="mb-1 block text-ink-muted">Email *</label>
                <Input
                  type="email"
                  value={createForm.email}
                  onChange={(e) => setCreateForm((f) => ({ ...f, email: e.target.value }))}
                  placeholder="aarav@company.com"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-ink-muted">Role</label>
                  <select
                    value={createForm.role}
                    onChange={(e) => setCreateForm((f) => ({ ...f, role: e.target.value }))}
                    className="w-full cursor-pointer rounded-xl border border-line bg-inset px-3 py-2 text-xs text-ink outline-none"
                  >
                    {['candidate', 'recruiter', 'org_admin', 'hr', 'admin', 'super_admin'].map((r) => (
                      <option key={r} value={r}>
                        {r.replace(/_/g, ' ')}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-ink-muted">Organization ID</label>
                  <Input
                    value={createForm.orgId}
                    onChange={(e) => setCreateForm((f) => ({ ...f, orgId: e.target.value }))}
                    placeholder="optional"
                  />
                </div>
              </div>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setCreateOpen(false)} disabled={creating}>
                Cancel
              </Button>
              <Button onClick={() => void handleCreateUser()} isLoading={creating}>
                Create user
              </Button>
            </div>
          </div>
        </div>
      )}
      {/* PERMISSION OVERRIDES — grants/denies on top of the role defaults */}
      {permUser && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget && !permSaving) setPermUser(null);
          }}
        >
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl">
            <div className="flex items-start justify-between border-b border-line p-5">
              <div className="flex items-center gap-2">
                <UserCog className="h-5 w-5 text-accent-violet" />
                <div>
                  <h3 className="font-bold text-ink">Permission overrides</h3>
                  <p className="text-[11px] text-ink-muted">
                    {permUser.fullName || permUser.email}
                    {permData?.user?.role ? ` · ${permData.user.role}` : ''}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPermUser(null)}
                disabled={permSaving}
                aria-label="Close permission overrides"
                className="rounded-lg border border-line p-1.5 text-ink-muted hover:bg-surface-2 hover:text-ink"
              >
                ×
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {permLoading ? (
                <p className="text-xs text-ink-muted">Loading permission registry…</p>
              ) : permError ? (
                <ErrorBanner message={permError} />
              ) : permData ? (
                <div className="space-y-5">
                  <p className="text-[11px] text-ink-muted">
                    {permData.effective?.length ?? 0} effective permissions. Overrides apply on top of role defaults
                    (Grant adds, Deny removes). Default = inherit from role.
                  </p>
                  {(permData.registry ?? []).map((mod) => (
                    <div key={mod.module}>
                      <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">{mod.module}</p>
                      <div className="mt-2 space-y-1.5">
                        {mod.permissions.map((p) => (
                          <div key={p.key} className="flex items-center justify-between gap-3 rounded-xl bg-surface-2 px-3 py-2 text-xs">
                            <div className="min-w-0">
                              <p className="truncate font-semibold text-ink-muted">{p.label}</p>
                              <p className="truncate font-mono text-[10px] text-ink-faint">{p.key}</p>
                            </div>
                            <select
                              value={permDraft[p.key] || 'default'}
                              onChange={(e) =>
                                setPermDraft((d) => ({ ...d, [p.key]: e.target.value as 'default' | 'grant' | 'deny' }))
                              }
                              aria-label={`Override for ${p.label}`}
                              className={`cursor-pointer rounded-lg border px-2 py-1 text-[11px] font-semibold outline-none ${
                                (permDraft[p.key] || 'default') === 'grant'
                                  ? 'border-emerald-500/40 bg-emerald-500/10 text-accent-emerald'
                                  : (permDraft[p.key] || 'default') === 'deny'
                                    ? 'border-rose-500/40 bg-rose-500/10 text-accent-rose'
                                    : 'border-line bg-inset text-ink-muted'
                              }`}
                            >
                              <option value="default">Default</option>
                              <option value="grant">Grant</option>
                              <option value="deny">Deny</option>
                            </select>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>

            <div className="flex justify-end gap-2 border-t border-line p-4">
              <Button variant="ghost" onClick={() => setPermUser(null)} disabled={permSaving}>
                Cancel
              </Button>
              <Button onClick={() => void savePermissions()} isLoading={permSaving} disabled={permLoading || !permData}>
                Save overrides
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}