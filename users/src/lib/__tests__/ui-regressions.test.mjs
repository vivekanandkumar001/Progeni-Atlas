import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { NextRequest } from 'next/server';
import { proxy } from '../../proxy.ts';

const readSrc = (relativePath) =>
  readFileSync(fileURLToPath(new URL(`../../${relativePath}`, import.meta.url)), 'utf8');

const pricing = readSrc('app/pricing/page.tsx');
const wallet = readSrc('app/candidate/wallet/page.tsx');
const skillsCard = readSrc('components/candidate-profile/SkillsTagsCard.tsx');
const notFound = readSrc('app/not-found.tsx');
const career = readSrc('app/career/page.tsx');
const onboarding = readSrc('app/candidate/onboarding/page.tsx');
const roomPage = readSrc('app/candidate/interview/[id]/room/page.tsx');
const interviewerSpeech = readSrc('lib/interview/hooks/useInterviewerSpeech.ts');
const brandLogo = readSrc('components/common/BrandLogo.tsx');

test('pricing Buy CTAs open checkout with the selected pack and use plain copy', () => {
  assert.match(pricing, /candidate\/wallet\?pack=/);
  assert.doesNotMatch(pricing, /buttonHref:\s*priceNum === 0 \? '\/register' : '\/candidate\/wallet'/);
  assert.doesNotMatch(pricing, /Transparent Pricing \/\//);
});

test('wallet never preselects a paid pack or shows duplicate top-up CTAs', () => {
  assert.match(wallet, /useState<number \| null>\(null\)/);
  assert.doesNotMatch(wallet, /setSelectedPack\(popularOrMid\.credits\)/);
  assert.equal((wallet.match(/Add Credits/g) || []).length, 1);
  assert.doesNotMatch(wallet, /\+ Top Up/);
  assert.doesNotMatch(wallet, /Paytm Passbook/);
  assert.match(wallet, /Top up or complete a practice session to see activity here\./);
});

test('Add Skill explains validation errors instead of failing silently', () => {
  assert.match(skillsCard, /Enter a skill first\./);
  assert.match(skillsCard, /role="alert"/);
  assert.doesNotMatch(skillsCard, /if \(!trimmed\) return;/);
});

test('404 page has one primary action, not two near-identical CTAs', () => {
  assert.match(notFound, /Go home/);
  assert.doesNotMatch(notFound, /Back to dashboard/);
});

test('career page does not claim hiring while listing zero roles', () => {
  assert.doesNotMatch(career, /Join Our Global Team/);
  assert.doesNotMatch(career, /View Careers/);
  assert.doesNotMatch(career, /Showing 0 active roles/);
  assert.doesNotMatch(career, /No openings right now/);
  assert.match(career, /No open roles are listed right now\./);
});

test('onboarding copy describes account readiness, not a just-created profile', () => {
  assert.doesNotMatch(onboarding, /profile has been created successfully/i);
  assert.match(onboarding, /Your account is ready\./);
});

test('spoken turn skips the second acknowledgement TTS and avoids double-TTS prefetch race before the next question', () => {
  assert.doesNotMatch(roomPage, /prefetchAudio\(nextQText\)/);
  assert.match(roomPage, /await speakQuestion\(nextQText, qId\)/);
  assert.doesNotMatch(roomPage, /await speakQuestion\(ackText, ackId\)/);
});

test('TTS RAM cache is voice scoped and turn events are measurable', () => {
  assert.match(interviewerSpeech, /tts:\$\{textHash\}:\$\{effectiveVoice\}/);
  assert.doesNotMatch(interviewerSpeech, /logAudioEvent = \(_event: string, _details/);
  assert.match(interviewerSpeech, /__progeniAudioTimeline/);
});

test('proxy lets unknown public paths pass through for 404 while redirecting protected routes to /login', async () => {
  const unknownRes = await proxy(new NextRequest('https://atlas.progeni.live/nonexistent-xyz'));
  assert.equal(unknownRes.headers.get('location'), null);
  assert.equal(unknownRes.headers.get('x-middleware-next'), '1');

  for (const protectedPath of ['/candidate/dashboard', '/recruiter/dashboard', '/super-admin', '/admin']) {
    const res = await proxy(new NextRequest(`https://atlas.progeni.live${protectedPath}`));
    const location = res.headers.get('location');
    assert.ok(location, `expected redirect for ${protectedPath}`);
    const parsed = new URL(location);
    assert.equal(parsed.pathname, '/login');
    assert.equal(parsed.searchParams.get('next'), protectedPath);
  }
});

test('BrandLogo does not set aria-label="progeni.live" excluding visible badge text', () => {
  assert.doesNotMatch(brandLogo, /aria-label="progeni\.live"/);
});
