import React, { useState, useEffect, useCallback } from 'react';
import { Radio, Activity, RefreshCw } from 'lucide-react';
import { apiFetch } from '@/lib/api';
import { Skeleton } from '@/components/ui';
import { useToast } from '@/lib/hooks/useToast';

interface DossierWebhookModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export function DossierWebhookModal({ isOpen, onClose }: DossierWebhookModalProps) {
  const { showToast } = useToast();
  const [webhookUrl, setWebhookUrl] = useState('');
  const [webhookSecret, setWebhookSecret] = useState('');
  const [autoSyncComplete, setAutoSyncComplete] = useState(false);
  const [autoSyncDecision, setAutoSyncDecision] = useState(false);
  const [webhookConfigLoading, setWebhookConfigLoading] = useState(false);
  const [webhookConfigError, setWebhookConfigError] = useState<string | null>(null);
  const [testingWebhook, setTestingWebhook] = useState(false);
  const [savingWebhook, setSavingWebhook] = useState(false);
  const [testResult, setTestResult] = useState<string | null>(null);
  const [webhookLogs, setWebhookLogs] = useState<Array<{
    id: string;
    candidateName: string;
    jobRole: string;
    event: string;
    status: string;
    httpCode?: number;
    latencyMs?: number;
    pdfAttached?: boolean;
    timestamp: string;
  }>>([]);

  const fetchWebhookConfig = useCallback(async () => {
    setWebhookConfigLoading(true);
    setWebhookConfigError(null);
    try {
      const res = await apiFetch('/api/recruiter/dossiers/webhook-config');
      if (!res.ok) {
        setWebhookConfigError('Webhook configuration is unavailable right now.');
        return;
      }
      const data = await res.json();
      const config = data?.config ?? null;
      setWebhookUrl(config?.webhookUrl ?? '');
      setWebhookSecret(config?.secret ?? '');
      setAutoSyncComplete(Boolean(config?.autoSyncOnComplete));
      setAutoSyncDecision(Boolean(config?.autoSyncOnDecision));
      setWebhookLogs(Array.isArray(data?.dispatches) ? data.dispatches : []);
    } catch {
      setWebhookConfigError('Webhook configuration could not be loaded. Please retry.');
    } finally {
      setWebhookConfigLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen) void fetchWebhookConfig();
  }, [isOpen, fetchWebhookConfig]);

