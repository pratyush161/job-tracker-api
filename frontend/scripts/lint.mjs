// Dependency-free lint: syntax check of every module + bans on dangerous DOM/JS patterns (XSS guard).
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, extname } from 'node:path';
import { spawnSync } from 'node:child_process';

const ROOT = new URL('../js/', import.meta.url).pathname;
const BANNED = [
  [/\.innerHTML\b/, 'innerHTML (use h()/textContent)'], [/\.outerHTML\s*=/, 'outerHTML assignment'], [/insertAdjacentHTML/, 'insertAdjacentHTML'],
  [/document\.write/, 'document.write'], [/\beval\s*\(/, 'eval()'], [/new Function\s*\(/, 'new Function()'],
  [/setTimeout\(\s*['"`]/, 'setTimeout with a string'], [/localStorage/, 'localStorage (tokens belong in sessionStorage)'],
  [/\bon(click|submit|change|input)\s*=\s*['"]/, 'inline string event handler'],
];
const files = [];
(function walk(dir) { for (const f of readdirSync(dir)) { const p = join(dir, f); statSync(p).isDirectory() ? walk(p) : extname(p) === '.js' && files.push(p); } })(ROOT);

let problems = 0;
for (const file of files) {
  const check = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
  if (check.status !== 0) { problems++; console.error(`SYNTAX ${file}\n${check.stderr}`); }
  const lines = readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    if (line.trim().startsWith('//')) return;
    for (const [re, why] of BANNED) if (re.test(line)) { problems++; console.error(`${file}:${i + 1}: banned pattern: ${why}`); }
  });
}
console.log(`${files.length} files checked, ${problems} problem(s)`);
process.exit(problems ? 1 : 0);
