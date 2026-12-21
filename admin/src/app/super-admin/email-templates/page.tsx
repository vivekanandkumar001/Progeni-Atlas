'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Mail, RotateCcw, Send } from 'lucide-react';
import {
  Card,
  CardHeader,
  ErrorBanner,
  GhostButton,
  PageHeader,
  Pill,
  RefreshButton,
  TableSkeleton,
} from '@/components/super-admin/ui';
import { useSuperAdmin } from '@/components/super-admin/SuperAdminShell';
import { formatDateTime, saFetch } from '@/lib/super-admin';

type EmailTemplate = {
  key: string;
  label: string;
  subject: string;
  html_body: string;
  default_subject: string;
  default_html_body: string;
  is_override: boolean;
  updated_at?: string | null;
  updated_by?: string | null;
  placeholders: string[];
  preview_html: string;
};

type Draft = { subject: string; html_body: string };

export default function SuperAdminEmailTemplatesPage() {
  const { toast } = useSuperAdmin();
  const [templates, setTemplates] = useState<EmailTemplate[]>([]);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await saFetch<{ success: boolean; templates?: EmailTemplate[] }>(
        '/api/super-admin/email-templates'
      );
      const rows = Array.isArray(body.templates) ? body.templates : [];
      setTemplates(rows);
      setDrafts(
        Object.fromEntries(rows.map((row) => [row.key, { subject: row.subject, html_body: row.html_body }]))
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load email templates.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const patchDraft = (key: string, patch: Partial<Draft>) =>
    setDrafts((prev) => ({
      ...prev,
      [key]: { ...(prev[key] || { subject: '', html_body: '' }), ...patch },
    }));

  const save = async (tpl: EmailTemplate) => {
    const draft = drafts[tpl.key];
    if (!draft) return;
    setBusyKey(tpl.key);
    try {
      await saFetch(`/api/super-admin/email-templates/${encodeURIComponent(tpl.key)}`, {
        method: 'PUT',
        body: JSON.stringify(draft),
      });
      toast(`${tpl.label} saved.`, 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not save the template.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const reset = async (tpl: EmailTemplate) => {
    if (!window.confirm(`Reset "${tpl.label}" to the default template?`)) return;
    setBusyKey(tpl.key);
    try {
      await saFetch(`/api/super-admin/email-templates/${encodeURIComponent(tpl.key)}`, { method: 'DELETE' });
      toast(`${tpl.label} reset to default.`, 'success');
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not reset the template.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const sendTest = async (tpl: EmailTemplate) => {
    const to = window.prompt('Send a test email to:', '');
    if (!to) return;
    setBusyKey(tpl.key);
    try {
      const res = await saFetch<{ success: boolean; message?: string }>(
        `/api/super-admin/email-templates/${encodeURIComponent(tpl.key)}/test`,
        { method: 'POST', body: JSON.stringify({ to_email: to }) }
      );
      toast(res.message || 'Test email sent.', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send the test email.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Email Templates"
        description="Override transactional email subject and body without a deploy. Placeholders are validated on save; the branded shell and plain-text version are applied automatically."
        actions={<RefreshButton onClick={load} loading={loading} />}
      />

      {error && <ErrorBanner message={error} />}

      {loading ? (
        <TableSkeleton rows={4} cols={2} />
      ) : (
        templates.map((tpl) => {
          const draft = drafts[tpl.key] || { subject: tpl.subject, html_body: tpl.html_body };
          const busy = busyKey === tpl.key;
          return (
            <Card key={tpl.key}>
              <CardHeader
                title={tpl.label}
                subtitle={`${tpl.key} · placeholders: ${tpl.placeholders.map((p) => `{{${p}}}`).join(', ')}`}
                icon={Mail}
              />

              <div className="mt-4 grid gap-5 lg:grid-cols-2">
                <div className="space-y-3">
                  <label className="block text-xs font-semibold text-ink">
                    Subject
                    <input
                      value={draft.subject}
                      onChange={(e) => patchDraft(tpl.key, { subject: e.target.value })}
                      className="mt-1 w-full rounded-xl border border-line bg-surface-2 px-3 py-2 text-sm text-ink"
                    />
                  </label>
                  <label className="block text-xs font-semibold text-ink">
                    Body HTML
                    <textarea
                      rows={12}
                      value={draft.html_body}
                      onChange={(e) => patchDraft(tpl.key, { html_body: e.target.value })}
                      className="mt-1 w-full rounded-xl border border-line bg-surface-2 px-3 py-2 font-mono text-xs text-ink"
                    />
                  </label>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void save(tpl)}
                      disabled={busy}
                      className="cursor-pointer rounded-xl bg-accent-blue px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent-blue-hover disabled:opacity-50"
                    >
                      {busy ? 'Saving…' : 'Save template'}
                    </button>
                    <GhostButton onClick={() => void sendTest(tpl)} disabled={busy}>
                      <Send className="h-3.5 w-3.5" />
                      Test send
                    </GhostButton>
                    <GhostButton onClick={() => void reset(tpl)} disabled={busy || !tpl.is_override}>
                      <RotateCcw className="h-3.5 w-3.5" />
                      Reset
                    </GhostButton>
                    <Pill tone={tpl.is_override ? 'amber' : 'neutral'}>
                      {tpl.is_override ? 'override' : 'default'}
                    </Pill>
                  </div>

                  {tpl.updated_at && (
                    <p className="text-[11px] text-ink-faint">
                      Updated {formatDateTime(tpl.updated_at)}
                      {tpl.updated_by ? ` by ${tpl.updated_by}` : ''}
                    </p>
                  )}
                </div>

                <div>
                  <p className="mb-1 text-xs font-semibold text-ink">Preview (sample code 123456)</p>
                  <iframe
                    title={`${tpl.label} preview`}
                    srcDoc={tpl.preview_html}
                    sandbox=""
                    className="h-[420px] w-full rounded-xl border border-line bg-white"
                  />
                </div>
              </div>
            </Card>
          );
        })
      )}
    </div>
  );
}
