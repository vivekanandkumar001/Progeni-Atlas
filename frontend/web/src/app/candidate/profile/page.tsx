'use client';

import React, { useState, useCallback } from 'react';
import { CheckCircle2, AlertCircle } from 'lucide-react';
import { DashboardHeader } from '@/components/dashboard/DashboardHeader';
import { Skeleton, SkeletonStatCards } from '@/components/ui';
import { useCandidateProfileData } from '@/lib/hooks/useCandidateProfileData';
import { useWebRTCDiagnostics } from '@/lib/hooks/useWebRTCDiagnostics';
import {
  ProfileHeroBanner,
  PersonalAcademicCard,
  SkillsTagsCard,
  SocialHandlesCard,
  ResumeStorageCard,
  WebRTCPreflightCard,
  AccountSecurityCard,
  BiometricPrivacyCard,
} from '@/components/candidate-profile';

export default function CandidateProfilePage() {
  const [toastMessage, setToastMessage] = useState<{
    text: string;
    type: 'success' | 'error';
  } | null>(null);

  const showToast = useCallback((text: string, type: 'success' | 'error' = 'success') => {
    setToastMessage({ text, type });
    setTimeout(() => setToastMessage(null), 4000);
  }, []);

  const {
    profile,
    loadError,
    emailVerified,
    loading,
    saving,
    suggestedSkills,
    isUploadingResume,
    handleInputChange,
    handleSaveProfile,
    handleAddSkill,
    handleRemoveSkill,
    handleResumeFileSelect,
  } = useCandidateProfileData({ onToast: showToast });

  const {
    diagRunning,
    micStatus,
    camStatus,
    latencyMs,
    audioLevel,
    videoRef,
    runHardwareDiagnostics,
  } = useWebRTCDiagnostics({
    email: profile.email,
    onToast: showToast,
  });

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans selection:bg-cyan-500 selection:text-slate-950">
      <DashboardHeader />

      {/* Floating Toast Notification */}
      {toastMessage && (
        <div
          className={`fixed top-20 right-4 z-50 px-4 py-3 rounded-xl border shadow-xl flex items-center gap-3 text-sm font-medium transition-all animate-bounce ${
            toastMessage.type === 'success'
              ? 'bg-surface border-cyan-500/40 text-accent-cyan backdrop-blur-md'
              : 'bg-surface border-rose-500/40 text-accent-rose backdrop-blur-md'
          }`}
        >
          {toastMessage.type === 'success' ? (
            <CheckCircle2 className="w-5 h-5 text-accent-cyan shrink-0" />
          ) : (
            <AlertCircle className="w-5 h-5 text-accent-rose shrink-0" />
          )}
          <span>{toastMessage.text}</span>
        </div>
      )}

      {/* Main Container */}
      <main className="flex-grow max-w-7xl xl:max-w-screen-2xl w-full mx-auto px-4 sm:px-6 lg:px-8 2xl:px-10 py-8 space-y-8">
        {loadError && (
          <div className="rounded-2xl bg-surface border border-rose-500/30 p-4 text-sm text-accent-rose">
            {loadError}
          </div>
        )}

        {loading ? (
          <div aria-hidden="true" className="space-y-8">
            <div className="rounded-2xl border border-line bg-surface p-6 sm:p-8 flex flex-col sm:flex-row sm:items-center justify-between gap-6">
              <div className="flex items-center gap-4">
                <Skeleton className="h-16 w-16 rounded-2xl shrink-0" />
                <div className="space-y-2">
                  <Skeleton className="h-6 w-48" />
                  <Skeleton className="h-3.5 w-64" />
                </div>
              </div>
              <Skeleton className="h-10 w-36 rounded-xl shrink-0" />
            </div>
            <SkeletonStatCards count={2} className="grid grid-cols-1 lg:grid-cols-3 gap-8" />
          </div>
        ) : (
          <>
            {profile.isDemoProfile && (
              <div className="rounded-2xl bg-surface border border-accent-amber/35 p-4 text-sm text-ink flex items-start gap-3">
                <AlertCircle className="w-4 h-4 shrink-0 text-accent-amber mt-0.5" />
                <div>
                  <p className="font-bold text-accent-amber">Demo profile</p>
                  <p className="text-xs text-ink-muted mt-0.5">
                    Seeded biography and social links are hidden because they are not your details. Replace them with your own information before using this profile in an assessment.
                  </p>
                </div>
              </div>
            )}

            {/* Hero Branding & Profile Banner */}
            <ProfileHeroBanner
              profile={profile}
              loading={loading}
              emailVerified={emailVerified}
              loadError={loadError}
              saving={saving}
              onSave={handleSaveProfile}
            />

        {/* 2-Column Grid System */}
        <form onSubmit={handleSaveProfile} className="grid grid-cols-1 lg:grid-cols-3 gap-8">
          {/* Left Column: Personal, Academic, Skills & Social Links */}
          <div className="lg:col-span-2 space-y-8">
            <PersonalAcademicCard profile={profile} onChange={handleInputChange} />

            <SkillsTagsCard
              skills={profile.skillsSummary}
              suggestedSkills={suggestedSkills}
              saving={saving}
              onAddSkill={handleAddSkill}
              onRemoveSkill={handleRemoveSkill}
            />

            <SocialHandlesCard
              githubUrl={profile.githubUrl}
              linkedinUrl={profile.linkedinUrl}
              portfolioUrl={profile.portfolioUrl}
              onChange={handleInputChange}
            />
          </div>

          {/* Right Column: Resume Storage, WebRTC Preflight & Account Security */}
          <div className="space-y-8">
            <ResumeStorageCard
              resume={profile.resume}
              isUploading={isUploadingResume}
              onFileSelect={handleResumeFileSelect}
            />

            <WebRTCPreflightCard
              camStatus={camStatus}
              micStatus={micStatus}
              latencyMs={latencyMs}
              audioLevel={audioLevel}
              diagRunning={diagRunning}
              videoRef={videoRef}
              onRunDiagnostics={runHardwareDiagnostics}
            />

            <AccountSecurityCard
              email={profile.email}
              emailVerified={emailVerified}
            />

            <BiometricPrivacyCard onToast={showToast} />
          </div>
        </form>
          </>
        )}
      </main>
    </div>
  );
}
