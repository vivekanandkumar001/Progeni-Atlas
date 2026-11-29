'use client';

import React, { useState } from 'react';
import { RecruiterHeader } from '@/components/dashboard/RecruiterHeader';
import { useToast } from '@/lib/hooks/useToast';
import { exportCandidateDossierPdf } from '@/lib/export-pdf-dossier';
import {
  isPastUnconducted,
  getStudentStatus,
  formatInterviewDateTime,
} from '@/lib/recruiter-dashboard';
import type {
  CandidateDossier,
  ScoreBreakdown,
  StudentStatus,
} from '@/app/recruiter/dashboard/dashboard-types';
import { useDossiersData } from './hooks/useDossiersData';
import { DossierFilters } from './components/DossierFilters';
import { DossierTable } from './components/DossierTable';
import { DossierScorecardModal } from './components/DossierScorecardModal';
import { DossierWebhookModal } from './components/DossierWebhookModal';
import { DossierInviteModal } from './components/DossierInviteModal';
import { DossierRescheduleModal } from './components/DossierRescheduleModal';
import { AlertCircle, CheckCircle2, RefreshCw } from 'lucide-react';

export { isPastUnconducted, getStudentStatus, formatInterviewDateTime };
export type { StudentStatus, ScoreBreakdown, CandidateDossier };

export default function CandidateDossiersPage() {
  const {
    candidates,
    loading,
    error,
    jobProfiles,
    searchQuery,
    setSearchQuery,
    selectedRecFilter,
    setSelectedRecFilter,
    selectedDeptFilter,
    setSelectedDeptFilter,
    selectedStatusFilter,
    setSelectedStatusFilter,
    filteredCandidates,
    strongHiresCount,
    hiresCount,
    avgScore,
    isExporting,
    updatingDecision,
    fetchDossiers,
    handleExportDossiers,
    handleCandidateDecision,
  } = useDossiersData();

  // Modal States
  const [selectedCandidate, setSelectedCandidate] = useState<CandidateDossier | null>(null);
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [rescheduleCandidate, setRescheduleCandidate] = useState<CandidateDossier | null>(null);
  const [webhookModalOpen, setWebhookModalOpen] = useState(false);

  // Toast
  const { toastMessage, showToast } = useToast();

  const handleDownloadPdf = () => {
    if (selectedCandidate) {
      exportCandidateDossierPdf(selectedCandidate);
      showToast(`PDF Dossier for ${selectedCandidate.name} downloaded successfully!`, 'success');
    } else if (filteredCandidates.length > 0) {
      exportCandidateDossierPdf(filteredCandidates[0]);
      showToast(`PDF Dossier for ${filteredCandidates[0].name} downloaded!`, 'success');
    } else {
      showToast('No candidates available to export', 'error');
    }
  };

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans selection:bg-indigo-500 selection:text-slate-950">
      <RecruiterHeader />

      {/* TOAST FLOATER */}
      {toastMessage && (
        <div
          className={`fixed top-20 right-6 z-50 px-4 py-3 rounded-xl border shadow-2xl flex items-center gap-3 text-sm font-medium transition-all ${
            toastMessage.type === 'success'
              ? 'bg-surface border-indigo-500/40 text-accent-indigo backdrop-blur-md'
              : 'bg-surface border-rose-500/40 text-accent-rose backdrop-blur-md'
          }`}
        >
          {toastMessage.type === 'success' ? (
            <CheckCircle2 className="w-5 h-5 text-accent-indigo shrink-0" />
          ) : (
            <AlertCircle className="w-5 h-5 text-accent-rose shrink-0" />
          )}
          <span>{toastMessage.text}</span>
        </div>
      )}

      <main className="flex-grow max-w-7xl xl:max-w-screen-2xl w-full mx-auto px-4 sm:px-6 lg:px-8 2xl:px-10 py-8 space-y-8">
        {error && (
          <div className="p-6 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-accent-rose flex flex-col sm:flex-row items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <AlertCircle className="w-6 h-6 text-accent-rose shrink-0" />
              <div>
                <h3 className="font-semibold text-sm">Backend API Connection Error</h3>
                <p className="text-xs text-accent-rose/80">{error}</p>
              </div>
            </div>
            <button
              onClick={fetchDossiers}
              className="px-4 py-2 rounded-xl bg-rose-500 text-white text-xs font-semibold hover:bg-rose-600 transition-all flex items-center gap-2 cursor-pointer shrink-0"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Retry Connection</span>
            </button>
          </div>
        )}

        {/* HERO, METRICS & FILTERS */}
        <DossierFilters
          totalCount={candidates.length}
          strongHiresCount={strongHiresCount}
          hiresCount={hiresCount}
          avgScore={avgScore}
          searchQuery={searchQuery}
          setSearchQuery={setSearchQuery}
          selectedStatusFilter={selectedStatusFilter}
          setSelectedStatusFilter={setSelectedStatusFilter}
          selectedRecFilter={selectedRecFilter}
          setSelectedRecFilter={setSelectedRecFilter}
          selectedDeptFilter={selectedDeptFilter}
          setSelectedDeptFilter={setSelectedDeptFilter}
          isExporting={isExporting}
          onExport={handleExportDossiers}
          onDownloadPdf={handleDownloadPdf}
          onOpenInvite={() => setShowInviteModal(true)}
          onOpenWebhookModal={() => setWebhookModalOpen(true)}
        />

        {/* TABLE COMPONENT */}
        <DossierTable
          candidates={filteredCandidates}
          loading={loading}
          onSelectCandidate={setSelectedCandidate}
          onReschedule={setRescheduleCandidate}
        />
      </main>

      {/* MODALS */}
      <DossierScorecardModal
        candidate={selectedCandidate}
        onClose={() => setSelectedCandidate(null)}
        onDecision={async (id, decision, cand, sessId) => {
          const success = await handleCandidateDecision(id, decision, cand, sessId);
          if (success) setSelectedCandidate(null);
          return success;
        }}
        updatingDecision={updatingDecision}
      />

      <DossierInviteModal
        isOpen={showInviteModal}
        onClose={() => setShowInviteModal(false)}
        jobProfiles={jobProfiles}
        onSuccess={fetchDossiers}
      />

      <DossierRescheduleModal
        candidate={rescheduleCandidate}
        onClose={() => setRescheduleCandidate(null)}
        onSuccess={() => fetchDossiers()}
      />

      <DossierWebhookModal
        isOpen={webhookModalOpen}
        onClose={() => setWebhookModalOpen(false)}
      />
    </div>
  );
}
