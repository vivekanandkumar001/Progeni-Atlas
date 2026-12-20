'use client';

import React, { useState } from 'react';
import { ShieldAlert, Trash2, CheckCircle2, RefreshCw } from 'lucide-react';
import { apiFetch } from '@/lib/api';

interface BiometricPrivacyCardProps {
  onToast: (text: string, type?: 'success' | 'error') => void;
}

export function BiometricPrivacyCard({ onToast }: BiometricPrivacyCardProps) {
  const [isPurging, setIsPurging] = useState<boolean>(false);
  const [showConfirm, setShowConfirm] = useState<boolean>(false);
  const [purgeReport, setPurgeReport] = useState<{
    proctoring_events_deleted: number;
    resume_embeddings_deleted: number;
    video_recordings_deleted: number;
    sessions_redacted: number;
  } | null>(null);

  const handlePurge = async () => {
    setIsPurging(true);
    setShowConfirm(false);
    try {
      const res = await apiFetch('/api/candidate/privacy/purge-data', {
        method: 'POST',
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const data = await res.json();
      setPurgeReport(data.report || {
        proctoring_events_deleted: 0,
        resume_embeddings_deleted: 0,
        video_recordings_deleted: 0,
        sessions_redacted: 0,
      });
      onToast('All biometric and video recording data has been permanently erased.', 'success');
    } catch (e: any) {
      onToast(e?.message || 'Failed to purge data. Please retry.', 'error');
    } finally {
      setIsPurging(false);
    }
  };

  return (
    <div className="rounded-2xl bg-surface border border-line p-6 space-y-4 backdrop-blur-md">
      <div className="flex items-center justify-between border-b border-line pb-3">
        <div className="flex items-center gap-2.5">
          <ShieldAlert className="w-5 h-5 text-accent-indigo" />
          <div>
            <h2 className="text-base font-bold text-ink">Data Privacy & Biometrics</h2>
            <p className="text-[10px] font-mono text-ink-muted">DPDP Act 2023 &bull; GDPR Art. 17</p>
          </div>
        </div>
      </div>

      <p className="text-xs text-ink-muted leading-relaxed">
        Under India’s Digital Personal Data Protection Act 2023 (Sec 12) and EU GDPR (Art 17), you hold the right to immediately erase all stored interview video streams, facial proctoring telemetry, and resume embeddings.
      </p>

      {purgeReport ? (
        <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs space-y-2 text-ink">
          <div className="flex items-center gap-2 text-accent-emerald font-bold">
            <CheckCircle2 className="w-4 h-4" />
            <span>Biometric Data Permanently Purged</span>
          </div>
          <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-ink-muted pt-1">
            <div>Video Streams: <strong className="text-ink">{purgeReport.video_recordings_deleted}</strong></div>
            <div>Proctoring Events: <strong className="text-ink">{purgeReport.proctoring_events_deleted}</strong></div>
            <div>Vector Embeddings: <strong className="text-ink">{purgeReport.resume_embeddings_deleted}</strong></div>
            <div>Sessions Redacted: <strong className="text-ink">{purgeReport.sessions_redacted}</strong></div>
          </div>
        </div>
      ) : showConfirm ? (
        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 space-y-3 text-xs">
          <p className="font-semibold text-accent-rose">
            Confirm Permanent Erasure:
          </p>
          <p className="text-[11px] text-ink-muted">
            This will permanently delete all video recordings, face detection events, and resume embeddings. This action cannot be undone.
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handlePurge}
              disabled={isPurging}
              className="px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold text-xs transition-all cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
            >
              {isPurging ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
              <span>{isPurging ? 'Erasing Data...' : 'Yes, Permanently Purge'}</span>
            </button>
            <button
              type="button"
              onClick={() => setShowConfirm(false)}
              className="px-3 py-1.5 rounded-xl bg-surface-2 hover:bg-surface-3 text-ink text-xs font-medium cursor-pointer"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setShowConfirm(true)}
          className="w-full py-2.5 px-4 rounded-xl bg-surface-2 hover:bg-rose-500/15 border border-line hover:border-rose-500/40 text-ink hover:text-accent-rose text-xs font-semibold font-mono transition-all cursor-pointer flex items-center justify-center gap-2 shadow-sm"
        >
          <Trash2 className="w-4 h-4 text-accent-rose" />
          <span>Purge Biometric & Recording Data</span>
        </button>
      )}
    </div>
  );
}
