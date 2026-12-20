import type { Metadata } from 'next';
import type { ReactNode } from 'react';

const TITLE = 'Inside a Progeni assessment';
const DESCRIPTION =
  'Video interviews, live coding, system design, aptitude tests and evidence-linked scorecards on one candidate record. Sample previews, clearly labelled.';

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: {
    canonical: 'https://atlas.progeni.live/portfolio',
  },
  openGraph: {
    title: TITLE,
    description: DESCRIPTION,
    url: 'https://atlas.progeni.live/portfolio',
  },
};

/** Metadata-only layout — see about/layout.tsx for rationale. */
export default function PortfolioLayout({ children }: { children: ReactNode }) {
  return <>{children}</>;
}
