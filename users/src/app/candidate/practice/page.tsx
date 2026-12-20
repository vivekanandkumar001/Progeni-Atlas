import { Suspense } from 'react';
import { Metadata } from 'next';
import { DashboardHeader } from '@/components/dashboard/DashboardHeader';
import { PracticeLabClient } from '@/components/practice/PracticeLabClient';

export const metadata: Metadata = {
  title: 'AI Practice Suite',
  description: 'Practice live AI-powered technical interviews and interactive drills tailored to your target job and skills.',
};

export default function CandidatePracticePage() {
  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
      <DashboardHeader />

      <main className="flex-1 w-full max-w-7xl xl:max-w-screen-2xl mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8 2xl:px-10">
        <Suspense fallback={<div className="p-12 text-center text-xs text-ink-muted">Loading practice…</div>}>
          <PracticeLabClient />
        </Suspense>
      </main>
    </div>
  );
}
