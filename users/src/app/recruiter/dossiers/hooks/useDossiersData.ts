import { useState, useEffect, useCallback, useMemo } from 'react';
import { apiFetch } from '@/lib/api';
import { useToast } from '@/lib/hooks/useToast';
import { getStudentStatus } from '@/lib/recruiter-dashboard';
import type { CandidateDossier } from '@/app/recruiter/dashboard/dashboard-types';

export function useDossiersData() {
  const [candidates, setCandidates] = useState<CandidateDossier[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [jobProfiles, setJobProfiles] = useState<Array<{ id: string; title: string }>>([]);

  // Filter States
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedRecFilter, setSelectedRecFilter] = useState<string>('all');
  const [selectedDeptFilter, setSelectedDeptFilter] = useState<string>('all');
  const [selectedStatusFilter, setSelectedStatusFilter] = useState<string>('all');

  // Operation States
  const [isExporting, setIsExporting] = useState(false);
  const [updatingDecision, setUpdatingDecision] = useState(false);
  const { showToast } = useToast();

  const fetchDossiers = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const [res, jobsRes] = await Promise.all([
        apiFetch('/api/recruiter/dossiers', { credentials: 'include' }),
        apiFetch('/api/recruiter/jobs', { credentials: 'include' }),
      ]);
      if (jobsRes.ok) {
        const jobs = await jobsRes.json();
        setJobProfiles(Array.isArray(jobs) ? jobs.map((j: { id: string; title: string }) => ({ id: j.id, title: j.title })) : []);
      }
      if (res.ok) {
        const data = await res.json();
        if (data.candidates) setCandidates(data.candidates);
      } else {
        throw new Error(`HTTP error ${res.status}`);
      }
    } catch (err: any) {
      console.warn('Dossiers API connection warning:', err);
      setCandidates([]);
      setError('Failed to connect to recruiter dossiers API. Please ensure the backend server is running.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDossiers();
  }, [fetchDossiers]);

  // Filter Logic
  const filteredCandidates = useMemo(() => {
    return candidates.filter((c) => {
      const matchesSearch =
        c.name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        c.email?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        c.targetPosition?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        c.skills?.some((s) => s?.toLowerCase().includes(searchQuery.toLowerCase()));

      const matchesRec = selectedRecFilter === 'all' || c.recommendation === selectedRecFilter;
      const matchesDept = selectedDeptFilter === 'all' || c.department === selectedDeptFilter;
      const matchesStatus = selectedStatusFilter === 'all' || getStudentStatus(c) === selectedStatusFilter;

      return matchesSearch && matchesRec && matchesDept && matchesStatus;
    });
  }, [candidates, searchQuery, selectedRecFilter, selectedDeptFilter, selectedStatusFilter]);

  // Aggregate Metrics
  const strongHiresCount = useMemo(() => candidates.filter((c) => c.recommendation === 'STRONG_HIRE').length, [candidates]);
  const hiresCount = useMemo(() => candidates.filter((c) => c.recommendation === 'HIRE').length, [candidates]);
  const evaluatedCandidates = useMemo(() => candidates.filter((c) => c.aiMatchScore != null), [candidates]);
  const avgScore = useMemo(() => {
    return evaluatedCandidates.length > 0
      ? Math.round(evaluatedCandidates.reduce((acc, curr) => acc + (curr.aiMatchScore ?? 0), 0) / evaluatedCandidates.length)
      : null;
  }, [evaluatedCandidates]);

  const handleExportDossiers = async (format: 'xlsx' | 'csv' = 'xlsx') => {
    try {
      setIsExporting(true);
      const url = `/api/recruiter/dossiers/export?format=${format}`;
      const res = await apiFetch(url, { method: 'GET' });
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.error || 'Failed to export candidate dossiers');
      }
      const blob = await res.blob();
      const downloadUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = downloadUrl;
      const dateStr = new Date().toISOString().split('T')[0];
      a.download = `progeni_atlas_candidates_${dateStr}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(downloadUrl);
      showToast(`Candidate dossiers exported as ${format.toUpperCase()} successfully!`, 'success');
    } catch (err: any) {
      showToast(err.message || 'Export failed', 'error');
    } finally {
      setIsExporting(false);
    }
  };

  const handleCandidateDecision = async (
    candidateId: string,
    decision: string,
    selectedCandidate: CandidateDossier | null,
    sessionId?: string
  ) => {
    try {
      setUpdatingDecision(true);
      const res = await apiFetch(`/api/recruiter/candidates/${candidateId}/decision`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          decision,
          sessionId,
          candidateEmail: selectedCandidate?.email,
          candidateName: selectedCandidate?.name,
          role: selectedCandidate?.targetPosition,
          notes: decision === 'rejected' ? 'Application reviewed by hiring committee' : 'Shortlisted for technical round',
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || 'Failed to update candidate status', 'error');
        return false;
      }
      showToast(data.message || `Candidate status updated to ${decision}!`, 'success');
      fetchDossiers();
      return true;
    } catch {
      showToast('Failed to record candidate decision', 'error');
      return false;
    } finally {
      setUpdatingDecision(false);
    }
  };

  return {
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
  };
}
