import {
  Activity,
  Award,
  BarChart3,
  BookOpen,
  Brain,
  Briefcase,
  Building2,
  ClipboardList,
  Coins,
  CreditCard,
  Database,
  FileText,
  Flag,
  Inbox,
  Mail,
  LayoutDashboard,
  LifeBuoy,
  Lock,
  Settings,
  ShieldCheck,
  Sparkles,
  Users,
  Video,
  type LucideIcon,
} from 'lucide-react';

export type SuperAdminNavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  description: string;
};

export type SuperAdminNavGroup = {
  title: string;
  items: SuperAdminNavItem[];
};

export const SUPER_ADMIN_NAV: SuperAdminNavGroup[] = [
  {
    title: 'Operations',
    items: [
      { label: 'Overview', href: '/super-admin', icon: LayoutDashboard, description: 'Platform aggregates and live service availability' },
      { label: 'Organizations', href: '/super-admin/organizations', icon: Building2, description: 'Tenants, provisioning and tenant status' },
      { label: 'Users & Accounts', href: '/super-admin/users', icon: Users, description: 'Candidate, recruiter and admin accounts' },
      { label: 'Roles & Permissions', href: '/super-admin/roles', icon: ShieldCheck, description: 'RBAC matrix, role hierarchy and action policy' },
      { label: 'Jobs & Interviews', href: '/super-admin/interviews', icon: Video, description: 'Platform-wide interview oversight' },
      { label: 'Aptitude & Question Bank', href: '/super-admin/aptitude', icon: Brain, description: 'Cognitive screening attempts, question-bank health, exposure and integrity' },
      { label: 'Company Careers', href: '/super-admin/careers', icon: Briefcase, description: 'Progeni Atlas internal job openings and candidate applications' },
    ],
  },
  {
    title: 'Packages',
    items: [
      { label: 'Packages', href: '/super-admin/packages', icon: CreditCard, description: 'Versioned packages with pricing, seat allocations and billing periods' },
      { label: 'Free Quota Policy', href: '/super-admin/free-quota', icon: ShieldCheck, description: 'Platform-wide free demo quota with deterministic precedence rules' },
    ],
  },
  {
    title: 'Platform',
    items: [
      { label: 'AI Configuration', href: '/super-admin/ai-config', icon: Sparkles, description: 'Providers, models and rubric governance' },
      { label: 'Skills & Practice Catalog', href: '/super-admin/catalog', icon: BookOpen, description: 'Manage candidate skill taxonomy and practice drills without deployment' },
      { label: 'Billing & Usage Center', href: '/super-admin/billing', icon: CreditCard, description: 'Enterprise wallets, metering, ledger & invoices' },
      { label: 'Cost & Spend', href: '/super-admin/cost-insights', icon: Coins, description: 'Provider spend, LLM unit economics & rate card governance' },
      { label: 'Usage & Analytics', href: '/super-admin/usage', icon: BarChart3, description: 'Interview throughput and platform usage' },
      { label: 'System Health', href: '/super-admin/system-health', icon: Activity, description: 'Dependency availability and integrations' },
      { label: 'Platform Settings', href: '/super-admin/settings', icon: Settings, description: 'Limits, proctoring and security policy' },
      { label: 'Feature Flags', href: '/super-admin/feature-flags', icon: Flag, description: 'Kill switches and rollout toggles applied without a redeploy' },
      { label: 'Email Templates', href: '/super-admin/email-templates', icon: Mail, description: 'Transactional email subject and body overrides with preview and test send' },
    ],
  },
  {
    title: 'Governance',
    items: [
      { label: 'Security & Audit Logs', href: '/super-admin/audit-logs', icon: FileText, description: 'Tamper-resistant security audit trail' },
      { label: 'Approvals', href: '/super-admin/approvals', icon: Inbox, description: 'Maker-checker queue for high-risk actions' },
      { label: 'Transcript Ratings', href: '/super-admin/ratings', icon: ClipboardList, description: 'Human double-rating for LLM calibration' },
      { label: 'Data Governance', href: '/super-admin/data-governance', icon: Database, description: 'Retention, privacy workflows and access audits' },
      { label: 'Trust & Quality', href: '/super-admin/quality', icon: Award, description: 'Rater calibration, candidate NPS and bias audits' },
      { label: 'Security & MFA', href: '/super-admin/security', icon: Lock, description: 'Second factor, elevation and recovery codes' },
      { label: 'Support & Incident', href: '/super-admin/support', icon: LifeBuoy, description: 'Controlled overrides and incident response' },
    ],
  },
];

export const SUPER_ADMIN_NAV_FLAT: SuperAdminNavItem[] = SUPER_ADMIN_NAV.flatMap((g) => g.items);
