import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const configPath = fileURLToPath(new URL('../../../next.config.ts', import.meta.url));
const apiRoutePath = fileURLToPath(new URL('../../app/api/[...path]/route.ts', import.meta.url));

test('CSP excludes the unused jsDelivr CDN (supply-chain hardening)', () => {
  const config = readFileSync(configPath, 'utf8');

  assert.doesNotMatch(config, /script-src[^;]*cdn\.jsdelivr\.net/);
  assert.doesNotMatch(config, /style-src[^;]*cdn\.jsdelivr\.net/);
  assert.doesNotMatch(config, /font-src[^;]*cdn\.jsdelivr\.net/);
  assert.doesNotMatch(config, /connect-src[^;]*cdn\.jsdelivr\.net/);
});

test('TypeScript build gate is enforced and API proxy fallback targets api-atlas.progeni.live', () => {
  const config = readFileSync(configPath, 'utf8');
  const apiRoute = readFileSync(apiRoutePath, 'utf8');

  assert.doesNotMatch(config, /ignoreBuildErrors:\s*true/);
  assert.match(apiRoute, /https:\/\/api-atlas\.progeni\.live/);
  assert.doesNotMatch(apiRoute, /https:\/\/api\.progeni\.live/);
});