  const handleTestWebhookPing = async () => {
    try {
      setTestingWebhook(true);
      setTestResult(null);
      const res = await apiFetch('/api/recruiter/dossiers/webhook-test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ webhookUrl, secret: webhookSecret })
      });
      if (res.ok) {
        const data = await res.json();
        setTestResult(`✓ Test ping delivered (HTTP ${data.httpCode}) — Latency: ${data.latencyMs}ms`);
        showToast(data.message || 'Webhook ping delivered!', 'success');
      } else {
        const err = await res.json().catch(() => ({}));
        setTestResult(`✗ Test failed: ${err.error || 'Check endpoint URL'}`);
        showToast(err.error || 'Webhook ping test failed. Check endpoint URL.', 'error');
      }
    } catch {
      setTestResult('✗ Network error while testing webhook endpoint.');
      showToast('Unable to reach webhook test endpoint.', 'error');
    } finally {
      setTestingWebhook(false);
    }
  };

  const handleSaveWebhookConfig = async () => {
    try {
      setSavingWebhook(true);
      const res = await apiFetch('/api/recruiter/dossiers/webhook-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          webhookUrl,
          secret: webhookSecret,
          autoSyncOnComplete: autoSyncComplete,
          autoSyncOnDecision: autoSyncDecision
        })
      });
      if (res.ok) {
        showToast('Dossier webhook sync configuration saved!', 'success');
      } else {
        const err = await res.json().catch(() => ({}));
        showToast(err.error || 'Failed to save dossier webhook settings.', 'error');
      }
    } catch {
      showToast('Failed to save dossier webhook configuration.', 'error');
    } finally {
      setSavingWebhook(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="w-full max-w-2xl rounded-2xl bg-surface border border-line p-6 shadow-2xl space-y-5 animate-in fade-in-50 zoom-in-95">
        <div className="flex items-center justify-between pb-3 border-b border-line">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center text-accent-cyan">
              <Radio className="w-4 h-4 animate-pulse" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-ink">Dossier PDF & Outbound Webhook Sync</h3>
              <p className="text-[11px] text-ink-muted">Synchronize verified candidate dossiers, 4-pillar scores, and PDF reports to your Slack, ATS, or custom webhook</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-muted hover:text-ink text-xs font-bold cursor-pointer"
          >
            ✕
          </button>
        </div>

        <div className="space-y-4 text-xs">
          {webhookConfigError && (
            <div role="alert" className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 text-[11px] text-accent-amber">
              {webhookConfigError}
            </div>
          )}

          {/* Webhook URL */}
          <div className="space-y-1">
            <label className="font-bold text-ink flex items-center justify-between">
              <span>Outbound Webhook Endpoint URL</span>
              <span className="text-[10px] text-ink-muted">Accepts POST requests with JSON payload</span>
            </label>
            <input
              type="text"
              value={webhookUrl}
              disabled={webhookConfigLoading}
              onChange={(e) => setWebhookUrl(e.target.value)}
              placeholder="https://hooks.slack.com/services/... or https://api.yourcompany.com/dossier-sync"
              className="w-full px-3.5 py-2.5 rounded-xl bg-canvas border border-line font-mono text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-cyan-500"
            />
          </div>

          {/* Secret Token */}
          <div className="space-y-1">
            <label className="font-bold text-ink flex items-center justify-between">
              <span>Webhook Secret Key (HMAC Verification)</span>
              <span className="text-[10px] text-accent-cyan">Header: X-Progeni-Atlas-Signature</span>
            </label>
            <input
              type="text"
              value={webhookSecret}
              disabled={webhookConfigLoading}
              onChange={(e) => setWebhookSecret(e.target.value)}
              placeholder="tp_whsec_••••••••••••••••"
              className="w-full px-3.5 py-2.5 rounded-xl bg-canvas border border-line font-mono text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-cyan-500"
            />
          </div>

          {/* Automation Toggles */}
          <div className="space-y-2 pt-2 border-t border-line">
            <label className="flex items-start gap-2.5 p-2.5 rounded-xl bg-surface-2 border border-line cursor-pointer">
              <input
                type="checkbox"
                checked={autoSyncComplete}
                disabled={webhookConfigLoading}
                onChange={(e) => setAutoSyncComplete(e.target.checked)}
                className="mt-0.5 rounded border-line text-cyan-500 focus:ring-cyan-500"
              />
              <div>
                <p className="font-semibold text-ink">Auto-Dispatch upon Interview Evaluation Completion</p>
                <p className="text-[11px] text-ink-muted">Sends full 4-pillar scorecard and direct vector PDF dossier link as soon as AI completes scoring.</p>
              </div>
            </label>

            <label className="flex items-start gap-2.5 p-2.5 rounded-xl bg-surface-2 border border-line cursor-pointer">
              <input
                type="checkbox"
                checked={autoSyncDecision}
                disabled={webhookConfigLoading}
                onChange={(e) => setAutoSyncDecision(e.target.checked)}
                className="mt-0.5 rounded border-line text-cyan-500 focus:ring-cyan-500"
              />
              <div>
                <p className="font-semibold text-ink">Auto-Dispatch upon Recruiter Hiring Decision (Shortlist / Reject)</p>
                <p className="text-[11px] text-ink-muted">Notifies your team channel or ATS when a hiring committee decision is made.</p>
              </div>
            </label>
          </div>

          {/* Test Result Message */}
          {testResult && (
            <div className="p-2.5 rounded-xl bg-emerald-500/10 text-accent-emerald text-xs font-semibold">
              {testResult}
            </div>
          )}

          {/* Recent Dispatches */}
          <div className="pt-2 border-t border-line space-y-2">
            <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Recent Outbound Dispatches</span>
            {webhookConfigLoading ? (
              <div className="max-h-36 space-y-2 rounded-xl border border-line bg-canvas p-2.5" aria-label="Loading webhook dispatches">
                {Array.from({ length: 2 }).map((_, idx) => (
                  <Skeleton key={idx} className="h-8 w-full" />
                ))}
              </div>
            ) : webhookLogs.length === 0 ? (
              <div className="rounded-xl border border-line bg-canvas p-3 text-[11px] text-ink-muted">
                {webhookConfigError ? 'Dispatch history is unavailable.' : 'No outbound dispatches recorded yet.'}
              </div>
            ) : (
              <div className="max-h-36 overflow-y-auto divide-y divide-line rounded-xl border border-line bg-canvas">
                {webhookLogs.slice(0, 5).map((log, i) => (
                  <div key={log.id || i} className="p-2.5 flex items-center justify-between text-[11px]">
                    <div>
                      <span className="font-bold text-ink">{log.candidateName}</span>
                      <span className="text-ink-muted ml-1.5">({log.jobRole})</span>
                      <span className="ml-2 px-1.5 py-0.2 rounded bg-cyan-500/10 text-accent-cyan text-[10px]">{log.event}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="px-1.5 py-0.5 rounded-full text-[9px] font-bold bg-emerald-500/15 text-accent-emerald border border-emerald-500/30">
                        {log.status || '—'}
                        {typeof log.httpCode === 'number' ? ` (${log.httpCode})` : ''}
                      </span>
                      <span className="font-mono text-ink-muted text-[10px]">
                        {typeof log.latencyMs === 'number' ? `${log.latencyMs}ms` : '—'}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Modal Actions */}
        <div className="flex items-center justify-between pt-3 border-t border-line">
          <button
            type="button"
            onClick={handleTestWebhookPing}
            disabled={testingWebhook || webhookConfigLoading}
            className="px-3.5 py-2 rounded-xl border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/20 text-xs font-bold text-accent-cyan flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
          >
            <Activity className={`w-3.5 h-3.5 ${testingWebhook ? 'animate-spin' : ''}`} />
            <span>{testingWebhook ? 'Sending Ping...' : 'Test Webhook Ping'}</span>
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 rounded-xl bg-surface-2 hover:bg-surface-3 text-ink text-xs font-semibold cursor-pointer"
            >
              Close
            </button>
            <button
              type="button"
              onClick={handleSaveWebhookConfig}
              disabled={savingWebhook || webhookConfigLoading}
              className="px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white text-xs font-bold flex items-center gap-1.5 shadow-lg shadow-cyan-500/20 cursor-pointer disabled:opacity-50"
            >
              {savingWebhook ? (
                <>
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                  <span>Saving...</span>
                </>
              ) : (
                <span>Save Webhook Settings</span>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
