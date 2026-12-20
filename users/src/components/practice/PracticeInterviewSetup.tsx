'use client';

import React, { useState, useEffect, useRef } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import {
  Briefcase,
  FileText,
  UploadCloud,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  Loader2,
  X,
  FileUp,
  FileCheck,
  Building,
  Zap,
  Target,
  Lightbulb,
  ShieldCheck,
  Cpu,
  Clock,
  ChevronDown } from 'lucide-react';
import {
  apiFetch,
  fetchCandidateResumes,
  fetchPracticeJobRoles,
  createPracticeInterview,
  suggestPracticeJobDescription,
  uploadCandidateResumeFile,
  isValidSessionId,
  formatBytes,
  type CandidateResume,
} from '@/lib/api';
import { formatCredits } from '@/lib/billing';

type JdMode = 'paste' | 'upload';

// Practice sessions are fixed-length (matches "10-Minute Fixed Drill" copy everywhere).
const PRACTICE_MINUTES = 10;

// Only used if the backend dropdown source (live postings + past roles) returns
// nothing, so the picker is never empty. The list itself is data-driven.
const FALLBACK_JOB_ROLES = [
  'Senior Full-Stack Engineer',
  'Full-Stack Engineer',
  'Backend Engineer',
  'Frontend Engineer',
  'Software Engineer',
  'Data Engineer',
  'Data Scientist',
  'ML Engineer',
  'QA Engineer',
  'DevOps Engineer',
  'Cloud Engineer',
  'Security Engineer',
  'Mobile Developer',
  'Technical Lead',
  'Software Architect',
  'Product Manager',
  'Data Analyst',
];

