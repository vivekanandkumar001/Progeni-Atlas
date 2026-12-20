'use client';

import React, { useState } from 'react';
import { Navbar } from '@/components/layout/Navbar';
import { Footer } from '@/components/layout/Footer';
import {
  Mail,
  Clock,
  Send,
  CheckCircle2,
  ShieldCheck,
  MessageSquare,
} from 'lucide-react';

type ContactChannel = {
  icon: React.ElementType;
  title: string;
  desc: string;
  value: string;
  href?: string;
};

const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL?.trim() || 'support@progeni.live';
const SALES_EMAIL = process.env.NEXT_PUBLIC_SALES_EMAIL?.trim() || 'sales@progeni.live';
const SUPPORT_HOURS_UTC = process.env.NEXT_PUBLIC_SUPPORT_HOURS_UTC?.trim() || 'Monday–Friday';
const SUPPORT_HOURS = /(?:UTC|GMT)/i.test(SUPPORT_HOURS_UTC)
  ? SUPPORT_HOURS_UTC
  : `${SUPPORT_HOURS_UTC} UTC`;

const INQUIRY_TYPES = [
  'Enterprise Demo',
  'Pricing & Licensing',
  'ATS Integration',
  'Candidate Support',
  'Partnerships',
] as const;

const fieldClass =
  'w-full rounded-xl border border-line bg-surface px-3.5 py-2.5 text-sm text-ink transition-colors placeholder:text-ink-faint hover:border-line-strong focus:border-accent-blue focus:outline-none focus:ring-2 focus:ring-blue-500/20';

