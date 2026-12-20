import type { Metadata } from 'next';
import type { ReactNode } from 'react';

export const metadata: Metadata = {
  title: 'About',
  description:
    'The mission, evaluation principles, and engineering pillars behind Progeni Atlas: autonomous technical interviews with evidence-backed scoring.',
  alternates: {
    canonical: 'https://atlas.progeni.live/about',
  },
  openGraph: {
    title: 'About',
    description:
      'The mission, evaluation principles, and engineering pillars behind Progeni Atlas: autonomous technical interviews with evidence-backed scoring.',
    url: 'https://atlas.progeni.live/about',
  },
};

/**
 * Metadata-only layout. `/about` is a Client Component page (lucide icons need
 * a client boundary) and client components cannot export `metadata`, so SEO
 * fields live here in a server layout instead.
 */
export default function AboutLayout({ children }: { children: ReactNode }) {
  return <>{children}</>;
}
