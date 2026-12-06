/* eslint-disable no-console */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgVs = path.resolve(here, '../node_modules/monaco-editor/min/vs');
const publicVs = path.resolve(here, '../public/monaco/vs');

if (!fs.existsSync(pkgVs)) {
  console.warn('[Monaco] package not installed; run npm install before starting the web app.');
  process.exit(0);
}

fs.rmSync(publicVs, { recursive: true, force: true });
fs.mkdirSync(publicVs, { recursive: true });
fs.cpSync(pkgVs, publicVs, { recursive: true });
console.log('[Monaco] bundled editor vs assets to public/monaco/vs.');