export default function ContactPage() {
  const [submitted, setSubmitted] = useState(false);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [company, setCompany] = useState('');
  const [inquiryType, setInquiryType] = useState<string>(INQUIRY_TYPES[0]);
  const [message, setMessage] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const targetEmail = inquiryType === 'Candidate Support' ? SUPPORT_EMAIL : SALES_EMAIL;
    const subject = `[Progeni Atlas] ${inquiryType}${company ? ` - ${company}` : ''}`;
    const body = `Name: ${name}\nEmail: ${email}\nCompany: ${company || 'N/A'}\n\n${message}`;
    window.location.href = `mailto:${targetEmail}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    setSubmitted(true);
  };

  const contactChannels: ContactChannel[] = [
    {
      icon: Mail,
      title: 'Sales & Enterprise',
      desc: 'Demos, pricing, ATS integrations and volume licensing.',
      value: SALES_EMAIL,
      href: `mailto:${SALES_EMAIL}`,
    },
    {
      icon: MessageSquare,
      title: 'Product Support',
      desc: 'Account, interview, wallet and billing help.',
      value: SUPPORT_EMAIL,
      href: `mailto:${SUPPORT_EMAIL}`,
    },
    {
      icon: Clock,
      title: 'Support hours',
      desc: 'Published support window.',
      value: SUPPORT_HOURS,
    },
  ];

  return (
    <main className="flex min-h-screen flex-col bg-canvas text-ink">
      <Navbar />

      {/* Page header */}
      <section className="border-b border-line bg-surface">
        <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6 lg:px-8">
          <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-accent-blue">Contact</p>
          <h1 className="mt-1 text-3xl font-bold tracking-tight text-ink sm:text-4xl">Talk to our team</h1>
          <p className="mt-2 max-w-2xl text-sm text-ink-muted">
            Questions about custom rubrics, ATS integrations, enterprise volume licensing or candidate
            practice sessions? Send an inquiry or email us directly.
          </p>
        </div>
      </section>

      {/* Form + contact details */}
      <section className="flex-1 bg-canvas py-10">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-8 px-4 sm:px-6 lg:grid-cols-5 lg:px-8">
          {/* Inquiry form */}
          <div className="lg:col-span-3">
            <div className="rounded-2xl border border-line bg-surface p-6 sm:p-8">
              <h2 className="text-lg font-bold text-ink">Send an inquiry</h2>
              <p className="mt-1 text-xs text-ink-muted">
                We respond within one business day. Fields marked <span className="text-accent-rose">*</span> are required.
              </p>

              {submitted ? (
                <div className="mt-8 rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-6 text-center">
                  <CheckCircle2 className="mx-auto h-10 w-10 text-accent-emerald" />
                  <h3 className="mt-3 text-base font-bold text-ink">Inquiry ready to send</h3>
                  <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-ink-muted">
                    Your email draft for{' '}
                    <span className="font-semibold text-ink">
                      {inquiryType === 'Candidate Support' ? SUPPORT_EMAIL : SALES_EMAIL}
                    </span>{' '}
                    has opened in your mail client. You can also write to us directly anytime.
                  </p>
                  <button
                    type="button"
                    onClick={() => setSubmitted(false)}
                    className="mt-4 cursor-pointer rounded-xl border border-line bg-surface-2 px-4 py-2 text-xs font-semibold text-ink transition-colors hover:bg-surface-3"
                  >
                    Send another inquiry
                  </button>
                </div>
              ) : (
                <form onSubmit={handleSubmit} className="mt-6 space-y-4">
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label htmlFor="contact-full-name" className="mb-1 block text-xs font-semibold text-ink">
                        Full name <span className="text-accent-rose">*</span>
                      </label>
                      <input
                        id="contact-full-name"
                        type="text"
                        required
                        autoComplete="name"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        placeholder="Your full name"
                        className={fieldClass}
                      />
                    </div>
                    <div>
                      <label htmlFor="contact-email" className="mb-1 block text-xs font-semibold text-ink">
                        Work email <span className="text-accent-rose">*</span>
                      </label>
                      <input
                        id="contact-email"
                        type="email"
                        required
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@company.com"
                        className={fieldClass}
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label htmlFor="contact-company" className="mb-1 block text-xs font-semibold text-ink">
                        Company / organization
                      </label>
                      <input
                        id="contact-company"
                        type="text"
                        autoComplete="organization"
                        value={company}
                        onChange={(e) => setCompany(e.target.value)}
                        placeholder="Company name"
                        className={fieldClass}
                      />
                    </div>
                    <div>
                      <label htmlFor="contact-inquiry-type" className="mb-1 block text-xs font-semibold text-ink">
                        Inquiry type
                      </label>
                      <select
                        id="contact-inquiry-type"
                        value={inquiryType}
                        onChange={(e) => setInquiryType(e.target.value)}
                        className={fieldClass}
                      >
                        {INQUIRY_TYPES.map((type) => (
                          <option key={type} value={type}>
                            {type}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div>
                    <div className="mb-1 flex items-baseline justify-between">
                      <label htmlFor="contact-message" className="block text-xs font-semibold text-ink">
                        How can we help? <span className="text-accent-rose">*</span>
                      </label>
                      <span className="text-[10px] tabular-nums text-ink-faint">{message.length}/1000</span>
                    </div>
                    <textarea
                      id="contact-message"
                      rows={5}
                      required
                      maxLength={1000}
                      value={message}
                      onChange={(e) => setMessage(e.target.value)}
                      placeholder="Team size, expected interview volume, technical stacks, or anything else we should know…"
                      className={fieldClass}
                    />
                  </div>

                  <div className="flex flex-col gap-3 border-t border-line pt-4 sm:flex-row sm:items-center sm:justify-between">
                    <p className="flex items-center gap-1.5 text-[10px] text-ink-faint">
                      <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-accent-emerald" />
                      Enterprise inquiries are covered by mutual NDA.
                    </p>
                    <button
                      type="submit"
                      className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-accent-blue px-5 py-2.5 text-sm font-bold text-white transition-colors hover:bg-accent-blue/90"
                    >
                      <Send className="h-4 w-4" />
                      <span>Send inquiry</span>
                    </button>
                  </div>
                </form>
              )}
            </div>
          </div>

          {/* Direct contact panel */}
          <aside className="space-y-4 lg:col-span-2">
            <div className="rounded-2xl border border-line bg-surface p-6">
              <h2 className="text-sm font-bold text-ink">Direct contact</h2>
              <p className="mt-1 text-xs text-ink-muted">Email the right team directly.</p>

              <div className="mt-4 divide-y divide-line">
                {contactChannels.map((channel) => {
                  const Icon = channel.icon;
                  return (
                    <div key={channel.title} className="flex gap-3 py-3 first:pt-0 last:pb-0">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface-2 text-accent-blue">
                        <Icon className="h-4 w-4" />
                      </span>
                      <div className="min-w-0">
                        <p className="text-xs font-bold text-ink">{channel.title}</p>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-ink-muted">{channel.desc}</p>
                        {channel.href ? (
                          <a
                            href={channel.href}
                            className="mt-0.5 block truncate text-xs font-semibold text-accent-blue hover:underline"
                          >
                            {channel.value}
                          </a>
                        ) : (
                          <p className="mt-0.5 text-xs font-semibold text-ink">{channel.value}</p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="rounded-2xl border border-line bg-surface p-6">
              <h2 className="flex items-center gap-2 text-sm font-bold text-ink">
                <ShieldCheck className="h-4 w-4 text-accent-emerald" />
                Enterprise &amp; NDA
              </h2>
              <p className="mt-1.5 text-xs leading-relaxed text-ink-muted">
                Enterprise inquiries are covered by mutual NDA. Candidate data and job specifications
                remain confidential.
              </p>
            </div>

            <div className="rounded-2xl border border-line bg-surface p-6">
              <h2 className="text-sm font-bold text-ink">Before you write</h2>
              <ul className="mt-2 space-y-1.5 text-xs text-ink-muted">
                <li>• Pricing and plans are on the pricing page.</li>
                <li>• Candidate practice help is available in the candidate portal.</li>
                <li>• Security and data questions are covered by the privacy policy.</li>
              </ul>
              <div className="mt-3 flex flex-wrap gap-2">
                <a href="/pricing" className="rounded-lg border border-line bg-surface-2 px-3 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3">
                  Pricing
                </a>
                <a href="/privacy" className="rounded-lg border border-line bg-surface-2 px-3 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3">
                  Privacy
                </a>
                <a href="/candidate/dashboard" className="rounded-lg border border-line bg-surface-2 px-3 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3">
                  Candidate portal
                </a>
              </div>
            </div>
          </aside>
        </div>
      </section>

      <Footer />
    </main>
  );
}
