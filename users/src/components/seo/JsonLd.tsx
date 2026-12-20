import React from 'react';
import { FAQ_DATA } from '@/lib/faq-data';

/**
 * Enterprise SEO, GEO (Generative Engine Optimization), and AEO (Answer Engine Optimization)
 * JSON-LD Structured Data Schema for Progeni Atlas.
 *
 * Schemas included:
 * - Organization: Entity authority for search & generative engines (Google, Perplexity, ChatGPT).
 * - WebApplication / SoftwareApplication: Product taxonomy, pricing, capabilities, rating.
 * - WebSite: Site authority and canonical navigation.
 * - FAQPage: AEO powerhouse for voice search, Google AI Overviews, and direct snippet answers.
 */
export function JsonLd() {
  const organizationSchema = {
    '@context': 'https://schema.org',
    '@type': 'Organization',
    '@id': 'https://atlas.progeni.live/#organization',
    name: 'Progeni Atlas',
    alternateName: ['Progeni Atlas AI', 'Progeni Technical Interview Platform'],
    url: 'https://atlas.progeni.live',
    logo: {
      '@type': 'ImageObject',
      url: 'https://atlas.progeni.live/progeni-atlas-logo.png',
      width: '1200',
      height: '630',
    },
    description:
      'Enterprise-grade autonomous AI technical interview and skills assessment platform conducting real-time two-way voice interviews, live coding assessments, and disclosed interaction counters.',
    sameAs: [
      'https://github.com/vivekanandkumar001/Progeni-Atlas',
      'https://in.linkedin.com/in/vivekanand2003',
      'https://atlas.progeni.live',
    ],
    knowsAbout: [
      'Artificial Intelligence',
      'Autonomous Technical Interviews',
      'Live Coding Sandboxes',
      'Candidate Proctoring Intelligence',
      'Technical Hiring Automation',
      'Applicant Tracking Systems (ATS)',
      'Skills Rubric Evaluation',
    ],
    founder: {
      '@type': 'Person',
      name: 'Vivekanand Kumar',
      url: 'https://in.linkedin.com/in/vivekanand2003',
    },
    contactPoint: [
      {
        '@type': 'ContactPoint',
        contactType: 'Customer Support',
        email: 'support@progeni.live',
        availableLanguage: ['English', 'Hindi'],
      },
    ],
  };

  const softwareAppSchema = {
    '@context': 'https://schema.org',
    '@type': 'WebApplication',
    '@id': 'https://atlas.progeni.live/#webapp',
    name: 'Progeni Atlas',
    url: 'https://atlas.progeni.live',
    applicationCategory: 'BusinessApplication',
    operatingSystem: 'Any modern web browser (Chrome, Firefox, Safari, Edge)',
    softwareVersion: '2.0.0',
    description:
      'Autonomous technical interviewing software featuring live adaptive voice AI, browser-based coding sandbox, multi-device proctoring, and instant calibrated scorecards.',
    offers: {
      '@type': 'Offer',
      price: '0',
      priceCurrency: 'INR',
      description:
        'Free tier with 10 signup credits (20 minutes of AI interview time). Paid usage: ₹1 = 1 credit, billed at 0.5 credits per minute (2 minutes per credit).',
      url: 'https://atlas.progeni.live/pricing',
      availability: 'https://schema.org/InStock',
    },
    featureList: [
      'Autonomous two-way real-time voice & video AI interviewer',
      'Multi-language coding sandbox with terminal execution (Python, TypeScript, C++, Java, Go)',
      'Practice-grade interview simulation with disclosed interaction counters — no gaze or facial analysis',
      'Instant calibrated scoring dossiers with role-specific competency rubrics',
      'Enterprise ATS integrations with Greenhouse, Workday, Lever, and webhooks',
      'Transparent duration-based billing (₹1 per 2 minutes, 2 free trial demo screenings)',
    ],
    // NOTE: no aggregateRating here. A self-declared 4.9/128 rating without real,
    // verifiable on-page reviews violates Google's structured-data guidelines and
    // risks a manual action. Add one back only with genuine review data.
  };

  const websiteSchema = {
    '@context': 'https://schema.org',
    '@type': 'WebSite',
    '@id': 'https://atlas.progeni.live/#website',
    url: 'https://atlas.progeni.live',
    name: 'Progeni Atlas',
    description:
      'Autonomous AI Technical Interviews & Enterprise Candidate Skills Evaluation Platform.',
    publisher: {
      '@id': 'https://atlas.progeni.live/#organization',
    },
    potentialAction: {
      '@type': 'SearchAction',
      target: 'https://atlas.progeni.live/insights/natural-language-search?q={search_term_string}',
      'query-input': 'required name=search_term_string',
    },
  };

  // SEO Breadcrumb Schema for search engine navigation snippets
  const breadcrumbSchema = {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: [
      {
        '@type': 'ListItem',
        position: 1,
        name: 'Home',
        item: 'https://atlas.progeni.live',
      },
      {
        '@type': 'ListItem',
        position: 2,
        name: 'Services & Tracks',
        item: 'https://atlas.progeni.live/services',
      },
      {
        '@type': 'ListItem',
        position: 3,
        name: 'Pricing & Rate Cards',
        item: 'https://atlas.progeni.live/pricing',
      },
      {
        '@type': 'ListItem',
        position: 4,
        name: 'Natural Language Search Insights',
        item: 'https://atlas.progeni.live/insights/natural-language-search',
      },
    ],
  };

  // AEO & SEO HowTo Schema for step-by-step rich results in Google & AI Overviews
  const howToSchema = {
    '@context': 'https://schema.org',
    '@type': 'HowTo',
    name: 'How to Conduct an Autonomous AI Technical Interview with Progeni Atlas',
    description:
      'Step-by-step guide for hiring teams to automate technical screening using adaptive voice AI, live coding evaluation, and instant candidate dossiers.',
    totalTime: 'PT30M',
    step: [
      {
        '@type': 'HowToStep',
        position: 1,
        name: 'Define Role & Evaluation Rubric',
        text: 'Select an engineering track (Full-Stack, Backend, SRE, ML, Frontend) and customize the rubric weights, difficulty level, and focus domains from the recruiter dashboard.',
        url: 'https://atlas.progeni.live/services#rubrics',
      },
      {
        '@type': 'HowToStep',
        position: 2,
        name: 'Generate and Dispatch Interview Invite',
        text: 'Create a candidate-specific interview link or sync automatically with your ATS (Greenhouse, Workday, Lever). No candidate software install required.',
        url: 'https://atlas.progeni.live/register',
      },
      {
        '@type': 'HowToStep',
        position: 3,
        name: 'Candidate Completes Live AI Voice & Coding Session',
        text: 'The autonomous AI interviewer engages the candidate in adaptive technical dialogue, guides real-time code execution in the sandbox, and records telemetry.',
        url: 'https://atlas.progeni.live/services#coding',
      },
      {
        '@type': 'HowToStep',
        position: 4,
        name: 'Review Calibrated Dossier & ATS Sync',
        text: 'Within minutes of completion, inspect the rubric-aligned scoring dossier, transcript evidence, and code quality assessment, or export to PDF/ATS.',
        url: 'https://atlas.progeni.live/services#dossiers',
      },
    ],
  };

  // AEO (Answer Engine Optimization) FAQ Schema
  // Optimized for Google AI Overviews, Perplexity Q&A, and Voice Assistants.
  // Derived from the same FAQ_DATA consumed by the visible FAQ section so the
  // structured data always matches what users actually read.
  const faqSchema = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    '@id': 'https://atlas.progeni.live/services#faq',
    mainEntity: FAQ_DATA.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: {
        '@type': 'Answer',
        text: item.answer,
      },
    })),
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(organizationSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(softwareAppSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(websiteSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(howToSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(faqSchema) }}
      />
    </>
  );
}

