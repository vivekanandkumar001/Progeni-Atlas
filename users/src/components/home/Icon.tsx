'use client';

import {
  ArrowRight,
  BarChart3,
  BrainCircuit,
  Building2,
  CheckCircle2,
  Code2,
  FileText,
  Mic2,
  ShieldCheck,
  Sparkles,
  Video,
} from 'lucide-react';

const ICONS = {
  'arrow-right': ArrowRight,
  chart: BarChart3,
  brain: BrainCircuit,
  building: Building2,
  check: CheckCircle2,
  code: Code2,
  file: FileText,
  mic: Mic2,
  shield: ShieldCheck,
  sparkles: Sparkles,
  video: Video,
} as const;

export type IconName = keyof typeof ICONS;

/**
 * Tiny client boundary for icons on otherwise static server-rendered pages.
 * lucide-react calls createContext(), so importing it directly into a React
 * Server Component throws at render time.
 */
export function Icon({ name, className }: { name: IconName; className?: string }) {
  const Component = ICONS[name];
  return <Component className={className} aria-hidden="true" />;
}
