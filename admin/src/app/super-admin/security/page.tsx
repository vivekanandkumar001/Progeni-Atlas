'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { KeyRound, Lock, ShieldCheck, ShieldOff } from 'lucide-react';
import {
  Card,
  CardHeader,
  ErrorBanner,
  GhostButton,
  PageHeader,
  Pill,
} from '@/components/super-admin/ui';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, saFetch } from '@/lib/super-admin';

type MfaStatus = {
  enabled: boolean;
  recoveryCodesRemaining: number;
  enrolledAt?: string | null;
  elevationMinutes?: number;
};

const ELEVATION_KEY = 'tp_mfa_elevation';

export default function SuperAdminSecurityPage() {
  const { toast } = useSuperAdmin();
  const [status, setStatus] = useState<MfaStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Elevation (re-auth)
  const [verifyCode, setVerifyCode] = useState('');
  const [elevating, setElevating] = useState(false);
  const [elevatedUntil, setElevatedUntil] = useState<string | null>(null);

  // Enrollment
  const [setup, setSetup] = useState<{ secret: string; otpauthUrl: string } | null>(null);
  const [setupCode, setSetupCode] = useState('');
  const [starting, setStarting] = useState(false);
  const [enabling, setEnabling] = useState(false);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);

  // Disable
  const [disablePassword, setDisablePassword] = useState('');
  const [disableCode, setDisableCode] = useState('');
  const [disabling, setDisabling] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<{ success: boolean } & MfaStatus>('/api/auth/mfa/status');
      setStatus(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load MFA status.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const startSetup = async () => {
    setStarting(true);
    try {
      const body = await saFetch<{ success: boolean; secret: string; otpauthUrl: string }>(
        '/api/auth/mfa/setup',
        { method: 'POST', body: JSON.stringify({}) }
      );
      setSetup({ secret: body.secret, otpauthUrl: body.otpauthUrl });
      setRecoveryCodes(null);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to start MFA setup.', 'error');
    } finally {
      setStarting(false);
    }
  };

  const enableMfa = async () => {
    if (!/^\d{6}$/.test(setupCode.trim())) {
      toast('Enter the 6-digit code from your authenticator app.', 'error');
      return;
    }
    setEnabling(true);
    try {
      const body = await saFetch<{ success: boolean; recoveryCodes: string[]; message?: string }>(
        '/api/auth/mfa/enable',
        { method: 'POST', body: JSON.stringify({ code: setupCode.trim() }) }
      );
      setRecoveryCodes(body.recoveryCodes || []);
      setSetup(null);
      setSetupCode('');
      toast('MFA enabled.', 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to enable MFA.', 'error');
    } finally {
      setEnabling(false);
    }
  };

  const elevate = async () => {
    setElevating(true);
    try {
      const body = await saFetch<{ success: boolean; elevationToken: string; expiresInSec: number }>(
        '/api/auth/mfa/verify',
        { method: 'POST', body: JSON.stringify({ code: verifyCode.trim() }) }
      );
      window.sessionStorage.setItem(ELEVATION_KEY, body.elevationToken);
      setElevatedUntil(new Date(Date.now() + body.expiresInSec * 1000).toISOString());
      setVerifyCode('');
      toast(`Elevated for ${Math.round(body.expiresInSec / 60)} minutes.`, 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Invalid code.', 'error');
    } finally {
      setElevating(false);
    }
  };

  const disableMfa = async () => {
    setDisabling(true);
    try {
      await saFetch('/api/auth/mfa/disable', {
        method: 'POST',
        body: JSON.stringify({ password: disablePassword, code: disableCode.trim() }),
      });
      window.sessionStorage.removeItem(ELEVATION_KEY);
      setDisablePassword('');
      setDisableCode('');
      toast('MFA disabled.', 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed to disable MFA.', 'error');
    } finally {
      setDisabling(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Security & MFA"
        description="Multi-factor authentication for the admin console. Once enabled, privileged API calls require a short-lived elevation obtained with your authenticator code."
      />

      {error && <ErrorBanner message={error} />}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Multi-factor authentication"
            subtitle="TOTP (Google Authenticator, Authy, 1Password, …)"
            icon={status?.enabled ? ShieldCheck : ShieldOff}
            action={
              <Pill tone={status?.enabled ? 'emerald' : 'neutral'}>
                {loading ? 'checking…' : status?.enabled ? 'Enabled' : 'Disabled'}
              </Pill>
            }
          />
          {status?.enabled ? (
            <div className="mt-4 space-y-4 text-xs">
              <p className="text-ink-muted">
                Enrolled {formatDateTime(status.enrolledAt) || '—'} · recovery codes remaining:{' '}
                <b className="text-ink">{status.recoveryCodesRemaining}</b>
              </p>
              <div className="rounded-xl border border-line bg-surface-2 p-3">
                <p className="font-bold text-ink">Re-authenticate (elevate)</p>
                <p className="mt-1 text-[11px] text-ink-muted">
                  Enter a code to unlock privileged actions for {status.elevationMinutes ?? 30} minutes.
                </p>
                <div className="mt-3 flex gap-2">
                  <Input
                    value={verifyCode}
                    onChange={(e) => setVerifyCode(e.target.value)}
                    placeholder="123456"
                    inputMode="numeric"
                    maxLength={6}
                  />
                  <Button onClick={() => void elevate()} isLoading={elevating}>
                    Verify
                  </Button>
                </div>
                {elevatedUntil && (
                  <p className="mt-2 text-[11px] text-accent-emerald">
                    Elevated until {formatDateTime(elevatedUntil)} (this tab).
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-rose-500/20 bg-rose-500/5 p-3">
                <p className="font-bold text-accent-rose">Disable MFA</p>
                <div className="mt-2 space-y-2">
                  <Input
                    type="password"
                    value={disablePassword}
                    onChange={(e) => setDisablePassword(e.target.value)}
                    placeholder="Account password"
                  />
                  <Input
                    value={disableCode}
                    onChange={(e) => setDisableCode(e.target.value)}
                    placeholder="Authenticator or recovery code"
                  />
                  <Button variant="destructive" onClick={() => void disableMfa()} isLoading={disabling}>
                    Disable MFA
                  </Button>
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-4 space-y-4 text-xs">
              <p className="text-ink-muted">
                MFA is off. Enabling it protects the console even if your password leaks.
              </p>
              {!setup && !recoveryCodes && (
                <Button onClick={() => void startSetup()} isLoading={starting}>
                  <KeyRound className="mr-1.5 h-4 w-4" />
                  Start setup
                </Button>
              )}
              {setup && (
                <div className="space-y-3 rounded-xl border border-line bg-surface-2 p-3">
                  <p className="font-bold text-ink">1. Add this secret to your authenticator app</p>
                  <code className="block break-all rounded-lg bg-inset p-2 font-mono text-[11px] text-accent-cyan">
                    {setup.secret}
                  </code>
                  <p className="break-all text-[10px] text-ink-faint">{setup.otpauthUrl}</p>
                  <p className="font-bold text-ink">2. Confirm with a 6-digit code</p>
                  <div className="flex gap-2">
                    <Input
                      value={setupCode}
                      onChange={(e) => setSetupCode(e.target.value)}
                      placeholder="123456"
                      inputMode="numeric"
                      maxLength={6}
                    />
                    <Button onClick={() => void enableMfa()} isLoading={enabling}>
                      Enable
                    </Button>
                  </div>
                </div>
              )}
              {recoveryCodes && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3">
                  <p className="font-bold text-accent-amber">Recovery codes (shown once)</p>
                  <p className="mt-1 text-[11px] text-ink-muted">Store these somewhere safe. Each code works once.</p>
                  <div className="mt-2 grid grid-cols-2 gap-1 font-mono text-[11px] text-ink">
                    {recoveryCodes.map((code) => (
                      <span key={code} className="rounded bg-inset px-2 py-1">{code}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="How the elevation works" subtitle="Second factor on every privileged call" icon={Lock} />
          <ul className="mt-4 space-y-2 text-xs text-ink-muted">
            <li>• Enabling MFA makes every admin API call require a valid <code className="font-mono">X-MFA-Elevation</code> token.</li>
            <li>• The token is issued only after a valid TOTP or single-use recovery code.</li>
            <li>• It lives in this tab&apos;s sessionStorage and expires after 30 minutes.</li>
            <li>• Recovery codes are stored hashed; each one works once.</li>
            <li>• Disabling MFA requires your password <b>and</b> a current code.</li>
          </ul>
        </Card>
      </div>
    </div>
  );
}
