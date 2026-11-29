import React from 'react';
import Link from 'next/link';
import {
  Download,
  Eye,
  Radio,
  Video,
  Pencil,
  Clock,
  Sparkles,
  CheckCircle2,
  AlertCircle,
  XCircle,
  Search,
} from 'lucide-react';
import { SkeletonTable } from '@/components/ui';
import { apiFetch } from '@/lib/api';
import { useToast } from '@/lib/hooks/useToast';
import { isPastUnconducted, formatInterviewDateTime } from '@/lib/recruiter-dashboard';
import type { CandidateDossier } from '@/app/recruiter/dashboard/dashboard-types';

interface DossierTableProps {
  candidates: CandidateDossier[];
  loading: boolean;
  onSelectCandidate: (candidate: CandidateDossier) => void;
  onReschedule: (candidate: CandidateDossier) => void;
}

export function DossierTable({
  candidates,
  loading,
  onSelectCandidate,
  onReschedule,
}: DossierTableProps) {
  const { showToast } = useToast();

  const getRecommendationBadge = (rec: CandidateDossier['recommendation'], isPast?: boolean) => {
    const upperRec = String(rec || '').trim().toUpperCase();
    if (isPast || upperRec === 'MISSED' || upperRec === 'ABANDONED' || upperRec === 'EXPIRED') {
      return (
        <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-accent-amber/20 border border-accent-amber/40 text-accent-amber flex items-center gap-1 shadow-xs">
          <XCircle className="w-3.5 h-3.5 text-accent-amber shrink-0" /> MISSED
        </span>
      );
    }
    if (!upperRec || upperRec === 'PENDING') {
      return (
        <span className="px-3 py-1 rounded-full text-xs font-mono font-medium bg-surface-2 border border-line text-ink-muted flex items-center gap-1">
          <Clock className="w-3.5 h-3.5 text-ink-muted" /> PENDING
        </span>
      );
    }
    switch (upperRec) {
      case 'STRONG_HIRE':
        return (
          <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-emerald-500/15 border border-emerald-500/30 text-accent-emerald flex items-center gap-1">
            <Sparkles className="w-3.5 h-3.5 text-accent-emerald" /> STRONG HIRE
          </span>
        );
      case 'HIRE':
        return (
          <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-indigo-500/15 border border-indigo-500/30 text-accent-indigo flex items-center gap-1">
            <CheckCircle2 className="w-3.5 h-3.5 text-accent-indigo" /> HIRE
          </span>
        );
      case 'LEAN_HIRE':
        return (
          <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-accent-amber/20 border border-accent-amber/40 text-accent-amber flex items-center gap-1 shadow-xs">
            <Clock className="w-3.5 h-3.5 text-accent-amber" /> LEAN HIRE
          </span>
        );
      case 'REJECT':
      default:
        return (
          <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-rose-500/15 border border-rose-500/30 text-accent-rose flex items-center gap-1">
            <AlertCircle className="w-3.5 h-3.5 text-accent-rose" /> REJECT
          </span>
        );
    }
  };

  if (loading) {
    return (
      <section className="rounded-2xl bg-surface border border-line overflow-hidden backdrop-blur-md shadow-2xl">
        <SkeletonTable rows={6} cols={6} />
      </section>
    );
  }

  if (candidates.length === 0) {
    return (
      <section className="rounded-2xl bg-surface border border-line overflow-hidden backdrop-blur-md shadow-2xl">
        <div className="p-16 text-center space-y-4">
          <Search className="w-10 h-10 text-ink-muted mx-auto" />
          <h3 className="text-base font-bold text-ink">No candidate dossiers found</h3>
          <p className="text-ink-muted text-xs">Try resetting your search query or filters.</p>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-2xl bg-surface border border-line overflow-hidden backdrop-blur-md shadow-2xl">
      {/* Desktop View: Table */}
      <div className="hidden md:block overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-inset/80 border-b border-line text-[11px] font-mono text-ink-muted uppercase tracking-wider">
              <th className="py-4 px-6">Candidate</th>
              <th className="py-4 px-4">Target Position</th>
              <th className="py-4 px-4">AI Score</th>
              <th className="py-4 px-4 whitespace-nowrap">Recommendation</th>
              <th className="py-4 px-4 whitespace-nowrap">Interview Stage</th>
              <th className="py-4 px-6 text-right whitespace-nowrap">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line text-xs">
            {candidates.map((c, idx) => (
              <tr
                key={c.sessionId || `${c.id}-${idx}`}
                className="hover:bg-surface-2 transition-colors group cursor-pointer"
                onClick={() => onSelectCandidate(c)}
              >
                <td className="py-4 px-6">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-full bg-gradient-to-tr from-indigo-500 to-cyan-500 flex items-center justify-center font-bold text-white text-xs shrink-0 shadow-md">
                      {c.name.substring(0, 2).toUpperCase()}
                    </div>
                    <div>
                      <p className="font-semibold text-ink group-hover:text-accent-indigo transition-colors">
                        {c.name}
                      </p>
                      <p className="text-[11px] text-ink-muted font-mono">{c.email}</p>
                    </div>
                  </div>
                </td>

                <td className="py-4 px-4">
                  <span className="font-medium text-ink">{c.targetPosition}</span>
                  <p className="text-[11px] text-ink-muted">{c.department}</p>
                </td>

                <td className="py-4 px-4">
                  <div className="w-10 h-10 rounded-full border-2 border-indigo-500/40 bg-inset flex items-center justify-center font-mono font-bold text-xs text-accent-indigo">
                    {c.aiMatchScore != null ? `${c.aiMatchScore}%` : '—'}
                  </div>
                </td>

                <td className="py-4 px-4 whitespace-nowrap">
                  {getRecommendationBadge(c.recommendation, isPastUnconducted(c))}
                </td>

                <td className="py-4 px-4 whitespace-nowrap">
                  <div className="flex flex-col gap-0.5">
                    <span className="text-ink font-semibold flex items-center gap-1.5">
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          c.stage?.toLowerCase().includes('miss') || c.status?.toLowerCase().includes('abandon')
                            ? 'bg-amber-600'
                            : c.status?.toLowerCase().includes('scheduled')
                            ? 'bg-indigo-500'
                            : 'bg-slate-400'
                        }`}
                      />
                      {c.stage || 'Screening'}
                    </span>
                    {(() => {
                      const dt = formatInterviewDateTime(c.scheduledAt, c.scheduledDate, c.scheduledTime);
                      return (
                        <div className="text-[11px] font-mono text-ink-muted flex flex-col">
                          <span className={dt.isScheduled ? 'text-ink font-medium' : 'text-ink-muted italic'}>
                            {dt.date}
                          </span>
                          {dt.time && (
                            <span
                              className={`text-[10px] font-bold flex items-center gap-1 ${
                                c.stage?.toLowerCase().includes('miss') || c.status?.toLowerCase().includes('abandon')
                                  ? 'text-accent-amber'
                                  : 'text-accent-indigo'
                              }`}
                            >
                              <Clock
                                className={`w-2.5 h-2.5 ${
                                  c.stage?.toLowerCase().includes('miss') || c.status?.toLowerCase().includes('abandon')
                                    ? 'text-accent-amber'
                                    : 'text-accent-indigo'
                                }`}
                              />
                              {dt.time}
                            </span>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                </td>

                <td className="py-4 px-6 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const res = await apiFetch(`/api/recruiter/dossiers/${encodeURIComponent(c.sessionId!)}/ats-scorecard`, {
                            method: 'GET',
                          });
                          if (!res.ok) {
                            const body = await res.json().catch(() => ({}) as Record<string, unknown>);
                            throw new Error(typeof body.error === 'string' ? body.error : 'ATS export failed');
                          }
                          const blob = await res.blob();
                          const url = window.URL.createObjectURL(blob);
                          const a = document.createElement('a');
                          a.href = url;
                          a.download = `ats-scorecard-${String(c.sessionId).slice(0, 24)}.json`;
                          document.body.appendChild(a);
                          a.click();
                          a.remove();
                          window.URL.revokeObjectURL(url);
                          showToast('ATS scorecard JSON downloaded.', 'success');
                        } catch (err) {
                          showToast(err instanceof Error ? err.message : 'ATS export failed', 'error');
                        }
                      }}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[38px] rounded-xl bg-surface-2 hover:bg-surface-3 text-ink border border-line text-xs font-medium cursor-pointer transition-all"
                      title="Download Greenhouse-compatible ATS scorecard JSON for this dossier"
                    >
                      <Download className="w-3.5 h-3.5 text-accent-emerald" />
                      <span>ATS</span>
                    </button>
                    {c.sessionId && (
                      c.stage?.toLowerCase().includes('in progress') ||
                      c.stage?.toLowerCase().includes('live') ||
                      c.stage?.toLowerCase().includes('ongoing') ? (
                        <Link
                          href={`/recruiter/interview/${c.sessionId}/live`}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[38px] rounded-xl bg-rose-500/10 hover:bg-rose-500/20 text-accent-rose border border-rose-500/30 text-xs font-semibold cursor-pointer transition-all"
                          title="Monitor live interview session"
                        >
                          <Radio className="w-3.5 h-3.5 animate-pulse text-rose-500" />
                          <span>Live</span>
                        </Link>
                      ) : (
                        <Link
                          href={`/recruiter/interview/${c.sessionId}/recording`}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[38px] rounded-xl bg-surface-2 hover:bg-surface-3 text-ink border border-line text-xs font-medium cursor-pointer transition-all"
                          title="View recorded interview & transcript"
                        >
                          <Video className="w-3.5 h-3.5 text-accent-indigo" />
                          <span>Recording</span>
                        </Link>
                      )
                    )}
                    {c.sessionId && c.status?.toLowerCase() !== 'completed' && (
                      <button
                        type="button"
                        onClick={() => onReschedule(c)}
                        className="inline-flex items-center justify-center p-2.5 min-h-[40px] min-w-[40px] rounded-xl bg-amber-500/10 hover:bg-amber-500/20 text-accent-amber border border-amber-500/30 cursor-pointer transition-colors shadow-sm"
                        title="Reschedule interview date & time"
                        aria-label="Reschedule interview date & time"
                      >
                        <Pencil className="w-4 h-4" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onSelectCandidate(c)}
                      className="inline-flex items-center gap-1 px-3 py-2 min-h-[44px] rounded-xl bg-indigo-500/10 hover:bg-indigo-500/20 text-accent-indigo border border-indigo-500/30 text-xs font-medium cursor-pointer"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>View Scorecard</span>
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Mobile View: Responsive Card Grid */}
      <div className="block md:hidden divide-y divide-line">
        {candidates.map((c, idx) => (
          <div
            key={c.sessionId || `${c.id}-${idx}`}
            onClick={() => onSelectCandidate(c)}
            className="p-4 space-y-3 hover:bg-surface-2 transition-colors cursor-pointer"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-full bg-gradient-to-tr from-indigo-500 to-cyan-500 flex items-center justify-center font-bold text-white text-xs shrink-0 shadow-md">
                  {c.name.substring(0, 2).toUpperCase()}
                </div>
                <div>
                  <p className="font-semibold text-sm text-ink">{c.name}</p>
                  <p className="text-xs text-ink-muted font-mono">{c.email}</p>
                </div>
              </div>
              {getRecommendationBadge(c.recommendation, isPastUnconducted(c))}
            </div>

            <div className="flex items-center justify-between text-xs pt-1">
              <div>
                <span className="font-medium text-ink">{c.targetPosition}</span>
                <span className="text-ink-muted ml-1">({c.department})</span>
              </div>
              <div className="font-mono font-bold text-accent-indigo bg-indigo-500/10 px-2 py-0.5 rounded-lg border border-indigo-500/20">
                {c.aiMatchScore != null ? `${c.aiMatchScore}%` : '—'}
              </div>
            </div>

            <div className="flex items-center justify-between pt-2 border-t border-line text-xs gap-2">
              <span className="text-ink-muted font-mono">{c.stage}</span>
              <div className="flex items-center gap-2">
                {c.sessionId && (
                  c.stage?.toLowerCase().includes('in progress') ||
                  c.stage?.toLowerCase().includes('live') ||
                  c.stage?.toLowerCase().includes('ongoing') ? (
                    <Link
                      href={`/recruiter/interview/${c.sessionId}/live`}
                      onClick={(e) => e.stopPropagation()}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 min-h-[36px] rounded-lg bg-rose-500/10 text-accent-rose border border-rose-500/30 text-[11px] font-semibold"
                    >
                      <Radio className="w-3 h-3 animate-pulse text-rose-500" />
                      <span>Live</span>
                    </Link>
                  ) : (
                    <Link
                      href={`/recruiter/interview/${c.sessionId}/recording`}
                      onClick={(e) => e.stopPropagation()}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 min-h-[36px] rounded-lg bg-surface-2 text-ink border border-line text-[11px] font-medium"
                    >
                      <Video className="w-3 h-3 text-accent-indigo" />
                      <span>Recording</span>
                    </Link>
                  )
                )}
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onSelectCandidate(c);
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-2 min-h-[44px] rounded-xl bg-indigo-500/10 text-accent-indigo border border-indigo-500/30 text-xs font-semibold cursor-pointer"
                >
                  <Eye className="w-3.5 h-3.5" />
                  <span>Scorecard</span>
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
