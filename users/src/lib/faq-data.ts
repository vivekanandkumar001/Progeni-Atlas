export type FaqCategory = 'Platform' | 'Pricing' | 'Proctoring' | 'Recruiters' | 'Security' | 'Candidates';

export interface FaqItem {
  category: FaqCategory;
  question: string;
  answer: string;
}

export const FAQ_CATEGORIES: FaqCategory[] = ['Platform', 'Pricing', 'Proctoring', 'Recruiters', 'Security', 'Candidates'];

export const FAQ_DATA: FaqItem[] = [
  // ─── Platform & Product ───────────────────────────────────────────────
  {
    category: 'Platform',
    question: 'What is Progeni Atlas?',
    answer:
      'Progeni Atlas runs live video technical interviews in the browser. Candidates talk to an AI interviewer on camera, write and run code in a sandbox, and receive a written scorecard afterwards. Integrity checks are limited to disclosed counters, such as tab switches and pastes, which a human reviews.',
  },
  {
    category: 'Platform',
    question: 'How does autonomous AI technical interviewing work?',
    answer:
      'Candidates open a web link and install nothing. The AI interviewer plans questions from the résumé and job description, follows up on what the candidate says, and sets a coding task. Code runs in a sandbox, and the session ends with a report across technical depth, problem solving and architecture.',
  },
  {
    category: 'Platform',
    question: 'Which engineering roles and technical tracks are supported?',
    answer:
      'Full-stack development, backend systems, frontend architecture, DevOps and SRE, machine learning engineering, system design, and data structures and algorithms.',
  },
  {
    category: 'Platform',
    question: 'What programming languages are supported in the Progeni Atlas coding sandbox?',
    answer:
      'Python 3 and JavaScript (Node.js) run in the browser sandbox, with terminal output, automated unit tests and runtime complexity review. More runtimes are in progress.',
  },
  {
    category: 'Platform',
    question: 'How fast is the setup, and do I need engineering time to integrate?',
    answer:
      'Most teams book their first interview within 30 minutes of signing up: create an organisation, generate an invite link, then send it by email or paste it into your ATS. No SDK, browser extension or engineering work.',
  },
  {
    category: 'Platform',
    question: 'What happens after an interview completes?',
    answer:
      'When the session ends, the pipeline writes a scorecard with rubric scores, notes linked to the transcript and code, an integrity summary and a recommendation. Export it as a PDF or sync it to your ATS.',
  },
  {
    category: 'Platform',
    question: 'Does Progeni Atlas work for non-engineering roles?',
    answer:
      'The product is built for engineering and data roles. Product, design and operations hiring can run on custom rubrics configured in the admin panel.',
  },

  // ─── Pricing & Credits ────────────────────────────────────────────────
  {
    category: 'Pricing',
    question: 'How does billing work, is it per-interview or subscription?',
    answer:
      'Credits cost ₹1 each. An assessed minute costs 0.5 credits, so ₹1 covers two minutes. There are no seats, subscriptions or minimum commitment; you pay for the minutes you use.',
  },
  {
    category: 'Pricing',
    question: 'What is included in the free trial?',
    answer:
      'New organisations get two free 10-minute demo interviews. They use the same interviewer, sandbox and scorecard as a paid session.',
  },
  {
    category: 'Pricing',
    question: 'Are there enterprise volume discounts or annual contracts?',
    answer:
      'Annual commitments and volume tiers come with discounted credit rates, dedicated success management and custom contract terms. Contact sales for a proposal based on your hiring plan.',
  },

  // ─── Proctoring & Integrity ──────────────────────────────────────────
  {
    category: 'Proctoring',
    question: 'How does Progeni Atlas prevent AI cheating and unauthorized assistance?',
    answer:
      'We count rather than record. Tab switches, paste attempts and fullscreen exits are added to the report for a recruiter to interpret. There is no gaze tracking, facial analysis, biometrics or kernel-level software.',
  },
  {
    category: 'Proctoring',
    question: 'How are false flags handled?',
    answer:
      'Every flag carries a timestamp, event detail and telemetry, and none can disqualify a candidate automatically. Recruiters review flags inside the dossier, and candidates can ask for a manual review through support.',
  },

  // ─── For Recruiters ──────────────────────────────────────────────────
  {
    category: 'Recruiters',
    question: 'Can I integrate Progeni Atlas with my ATS?',
    answer:
      'Yes. Greenhouse, Workday, Lever and Ashby connect through native integrations, and CSV / Google Sheets import covers bulk lists. A generic REST/webhook endpoint connects anything else. Invites, statuses and final dossiers sync with your ATS.',
  },
  {
    category: 'Recruiters',
    question: 'Can I customize the evaluation rubric per role?',
    answer:
      'Yes. Rubrics are set per role: competencies, weights, question topics and pass/recommendation thresholds. Recruiters manage them from the rubric settings in their admin panel.',
  },

  // ─── Security & Compliance ────────────────────────────────────────────
  {
    category: 'Security',
    question: 'Where is candidate data stored, and who can see it?',
    answer:
      'Data lives in encrypted MongoDB Atlas clusters, with TLS 1.3 in transit and AES-256 at rest. Interview audio and code are processed in isolated worker sandboxes. Access is role-gated (candidate, recruiter, admin, super-admin) and audit-logged.',
  },
  {
    category: 'Security',
    question: 'Is Progeni Atlas compliant with GDPR / India DPDP?',
    answer:
      'Progeni Atlas is built to support GDPR and India DPDP obligations. Organisations can configure data retention and right-to-erasure workflows, and candidates see an AI/AEDT notice before every session. The Privacy Policy at /privacy and AI Transparency notice at /ai-transparency cover human review and deletion requests.',
  },

  // ─── For Candidates ───────────────────────────────────────────────────
  {
    category: 'Candidates',
    question: 'What should a candidate expect in the interview?',
    answer:
      'A short, adaptive video conversation with an AI interviewer, plus a coding task, all in the browser. Candidates open the link from the invite; there are no downloads or separate registration beyond standard browser permissions.',
  },
  {
    category: 'Candidates',
    question: 'Can candidates practice AI interviews before taking a real recruiter screening?',
    answer:
      'Yes. The Candidate Practice Drill Lab runs the same AI video interview and coding format, with microphone and camera checks and immediate feedback. It is open to candidates before a recruiter screening.',
  },
  {
    category: 'Candidates',
    question: 'How are candidates scored in the AI evaluation dossier?',
    answer:
      'Scores are rubric-based and cover technical depth, system design and architecture, problem-solving logic, and communication. Each score points back to transcript evidence and executed code tests.',
  },
];
