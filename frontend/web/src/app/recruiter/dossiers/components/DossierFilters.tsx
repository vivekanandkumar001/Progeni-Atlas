import React from 'react';
import { Search, X, Users, Download, FileText, Send } from 'lucide-react';
import type { CandidateDossier } from '@/app/recruiter/dashboard/dashboard-types';

interface DossierFiltersProps {
  totalCount: number;
  strongHiresCount: number;
  hiresCount: number;
  avgScore: number | null;
  searchQuery: string;
  setSearchQuery: (q: string) => void;
  selectedStatusFilter: string;
  setSelectedStatusFilter: (s: string) => void;
  selectedRecFilter: string;
  setSelectedRecFilter: (r: string) => void;
  selectedDeptFilter: string;
  setSelectedDeptFilter: (d: string) => void;
  isExporting: boolean;
  onExport: (format: 'xlsx' | 'csv') => void;
  onDownloadPdf: () => void;
  onOpenInvite: () => void;
  onOpenWebhookModal: () => void;
}

export function DossierFilters({
  totalCount,
  strongHiresCount,
  hiresCount,
  avgScore,
  searchQuery,
  setSearchQuery,
  selectedStatusFilter,
  setSelectedStatusFilter,
  selectedRecFilter,
  setSelectedRecFilter,
  selectedDeptFilter,
  setSelectedDeptFilter,
  isExporting,
  onExport,
  onDownloadPdf,
  onOpenInvite,
  onOpenWebhookModal,
}: DossierFiltersProps) {
  return (
    <div className="space-y-8">
      {/* HERO HEADER */}
      <section className="relative overflow-hidden rounded-xl bg-surface border border-line p-6 sm:p-7 shadow-xs">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-6 relative z-10">
          <div className="space-y-2 max-w-2xl">
            <div className="flex items-center gap-3">
              <span className="px-3 py-1 rounded-full text-xs font-mono font-bold bg-indigo-500/10 border border-indigo-500/30 text-accent-indigo flex items-center gap-1.5">
                <Users className="w-3.5 h-3.5 text-accent-indigo" />
                Candidate Evaluation Dossiers
              </span>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-emerald-500/10 border border-emerald-500/20 text-accent-emerald">
                ● Live Python Backend
              </span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-ink">
              Technical Scorecards & Candidate Dossiers
            </h1>
            <p className="text-ink-muted text-xs sm:text-sm">
              Explore comprehensive multi-modal interview transcripts, scenario execution metrics, and AI recommendations.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => onExport('xlsx')}
              disabled={isExporting}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl bg-surface hover:bg-surface-elevated border border-line text-ink font-semibold text-xs shadow-md transition-all cursor-pointer disabled:opacity-50"
              title="Export candidate dossiers and scorecards to Microsoft Excel (.xlsx)"
            >
              <Download className="w-4 h-4 text-accent-emerald" />
              <span>{isExporting ? 'Exporting...' : 'Export Excel'}</span>
            </button>
            <button
              type="button"
              onClick={() => onExport('csv')}
              disabled={isExporting}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl bg-surface hover:bg-surface-elevated border border-line text-ink font-semibold text-xs shadow-md transition-all cursor-pointer disabled:opacity-50"
              title="Export candidate dossiers to CSV (.csv)"
            >
              <Download className="w-4 h-4 text-accent-cyan" />
              <span>Export CSV</span>
            </button>
            <button
              type="button"
              onClick={onDownloadPdf}
              className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/30 text-accent-indigo font-semibold text-xs shadow-md transition-all cursor-pointer"
              title="Download candidate evaluation scorecard PDF dossier"
            >
              <FileText className="w-4 h-4 text-accent-indigo" />
              <span>Download PDF Dossier</span>
            </button>
            <button
              type="button"
              onClick={onOpenInvite}
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-500 to-cyan-500 hover:from-indigo-400 hover:to-cyan-400 text-white font-semibold text-xs sm:text-sm shadow-lg shadow-indigo-500/20 cursor-pointer"
            >
              <Send className="w-4 h-4" />
              <span>Invite New Candidate</span>
            </button>
          </div>
        </div>
      </section>

      {/* METRICS STATS */}
      <section className="grid grid-cols-1 sm:grid-cols-4 gap-5">
        <div className="rounded-2xl bg-surface border border-line p-5 space-y-1 backdrop-blur-md">
          <span className="text-xs text-ink-muted">Total Candidates Evaluated</span>
          <div className="text-2xl font-bold text-ink">{totalCount}</div>
        </div>
        <div className="rounded-2xl bg-surface border border-line p-5 space-y-1 backdrop-blur-md">
          <span className="text-xs text-ink-muted">Strong Hire Recommendations</span>
          <div className="text-2xl font-bold text-accent-emerald">{strongHiresCount}</div>
        </div>
        <div className="rounded-2xl bg-surface border border-line p-5 space-y-1 backdrop-blur-md">
          <span className="text-xs text-ink-muted">Hire Recommendations</span>
          <div className="text-2xl font-bold text-accent-indigo">{hiresCount}</div>
        </div>
        <div className="rounded-2xl bg-surface border border-line p-5 space-y-1 backdrop-blur-md">
          <span className="text-xs text-ink-muted">Average Match Score</span>
          <div className="text-2xl font-bold text-accent-cyan font-mono">{avgScore != null ? `${avgScore}%` : 'N/A'}</div>
        </div>
      </section>

      {/* SEARCH & FILTERS BAR */}
      <section className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-4 bg-surface p-4 rounded-2xl border border-line backdrop-blur-md">
        <div className="relative flex-1 sm:max-w-md">
          <Search className="w-4 h-4 text-ink-muted absolute left-3 top-3" />
          <input
            type="text"
            placeholder="Please search candidate name, email, role, or technical skill..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-3.5 py-2 rounded-xl bg-inset border border-line text-ink text-xs focus:outline-none focus:border-indigo-500"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="absolute right-3 top-2.5 text-ink-muted hover:text-ink cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Filter by Status"
            value={selectedStatusFilter}
            onChange={(e) => setSelectedStatusFilter(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-inset border border-line text-ink text-xs focus:outline-none focus:border-indigo-500 cursor-pointer"
          >
            <option value="all">All Statuses</option>
            <option value="selected">Selected</option>
            <option value="rejected">Rejected</option>
            <option value="inprocess">In-Process</option>
            <option value="backout" className="bg-surface text-accent-amber font-semibold">Backout</option>
          </select>

          <select
            value={selectedRecFilter}
            onChange={(e) => setSelectedRecFilter(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-inset border border-line text-ink text-xs focus:outline-none focus:border-indigo-500 cursor-pointer"
          >
            <option value="all">All Recommendations</option>
            <option value="STRONG_HIRE">Strong Hire</option>
            <option value="HIRE">Hire</option>
            <option value="LEAN_HIRE">Lean Hire</option>
            <option value="REJECT">Reject</option>
          </select>

          <select
            value={selectedDeptFilter}
            onChange={(e) => setSelectedDeptFilter(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-inset border border-line text-ink text-xs focus:outline-none focus:border-indigo-500 cursor-pointer"
          >
            <option value="all">All Departments</option>
            <option value="Engineering">Engineering</option>
            <option value="Infrastructure">Infrastructure</option>
            <option value="Product Design">Product Design</option>
            <option value="AI Research">AI Research</option>
          </select>
        </div>
      </section>
    </div>
  );
}