export function PracticeInterviewSetup() {
  const router = useRouter();

  // Mode: Paste or Upload
  const [jdMode, setJdMode] = useState<JdMode>('paste');
  const [pastedJd, setPastedJd] = useState('');
  const [jdFile, setJdFile] = useState<File | null>(null);

  // Job Role
  const [jobRole, setJobRole] = useState('');
  const [roleOptions, setRoleOptions] = useState<string[]>([]);
  const [roleOpen, setRoleOpen] = useState(false);
  const [roleHighlight, setRoleHighlight] = useState(-1);

  // JD suggestion
  const [isSuggestingJd, setIsSuggestingJd] = useState(false);
  const [jdSuggestion, setJdSuggestion] = useState<{ source: string; title: string | null; company: string | null } | null>(null);
  const [jdSuggestionError, setJdSuggestionError] = useState<string | null>(null);

  // Candidate Resume State
  const [resumes, setResumes] = useState<CandidateResume[] | null>(null);
  const [loadingResume, setLoadingResume] = useState(true);
  const [resumeReloadToken, setResumeReloadToken] = useState(0);
  const [uploadingResume, setUploadingResume] = useState(false);
  const [resumeUploadError, setResumeUploadError] = useState<string | null>(null);
  const resumeInputRef = useRef<HTMLInputElement>(null);

  // Wallet / Balance State — nothing is assumed when the API has not answered.
  const [walletBalance, setWalletBalance] = useState<number | null>(null);
  const [ratePerMinCredits, setRatePerMinCredits] = useState<number | null>(null);
  const [loadingWallet, setLoadingWallet] = useState(true);

  // Submission State
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [attemptedStart, setAttemptedStart] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const roleBoxRef = useRef<HTMLDivElement>(null);

  // Fetch candidate's wallet balance
  useEffect(() => {
    let isMounted = true;
    async function loadWallet() {
      try {
        setLoadingWallet(true);
        const res = await apiFetch('/api/billing/wallet');
        if (res.ok) {
          const data = await res.json();
          if (isMounted && data.success && data.wallet) {
            // Rate is read from the live wallet payload — never hardcode what we charge.
            const rate = Number(
              data.wallet.ratePerMinuteCredits ?? data.wallet.rate_per_minute_credits
            );
            setRatePerMinCredits(Number.isFinite(rate) && rate > 0 ? rate : null);

            const rawBalance = data.wallet.availableCredits;
            const balance = rawBalance == null ? Number.NaN : Number(rawBalance);
            setWalletBalance(Number.isFinite(balance) ? Math.max(0, balance) : null);
          }
        }
      } catch (err) {
        console.error('[PracticeSetup] Wallet API error:', err);
        // Do not fabricate a balance on failure — the server enforces the
        // real balance at session creation (402 INSUFFICIENT_CREDITS).
        setWalletBalance(null);
      } finally {
        if (isMounted) setLoadingWallet(false);
      }
    }
    void loadWallet();
    return () => {
      isMounted = false;
    };
  }, []);

  // Fetch candidate's existing resume on mount
  useEffect(() => {
    let isMounted = true;
    async function loadResume() {
      setLoadingResume(true);
      const data = await fetchCandidateResumes();
      if (!isMounted) return;
      if (data === null) {
        setResumes(null);
      } else {
        setResumes(data);
      }
      setLoadingResume(false);
    }
    void loadResume();
    return () => {
      isMounted = false;
    };
  }, [resumeReloadToken]);

  // Load real role suggestions for the dropdown (live postings + past roles).
  useEffect(() => {
    let isMounted = true;
    async function loadRoles() {
      const roles = await fetchPracticeJobRoles();
      if (!isMounted) return;
      setRoleOptions(roles);
    }
    void loadRoles();
    return () => {
      isMounted = false;
    };
  }, []);

  // Close the role suggestion list when clicking outside the field.
  useEffect(() => {
    if (!roleOpen) return;
    function onDocMouseDown(event: MouseEvent) {
      if (roleBoxRef.current && !roleBoxRef.current.contains(event.target as Node)) {
        setRoleOpen(false);
      }
    }
    document.addEventListener('mousedown', onDocMouseDown);
    return () => document.removeEventListener('mousedown', onDocMouseDown);
  }, [roleOpen]);

  const roleSuggestions = roleOptions.length > 0 ? roleOptions : FALLBACK_JOB_ROLES;

  // Filter the suggestions against what the candidate typed. Free typing is
  // always allowed; the list only helps, it never forces a choice.
  const filteredRoles = (() => {
    const query = jobRole.trim().toLowerCase();
    if (!query) return roleSuggestions;
    return roleSuggestions.filter((role) => role.toLowerCase().includes(query));
  })();

  const activeRoleIndex =
    roleHighlight >= 0 && roleHighlight < filteredRoles.length ? roleHighlight : -1;

  // Derived billing figures — driven by the live wallet rate, never hardcoded.
  const costPerInterview =
    ratePerMinCredits !== null ? Math.max(0, ratePerMinCredits * PRACTICE_MINUTES) : null;
  const rateLabel =
    ratePerMinCredits !== null ? Number(ratePerMinCredits.toFixed(2)).toString() : null;

  // Determine active parsed resume
  const activeResume = resumes?.find(
    (r) => r.is_active && (r.status === 'PARSED' || r.status === 'UPLOADED')
  ) || resumes?.[0];

  const hasUsableResume = Boolean(activeResume);

  // Validate inputs without inventing a balance or charging rate.
  const isZeroBalance = walletBalance !== null && walletBalance <= 0;
  const isLowBalance =
    walletBalance !== null &&
    costPerInterview !== null &&
    walletBalance > 0 &&
    walletBalance < costPerInterview;
  const isJdValid = jdMode === 'paste' ? pastedJd.trim().length >= 20 : Boolean(jdFile);
  const isRoleValid = jobRole.trim().length >= 2;
  const canStart =
    isJdValid &&
    isRoleValid &&
    !isSubmitting &&
    !loadingWallet &&
    !isZeroBalance &&
    !isLowBalance;
  const showRoleError = attemptedStart && !isRoleValid;
  const showJdError = attemptedStart && !isJdValid;
  const showBalanceError = attemptedStart && (isZeroBalance || isLowBalance);

  // Role combobox handlers (free typing + anchored suggestion list).
  const selectRole = (role: string) => {
    setJobRole(role);
    setRoleOpen(false);
    setRoleHighlight(-1);
  };

  const handleRoleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!roleOpen) {
        setRoleOpen(true);
        setRoleHighlight(filteredRoles.length > 0 ? 0 : -1);
        return;
      }
      setRoleHighlight((prev) => (filteredRoles.length === 0 ? -1 : (prev + 1) % filteredRoles.length));
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!roleOpen) {
        setRoleOpen(true);
        setRoleHighlight(filteredRoles.length > 0 ? filteredRoles.length - 1 : -1);
        return;
      }
      setRoleHighlight((prev) =>
        filteredRoles.length === 0
          ? -1
          : prev <= 0
          ? filteredRoles.length - 1
          : prev - 1
      );
      return;
    }
    if (e.key === 'Enter') {
      if (roleOpen) {
        e.preventDefault();
        if (activeRoleIndex >= 0) selectRole(filteredRoles[activeRoleIndex]);
        else setRoleOpen(false);
      }
      return;
    }
    if (e.key === 'Escape') {
      if (roleOpen) {
        e.preventDefault();
        setRoleOpen(false);
      }
      return;
    }
    if (e.key === 'Tab') {
      setRoleOpen(false);
    }
  };

  // File selection handler
  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      const validExtensions = ['.pdf', '.doc', '.docx', '.txt'];
      const fileExt = '.' + file.name.split('.').pop()?.toLowerCase();
      if (!validExtensions.includes(fileExt)) {
        setSubmitError('Supported formats: PDF, DOC, DOCX, TXT');
        return;
      }
      setSubmitError(null);
      setJdFile(file);
    }
  };

  const handleClearFile = () => {
    setJdFile(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleSuggestJd = async () => {
    if (jobRole.trim().length < 2) {
      setJdSuggestionError('Enter a job title first so the description can be tailored.');
      setJdSuggestion(null);
      return;
    }

    setIsSuggestingJd(true);
    setJdSuggestionError(null);
    setJdSuggestion(null);

    try {
      const result = await suggestPracticeJobDescription(jobRole.trim());
      setPastedJd(result.job_description || '');
      setJdMode('paste');
      setJdFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      setJdSuggestion({
        source: result.source,
        title: result.job_title || jobRole.trim(),
        company: result.company_name || null,
      });
      setSubmitError(null);
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : 'Could not generate a job description right now. Please try again.';
      setJdSuggestionError(message);
    } finally {
      setIsSuggestingJd(false);
    }
  };

  // Direct resume upload from the setup card (same endpoint as the profile page).
  const handleResumeUpload = async (file: File) => {
    setResumeUploadError(null);
    const ext = '.' + (file.name.split('.').pop() || '').toLowerCase();
    if (!['.pdf', '.doc', '.docx'].includes(ext)) {
      setResumeUploadError('Supported formats: PDF, DOC, DOCX.');
      return;
    }
    if (file.size === 0) {
      setResumeUploadError('The selected file is empty.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setResumeUploadError('Resume must be 5 MB or smaller.');
      return;
    }
    setUploadingResume(true);
    try {
      await uploadCandidateResumeFile(file);
      setResumeReloadToken((n) => n + 1);
    } catch (err) {
      setResumeUploadError(
        err instanceof Error ? err.message : 'Resume upload failed. Please try again.'
      );
    } finally {
      setUploadingResume(false);
    }
  };

  // Start interview submission
  const handleStartInterview = async (e: React.FormEvent) => {
    e.preventDefault();
    setAttemptedStart(true);
    if (!canStart) {
      setSubmitError(null);
      return;
    }

    try {
      setIsSubmitting(true);
      setSubmitError(null);

      const payload = {
        job_role: jobRole.trim(),
        job_description: jdMode === 'paste' ? pastedJd.trim() : undefined,
        file: jdMode === 'upload' && jdFile ? jdFile : undefined,
      };

      const result = await createPracticeInterview(payload);

      if (result && isValidSessionId(result.session_id)) {
        const targetUrl = result.target_url || `/candidate/interview/${result.session_id}/lobby`;
        router.push(targetUrl);
      } else {
        throw new Error('Interview created but no session ID was returned.');
      }
    } catch (err) {
      console.error('[PracticeSetup] Failed to start practice interview:', err);
      setSubmitError(
        err instanceof Error
          ? err.message
          : 'Unable to start practice interview. Please check your connection and try again.'
      );
      setIsSubmitting(false);
    }
  };

  return (
    <div className="w-full space-y-6">
      {/* Global Error Banner */}
      {submitError && (
        <div className="p-4 rounded-2xl bg-accent-rose/10 border border-accent-rose/30 text-accent-rose flex items-start gap-3.5 shadow-lg animate-in fade-in slide-in-from-top-2 duration-200">
          <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5" />
          <div className="text-sm">
            <p className="font-bold">Unable to initiate practice interview session</p>
            <p className="mt-0.5 text-xs opacity-90">{submitError}</p>
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------- MAIN FORM GRID */}
      <form onSubmit={handleStartInterview} className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* LEFT COLUMN: SETUP INPUTS (8 Cols) */}
        <div className="lg:col-span-8">
          <div className="rounded-xl border border-line bg-surface">
          {/* STEP 1: TARGET JOB ROLE */}
          <section
            aria-labelledby="practice-step-1"
            className={`relative p-5 sm:p-6 space-y-5 ${
              roleOpen ? 'z-20' : 'z-0'
            }`}
          >
            <div className="flex items-start justify-between gap-3 sm:items-center">
              <div className="flex min-w-0 items-start gap-3 sm:items-center">
                <div className="w-9 h-9 flex-shrink-0 rounded-lg bg-surface-2 border border-line text-ink flex items-center justify-center text-sm font-semibold">
                  1
                </div>
                <div className="min-w-0">
                  <h2 id="practice-step-1" className="text-base font-semibold text-ink flex items-center gap-2">
                    <Briefcase className="w-4 h-4 flex-shrink-0 text-accent-blue" />
                    Target Job Role
                  </h2>
                  <p className="text-xs text-ink-muted mt-0.5">
                    Specify the position or level you are practicing for.
                  </p>
                </div>
              </div>

              {jobRole.trim().length >= 2 && (
                <span className="hidden sm:inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-accent-emerald/10 text-accent-emerald border border-accent-emerald/20">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Role Defined
                </span>
              )}
            </div>

            <div>
              <label htmlFor="job-role-input" className="mb-2 block text-xs font-semibold text-ink">
                Job title / position <span className="font-normal text-ink-muted">(required)</span>
              </label>
              <div className="relative" ref={roleBoxRef}>
                <input
                  id="job-role-input"
                  type="text"
                  value={jobRole}
                  onChange={(e) => {
                    setJobRole(e.target.value);
                    setRoleOpen(true);
                    setRoleHighlight(-1);
                  }}
                  onFocus={() => setRoleOpen(true)}
                  onKeyDown={handleRoleKeyDown}
                  placeholder="Please enter target job role (e.g. Senior Full-Stack Engineer, Frontend Lead)..."
                  autoComplete="off"
                  role="combobox"
                  aria-expanded={roleOpen}
                  aria-controls="job-role-listbox"
                  aria-owns="job-role-listbox"
                  aria-autocomplete="list"
                  aria-invalid={showRoleError}
                  aria-describedby={showRoleError ? 'job-role-error' : undefined}
                  aria-activedescendant={activeRoleIndex >= 0 ? `job-role-option-${activeRoleIndex}` : undefined}
                  className="w-full rounded-lg bg-canvas border border-line pl-4 pr-12 py-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-line-strong focus:outline-none focus:border-accent-blue focus:bg-surface focus-visible:ring-2 focus-visible:ring-accent-blue/30 font-medium"
                />
                <button
                  type="button"
                  aria-label={roleOpen ? 'Hide job title suggestions' : 'Show job title suggestions'}
                  aria-expanded={roleOpen}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => {
                    setRoleOpen((prev) => !prev);
                    setRoleHighlight(-1);
                    document.getElementById('job-role-input')?.focus();
                  }}
                  className="absolute right-2 top-1/2 -translate-y-1/2 flex h-8 w-8 items-center justify-center rounded-xl text-ink-muted hover:text-ink hover:bg-surface-2 transition-colors"
                >
                  <ChevronDown
                    className={`w-4 h-4 transition-transform duration-200 ${roleOpen ? 'rotate-180' : ''}`}
                  />
                </button>

                {roleOpen && (
                  <div
                    id="job-role-listbox"
                    role="listbox"
                    aria-label="Job title suggestions"
                    className="absolute left-0 right-0 top-full z-30 mt-2 max-h-60 overflow-y-auto rounded-2xl border border-line bg-surface p-1.5 shadow-2xl"
                  >
                    {filteredRoles.length === 0 ? (
                      <div className="px-3 py-2.5 text-xs text-ink-muted leading-relaxed">
                        No preset roles match. Press <span className="font-semibold text-ink">Enter</span> or keep
                        typing to use “{jobRole.trim()}” as a custom title.
                      </div>
                    ) : (
                      <>
                        <div className="px-3 py-1.5 text-xs font-bold uppercase tracking-wider text-ink-muted">
                          Suggested roles
                        </div>
                        {filteredRoles.map((role, index) => (
                          <button
                            key={role}
                            type="button"
                            id={`job-role-option-${index}`}
                            role="option"
                            aria-selected={index === activeRoleIndex}
                            onMouseEnter={() => setRoleHighlight(index)}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => selectRole(role)}
                            className={`w-full rounded-xl px-3 py-2.5 text-left text-sm transition-colors ${
                              index === activeRoleIndex
                                ? 'bg-accent-blue/10 text-accent-blue font-semibold'
                                : 'text-ink hover:bg-canvas'
                            }`}
                          >
                            {role}
                          </button>
                        ))}
                      </>
                    )}
                  </div>
                )}
              </div>
              {showRoleError && (
                <p id="job-role-error" role="alert" className="mt-2 flex items-center gap-1.5 text-xs text-accent-amber">
                  <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
                  Enter or select a target job role to continue.
                </p>
              )}
            </div>
          </section>

          <div className="border-t border-line" />

          {/* STEP 2: JOB DESCRIPTION */}
          <section aria-labelledby="practice-step-2" className="p-5 sm:p-6 space-y-5">
            <div className="space-y-3">
              <div className="flex min-w-0 items-start gap-3 sm:items-center">
                <div className="w-9 h-9 flex-shrink-0 rounded-lg bg-surface-2 border border-line text-ink flex items-center justify-center text-sm font-semibold">
                  2
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 id="practice-step-2" className="text-base font-semibold text-ink flex items-center gap-2">
                      <FileText className="w-4 h-4 flex-shrink-0 text-accent-blue" />
                      Job Description
                    </h2>
                    <button
                      type="button"
                      onClick={handleSuggestJd}
                      disabled={jobRole.trim().length < 2 || isSuggestingJd}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                        jobRole.trim().length >= 2 && !isSuggestingJd
                          ? 'text-accent-blue hover:bg-accent-blue/10 cursor-pointer'
                          : 'text-ink-muted cursor-not-allowed'
                      }`}
                      title={jobRole.trim().length >= 2 ? 'Draft a realistic JD for this role' : 'Enter a job title first'}
                    >
                      {isSuggestingJd ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="w-3.5 h-3.5" />
                      )}
                      Suggest JD
                    </button>
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Paste the requirements or upload a job specification document.
                  </p>
                </div>
              </div>

              <div className="inline-flex w-full items-center rounded-lg border border-line bg-canvas p-1 sm:w-fit">
                <button
                  type="button"
                  onClick={() => setJdMode('paste')}
                  className={`flex-1 px-3.5 py-1.5 rounded-md text-xs font-semibold text-center transition-colors cursor-pointer sm:flex-none ${
                    jdMode === 'paste'
                      ? 'bg-surface text-ink border border-line'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  Paste Text
                </button>
                <button
                  type="button"
                  onClick={() => setJdMode('upload')}
                  className={`flex-1 px-3.5 py-1.5 rounded-md text-xs font-semibold transition-colors flex items-center justify-center gap-1.5 cursor-pointer sm:flex-none ${
                    jdMode === 'upload'
                      ? 'bg-surface text-ink border border-line'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  <UploadCloud className="w-3.5 h-3.5" />
                  Upload File
                </button>
              </div>
            </div>

            {/* Option A: Paste JD */}
            {jdMode === 'paste' && (
              <div className="space-y-3">
                <label htmlFor="job-description-input" className="block text-xs font-semibold text-ink">
                  Job description <span className="font-normal text-ink-muted">(required)</span>
                </label>

                <textarea
                  id="job-description-input"
                  aria-required="true"
                  value={pastedJd}
                  onChange={(e) => setPastedJd(e.target.value)}
                  placeholder="Please paste the full job description here (e.g. required technical skills, stack, responsibilities, years of experience)..."
                  rows={8}
                  aria-invalid={showJdError}
                  aria-describedby={showJdError ? 'job-description-error' : undefined}
                  className="w-full rounded-lg bg-canvas border border-line px-4 py-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-line-strong focus:outline-none focus:border-accent-blue focus:bg-surface focus-visible:ring-2 focus-visible:ring-accent-blue/30 resize-y font-mono leading-relaxed"
                />

                <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 text-xs text-ink-muted pt-1">
                  <span className="min-w-0">
                    {pastedJd.trim().length < 20 ? (
                      <span className="flex items-center gap-1 text-ink-muted">
                        <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" /> Minimum 20 characters for personalized questions.
                      </span>
                    ) : (
                      <span className="text-accent-emerald font-semibold flex items-center gap-1">
                        <CheckCircle2 className="w-3.5 h-3.5 flex-shrink-0" /> Ready for question synthesis ({pastedJd.trim().length} chars)
                      </span>
                    )}
                  </span>
                  <span className="font-mono text-xs whitespace-nowrap">{pastedJd.trim().length} characters</span>
                </div>

                {showJdError && (
                  <p id="job-description-error" role="alert" className="flex items-center gap-1.5 text-xs text-accent-amber">
                    <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
                    Provide at least 20 characters of job description, or upload a file.
                  </p>
                )}

                {jdSuggestion && (
                  <div className="flex items-start gap-2 rounded-xl bg-accent-blue/5 border border-accent-blue/20 px-3 py-2 text-xs text-ink-muted">
                    <Sparkles className="w-3.5 h-3.5 text-accent-blue flex-shrink-0 mt-0.5" />
                    <span>
                      {jdSuggestion.source === 'job_posting'
                        ? `Drafted from a live job posting${jdSuggestion.company ? ` at ${jdSuggestion.company}` : ''} for “${jdSuggestion.title}”. Review and edit before starting.`
                        : `AI-drafted for “${jdSuggestion.title}”. Review and edit before starting.`}
                    </span>
                  </div>
                )}

                {jdSuggestionError && (
                  <div className="flex items-start gap-2 rounded-xl bg-accent-rose/10 border border-accent-rose/25 px-3 py-2 text-xs text-accent-rose">
                    <AlertCircle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
                    <span>{jdSuggestionError}</span>
                  </div>
                )}
              </div>
            )}

            {/* Option B: Upload JD */}
            {jdMode === 'upload' && (
              <div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.doc,.docx,.txt"
                  onChange={handleFileChange}
                  className="hidden"
                  id="jd-file-upload"
                />

                {!jdFile ? (
                  <label
                    htmlFor="jd-file-upload"
                    className="border-2 border-dashed border-line hover:border-accent-blue/50 rounded-2xl p-8 flex flex-col items-center justify-center cursor-pointer transition-all hover:bg-canvas/50 group"
                  >
                    <div className="w-12 h-12 rounded-2xl bg-accent-blue/10 border border-accent-blue/20 text-accent-blue flex items-center justify-center mb-3 group-hover:scale-110 transition-transform">
                      <FileUp className="w-6 h-6" />
                    </div>
                    <p className="text-sm font-bold text-ink">
                      Click to upload or drag & drop Job Specification
                    </p>
                    <p className="text-xs text-ink-muted mt-1 font-medium">
                      Supports PDF, DOC, DOCX, TXT (up to 10 MB)
                    </p>
                  </label>
                ) : (
                  <div className="p-4 rounded-2xl bg-canvas flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <div className="w-10 h-10 flex-shrink-0 rounded-xl bg-accent-emerald/10 border border-accent-emerald/20 text-accent-emerald flex items-center justify-center">
                        <FileCheck className="w-5 h-5" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-bold text-ink break-all">{jdFile.name}</p>
                        <p className="text-xs text-ink-muted font-mono mt-0.5">
                          {formatBytes(jdFile.size)} • Document Attached
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={handleClearFile}
                      className="p-2 flex-shrink-0 rounded-xl text-ink-muted hover:text-accent-rose hover:bg-accent-rose/10 transition-colors"
                      title="Remove file"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                )}

                {showJdError && (
                  <p id="job-description-error" role="alert" className="mt-2 flex items-center gap-1.5 text-xs text-accent-amber">
                    <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
                    Upload a job description file to continue.
                  </p>
                )}
              </div>
            )}
          </section>

          <div className="border-t border-line" />

          {/* STEP 3: RESUME CONTEXT */}
          <section aria-labelledby="practice-step-3" className="p-5 sm:p-6 space-y-4">
            <div className="flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-start gap-3 sm:items-center">
                <div className="w-9 h-9 flex-shrink-0 rounded-lg bg-surface-2 border border-line text-ink flex items-center justify-center text-sm font-semibold">
                  3
                </div>
                <div className="min-w-0">
                  <h2 id="practice-step-3" className="text-base font-semibold text-ink flex items-center gap-2">
                    <Building className="w-4 h-4 flex-shrink-0 text-accent-blue" />
                    Candidate Resume Profile
                  </h2>
                  <p className="text-xs text-ink-muted mt-0.5">
                    Optional — your candidate profile personalizes questions against your career history.
                  </p>
                </div>
              </div>

              <div className="flex flex-shrink-0 items-center gap-3">
                <input
                  ref={resumeInputRef}
                  type="file"
                  accept=".pdf,.doc,.docx"
                  className="hidden"
                  aria-label="Upload resume"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) void handleResumeUpload(file);
                  }}
                />
                <button
                  type="button"
                  onClick={() => resumeInputRef.current?.click()}
                  disabled={uploadingResume}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs font-semibold text-accent-blue transition-colors hover:bg-accent-blue/10 disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
                >
                  {uploadingResume ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <UploadCloud className="w-3.5 h-3.5" />
                  )}
                  {hasUsableResume ? 'Replace' : 'Upload'}
                </button>
                <Link
                  href="/candidate/profile"
                  className="text-xs text-accent-blue hover:underline font-semibold flex items-center gap-1"
                >
                  Manage Profile
                </Link>
              </div>
            </div>

            {resumeUploadError && (
              <p className="flex items-center gap-1.5 text-xs text-accent-rose" role="alert">
                <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                {resumeUploadError}
              </p>
            )}

            {loadingResume ? (
              <div className="p-4 rounded-2xl bg-canvas flex items-center gap-3 animate-pulse">
                <div className="w-9 h-9 rounded-xl bg-surface-3" />
                <div className="space-y-1.5 flex-1">
                  <div className="h-4 bg-surface-3 rounded w-1/3" />
                  <div className="h-3 bg-surface-3 rounded w-1/4" />
                </div>
              </div>
            ) : hasUsableResume && activeResume ? (
              <div className="p-4 rounded-2xl bg-canvas flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-accent-emerald/10 border border-accent-emerald/20 text-accent-emerald flex items-center justify-center flex-shrink-0">
                    <ShieldCheck className="w-5 h-5" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <p className="text-sm font-bold text-ink break-all">{activeResume.file_name}</p>
                      <span className="px-2 py-0.5 rounded-full text-xs font-mono font-bold bg-accent-emerald/10 text-accent-emerald border border-accent-emerald/20">
                        ✓ ACTIVE RESUME LOADED
                      </span>
                    </div>
                    <p className="text-xs text-ink-muted mt-0.5">
                      Interview AI will cross-reference your experience against the target role.
                    </p>
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex items-start gap-3 rounded-xl border border-line bg-surface-2 p-4 text-ink">
                <ShieldCheck className="w-5 h-5 text-accent-blue flex-shrink-0 mt-0.5" />
                <div className="text-xs space-y-1">
                  <p className="font-semibold text-ink">Standard profile context active</p>
                  <p className="text-ink-muted leading-relaxed">
                    You can start this practice interview immediately! Uploading a resume in your profile adds deeper personalized follow-up questions.
                  </p>
                </div>
              </div>
            )}
          </section>

          <div className="border-t border-line" />

          {/* WALLET BALANCE ALERT BANNER */}
          {isZeroBalance ? (
            <div className="mx-5 mt-5 rounded-xl bg-amber-500/10 border border-amber-500/30 p-4 text-accent-amber flex items-start gap-3.5 sm:mx-6">
              <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-accent-amber" />
              <div className="flex-1 space-y-2">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <h4 className="text-sm font-bold text-ink flex items-center gap-2">
                    <span>Zero Wallet Balance</span>
                    <span className="text-xs font-mono px-2 py-0.5 rounded-md bg-amber-500/20 text-accent-amber border border-amber-500/30">
                      {formatCredits(0)}
                    </span>
                  </h4>
                </div>
                <p className="text-xs text-ink-muted leading-relaxed">
                  Add credits to your wallet before starting a practice interview. The balance is checked again when the session is created.
                </p>
                <div className="pt-1">
                  <Link
                    href="/candidate/wallet"
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-accent-blue text-white font-bold text-xs hover:bg-accent-blue/90 transition-all shadow-md shadow-accent-blue/20 cursor-pointer"
                  >
                    <Zap className="w-3.5 h-3.5" />
                    <span>Recharge Wallet Credits</span>
                  </Link>
                </div>
              </div>
            </div>
          ) : isLowBalance ? (
            <div className="mx-5 mt-5 rounded-xl bg-amber-500/10 border border-amber-500/30 p-4 text-accent-amber flex items-start gap-3.5 sm:mx-6">
              <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-accent-amber" />
              <div className="flex-1 space-y-2">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <h4 className="text-sm font-bold text-ink flex items-center gap-2">
                    <span>Low Wallet Balance</span>
                    <span className="text-xs font-mono px-2 py-0.5 rounded-md bg-amber-500/20 text-accent-amber border border-amber-500/30">
                      {formatCredits(walletBalance ?? 0)}
                    </span>
                  </h4>
                </div>
                <p className="text-xs text-ink-muted leading-relaxed">
                  A 10-minute session is estimated to cost {formatCredits(costPerInterview ?? 0)} at the current wallet rate. Your available balance is {formatCredits(walletBalance ?? 0)}. Add credits to cover the difference.
                </p>
                <div className="pt-1">
                  <Link
                    href="/candidate/wallet"
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-accent-blue text-white font-bold text-xs hover:bg-accent-blue/90 transition-all shadow-md shadow-accent-blue/20 cursor-pointer"
                  >
                    <Zap className="w-3.5 h-3.5" />
                    <span>Recharge Wallet Credits</span>
                  </Link>
                </div>
              </div>
            </div>
          ) : null}

          {/* PRIMARY CTA BAR */}
          <div className="flex flex-col items-center gap-3 p-5 sm:p-6">
            <div className="flex w-full items-center justify-between rounded-lg bg-surface-2 px-3 py-2 text-xs">
              <span className="text-ink-muted">
                {PRACTICE_MINUTES}-min session
                {rateLabel !== null ? ` @ ${rateLabel} credits/min` : ''}
              </span>
              <span className="font-semibold text-ink">
                {costPerInterview !== null ? formatCredits(costPerInterview) : 'Cost unavailable'}
              </span>
            </div>

            <button
              type="submit"
              disabled={!canStart}
              className={`w-full py-3.5 px-8 rounded-xl text-sm font-semibold transition-colors flex items-center justify-center gap-2.5 ${
                canStart
                  ? 'bg-accent-blue hover:bg-accent-blue-hover text-white cursor-pointer'
                  : 'bg-surface-2 text-ink-muted border border-line cursor-not-allowed'
              }`}
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-5 h-5 animate-spin" />
                  <span>Preparing your practice interview…</span>
                </>
              ) : (
                <span>Start Practice Interview</span>
              )}
            </button>

            {!canStart && !attemptedStart && !isSubmitting && (
              <p className="text-center text-xs text-ink-muted">
                {!isRoleValid
                  ? 'Add a target job role to continue.'
                  : !isJdValid
                  ? 'Add a job description (20+ characters or a file) to continue.'
                  : loadingWallet
                  ? 'Loading wallet details…'
                  : isZeroBalance
                  ? 'Recharge your wallet to start this interview.'
                  : isLowBalance
                  ? 'Wallet balance is below the estimated session cost.'
                  : ''}
              </p>
            )}

            {attemptedStart && !canStart && !isSubmitting && (
              <div className="w-full rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-accent-amber space-y-1" role="status">
                {showRoleError && <p>Enter or select a target job role.</p>}
                {showJdError && <p>Add a job description of at least 20 characters or upload a file.</p>}
                {loadingWallet && <p>Wallet details are still loading. Try again in a moment.</p>}
                {showBalanceError && (
                  <p>
                    {isZeroBalance
                      ? 'Add credits to your wallet before starting.'
                      : 'Add credits to cover the estimated session cost.'}
                  </p>
                )}
              </div>
            )}
          </div>
          </div>
        </div>

        {/* RIGHT COLUMN: SIDEBAR TIPS & SIMULATION GUIDE (4 Cols) */}
        <aside className="lg:col-span-4 space-y-6">
          {/* SIMULATION SUMMARY CARD */}
          <div className="bg-surface border border-line rounded-xl p-5 space-y-4">
            <h3 className="text-base font-bold text-ink flex items-center gap-2">
              <Cpu className="w-4 h-4 text-accent-blue" />
              Screening Room Specs
            </h3>

            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between gap-3 py-2 border-b border-line">
                <span className="text-ink-muted flex flex-shrink-0 items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-accent-blue" /> Format
                </span>
                <span className="font-semibold text-ink text-right">AI Practice Interview</span>
              </div>
              <div className="flex items-center justify-between gap-3 py-2 border-b border-line">
                <span className="text-ink-muted flex flex-shrink-0 items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-accent-blue" /> Session Duration
                </span>
                <span className="font-semibold text-accent-emerald text-right">10 Minutes (Fixed)</span>
              </div>
              <div className="flex items-center justify-between gap-3 py-2">
                <span className="text-ink-muted flex flex-shrink-0 items-center gap-1.5">
                  <Target className="w-3.5 h-3.5 text-accent-blue" /> Evaluation
                </span>
                <span className="font-semibold text-ink text-right">Rubric Scorecard</span>
              </div>
            </div>

            <div className="pt-2 rounded-2xl bg-canvas p-3 text-xs text-ink-muted leading-relaxed">
              💡 Your interview will adaptively probe technical competencies, system design, and behavioral scenarios tailored to your role.
            </div>
          </div>

          {/* PRO TIPS CARD */}
          <div className="bg-surface border border-line rounded-xl p-5 space-y-4">
            <h3 className="text-base font-bold text-ink flex items-center gap-2">
              <Lightbulb className="w-4 h-4 text-accent-amber" />
              Pro Practice Advice
            </h3>

            <ul className="space-y-3 text-xs text-ink-2">
              <li className="flex items-start gap-2.5">
                <div className="w-1.5 h-1.5 rounded-full bg-accent-blue mt-1.5 flex-shrink-0" />
                <span>Use the <strong>STAR Method</strong> (Situation, Task, Action, Result) for behavioral questions.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <div className="w-1.5 h-1.5 rounded-full bg-accent-blue mt-1.5 flex-shrink-0" />
                <span>Speak at a measured pace — the AI analyzes technical depth and delivery confidence.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <div className="w-1.5 h-1.5 rounded-full bg-accent-blue mt-1.5 flex-shrink-0" />
                <span>When writing code or solving architecture problems, explain your reasoning out loud.</span>
              </li>
            </ul>
          </div>
        </aside>
      </form>
    </div>
  );
}