import type { Metadata } from 'next';
import type { ReactNode } from 'react';

const TITLE = 'AI Interview & Assessment Platform';
const DESCRIPTION =
  'One link runs the AI video interview, browser coding and system design, with timed aptitude tests and practice drills alongside it. Disclosed integrity counters, rubric scoring and PDF or ATS export.';

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: {
    canonical: 'https://atlas.progeni.live/services',
  },
  openGraph: {
    title: TITLE,
    description: DESCRIPTION,
    url: 'https://atlas.progeni.live/services',
  },
};

/** Metadata-only layout — see about/layout.tsx for rationale. */
export default function ServicesLayout({ children }: { children: ReactNode }) {
  return <>{children}</>;
}
