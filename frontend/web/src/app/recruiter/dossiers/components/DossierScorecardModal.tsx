import React from 'react';
import Link from 'next/link';
import {
  X,
  Sparkles,
  Radio,
  Video,
  Download,
  XCircle,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react';
import { exportCandidateDossierPdf } from '@/lib/export-pdf-dossier';
import { isPastUnconducted } from '@/lib/recruiter-dashboard';
import { useToast } from '@/lib/hooks/useToast';
import type { CandidateDossier } from '@/app/recruiter/dashboard/dashboard-types';

interface DossierScorecardModalProps {
  candidate: CandidateDossier | null;
  onClose: () => void;
  onDecision: (candidateId: string, decision: string, candidate: CandidateDossier, sessionId?: string) => Promise<boolean>;
  updatingDecision: boolean;
}

export function DossierScorecardModal({
  candidate,
  onClose,
  onDecision,
  updatingDecision,
}: DossierScorecardModalProps) {
  const { showToast } = useToast();

  if (!candidate) return null;

  const pastUnconducted = isPastUnconducted(candidate);

  const getBadge = () => {
    if (pastUnconducted) {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-500 border border-amber-500/30">
          <AlertCircle className="w-3.5 h-3.5" />
          <span>Unconducted</span>
        </span>
      );
    }
    switch (candidate.recommendation) {
      case 'STRONG_HIRE':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/15 text-accent-emerald border border-emerald-500/30">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>Strong Hire</span>
          </span>
        );
      case 'HIRE':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-cyan-500/15 text-accent-cyan border border-cyan-500/30">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>Hire</span>
          </span>
        );
      case 'BORDERLINE':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/15 text-accent-amber border border-amber-500/30">
            <AlertCircle className="w-3.5 h-3.5" />
            <span>Borderline</span>
          </span>
        );
      case 'DO_NOT_HIRE':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-500/15 text-accent-rose border border-rose-500/30">
            <XCircle className="w-3.5 h-3.5" />
            <span>Do Not Hire</span>
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-surface-2 text-ink-muted border border-line">
            <span>Pending Review</span>
          </span>
        );
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-scrim backdrop-blur-md animate-fadeIn">
      {/* Backdrop Dismissal Overlay */}
      <div
        className="absolute inset-0 z-0 bg-transparent"
        onClick={onClose}
        aria-hidden="true"
      />

      <div className="relative z-10 w-full max-w-3xl max-h-[90vh] flex flex-col rounded-2xl bg-surface border border-line shadow-2xl text-ink overflow-hidden">
        {/* Sticky Header */}
        <div className="flex items-start justify-between border-b border-line p-6 sm:p-7 bg-surface sticky top-0 z-20">
          <div className="flex items-center gap-4">
            <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-500 to-cyan-500 flex items-center justify-center font-bold text-white text-xl shadow-md">
              {candidate.name.substring(0, 2).toUpperCase()}
            </div>
            <div>
              <div className="flex items-center gap-3 flex-wrap">
                <h2 className="text-xl font-bold text-ink">{candidate.name}</h2>
                {getBadge()}
              </div>
              <p className="text-xs text-ink-muted font-mono mt-0.5">
                {candidate.email} • {candidate.targetPosition}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close dossier modal"
            onClick={onClose}
            className="p-2.5 min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl bg-surface-2 hover:bg-surface-3 text-ink-muted hover:text-ink transition-colors cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Scrollable Content Body */}
        <div className="flex-1 overflow-y-auto p-6 sm:p-7 space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-5 bg-inset p-5 rounded-2xl border border-line">
            <div className="flex flex-col items-center justify-center border-b sm:border-b-0 sm:border-r border-line pb-4 sm:pb-0 pr-0 sm:pr-4">
              <span className="text-xs text-ink-muted font-medium">Overall Match Score</span>
              <div className="text-4xl font-extrabold text-accent-indigo font-mono mt-1">
                {candidate.aiMatchScore != null ? `${candidate.aiMatchScore}%` : 'N/A'}
              </div>
            </div>

            <div className="sm:col-span-2 space-y-3">
              {candidate.breakdown ? (
                <>
                  <div className="space-y-1">
                    <div className="flex justify-between text-xs font-semibold">
                      <span className="text-ink">Technical Depth</span>
                      <span className="font-mono text-accent-indigo">{candidate.breakdown.technicalDepth}%</span>
                    </div>
                    <div className="w-full h-2.5 rounded-full bg-surface border border-line overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full"
                        style={{ width: `${candidate.breakdown.technicalDepth}%` }}
                      />
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between text-xs font-semibold">
                      <span className="text-ink">System Architecture</span>
                      <span className="font-mono text-accent-cyan">{candidate.breakdown.systemArchitecture}%</span>
                    </div>
                    <div className="w-full h-2.5 rounded-full bg-surface border border-line overflow-hidden">
                      <div
                        className="h-full bg-cyan-500 rounded-full"
                        style={{ width: `${candidate.breakdown.systemArchitecture}%` }}
                      />
                    </div>
                  </div>
                </>
              ) : (
                <div className="flex items-center justify-center h-full text-xs text-ink-muted italic py-4">
                  Not evaluated yet
                </div>
              )}
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="text-sm font-bold text-ink flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-accent-indigo" /> Executive AI Summary
            </h3>
            <p className="text-xs sm:text-sm text-ink leading-relaxed bg-inset p-4 rounded-xl border border-line">
              {candidate.summary || 'Not evaluated yet'}
            </p>
          </div>
        </div>

        {/* Sticky Action Footer */}
        <div className="p-4 sm:p-5 border-t border-line bg-surface sticky bottom-0 z-20 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {candidate.sessionId && (
              candidate.stage?.toLowerCase().includes('in progress') ||
              candidate.stage?.toLowerCase().includes('live') ||
              candidate.stage?.toLowerCase().includes('ongoing') ? (
                <Link
                  href={`/recruiter/interview/${candidate.sessionId}/live`}
                  className="inline-flex items-center gap-2 px-4 py-2 min-h-[44px] rounded-xl bg-rose-500/10 hover:bg-rose-500/20 text-accent-rose border border-rose-500/30 text-xs font-semibold transition-all"
                >
                  <Radio className="w-4 h-4 animate-pulse text-rose-500" />
                  <span>Open Live Monitor</span>
                </Link>
              ) : (
                <Link
                  href={`/recruiter/interview/${candidate.sessionId}/recording`}
                  className="inline-flex items-center gap-2 px-4 py-2 min-h-[44px] rounded-xl bg-surface-2 hover:bg-surface-3 text-ink border border-line text-xs font-semibold transition-all"
                >
                  <Video className="w-4 h-4 text-accent-indigo" />
                  <span>Watch Recording & Transcript</span>
                </Link>
              )
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                try {
                  exportCandidateDossierPdf(candidate);
                  showToast(`PDF Dossier for ${candidate.name} downloaded successfully!`, 'success');
                } catch {
                  showToast('Failed to generate PDF dossier', 'error');
                }
              }}
              className="px-4 py-2 min-h-[40px] rounded-xl bg-surface-2 hover:bg-surface-3 border border-line text-xs font-semibold text-ink cursor-pointer transition-all inline-flex items-center gap-2"
              title="Download verified PDF Candidate Dossier"
            >
              <Download className="w-4 h-4 text-accent-emerald" />
              <span>Download PDF Dossier</span>
            </button>

            <button
              type="button"
              disabled={updatingDecision}
              onClick={() => onDecision(candidate.id, 'rejected', candidate, candidate.sessionId)}
              className="px-4 py-2 min-h-[40px] rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-xs font-semibold text-rose-500 cursor-pointer transition-all disabled:opacity-50 inline-flex items-center gap-1.5"
              title="Reject candidate application and send polite notification"
            >
              <X className="w-3.5 h-3.5" />
              <span>Reject Candidate</span>
            </button>

            <button
              type="button"
              disabled={updatingDecision}
              onClick={() => onDecision(candidate.id, 'shortlisted', candidate, candidate.sessionId)}
              className="px-4 py-2 min-h-[40px] rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-xs font-semibold text-accent-emerald cursor-pointer transition-all disabled:opacity-50 inline-flex items-center gap-1.5"
              title="Shortlist candidate and send next steps notification"
            >
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
              <span>Shortlist Candidate</span>
            </button>

            <button
              type="button"
              disabled={updatingDecision}
              onClick={() => onDecision(candidate.id, 'advanced_to_panel', candidate, candidate.sessionId)}
              className="px-5 py-2 min-h-[40px] rounded-xl bg-gradient-to-r from-indigo-500 to-cyan-500 hover:from-indigo-400 hover:to-cyan-400 text-xs font-bold text-white shadow-md shadow-indigo-500/20 cursor-pointer transition-all disabled:opacity-50"
            >
              {updatingDecision ? 'Updating...' : 'Advance to Panel Round'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
