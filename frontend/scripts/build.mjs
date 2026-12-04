// "Build": lint, then copy the static site into dist/ (what the nginx image serves). No bundler needed.
import { cpSync, rmSync, mkdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';

const root = new URL('../', import.meta.url).pathname;
const lint = spawnSync(process.execPath, [`${root}scripts/lint.mjs`], { stdio: 'inherit' });
if (lint.status !== 0) process.exit(1);
rmSync(`${root}dist`, { recursive: true, force: true });
mkdirSync(`${root}dist`);
for (const item of ['index.html', 'css', 'js']) cpSync(`${root}${item}`, `${root}dist/${item}`, { recursive: true });
console.log('dist/ ready');
