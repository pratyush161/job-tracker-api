import test from 'node:test';
import assert from 'node:assert/strict';
import { validate, rules, salaryRangeRule } from '../js/validate.js';
import { parseHash, buildHash, matchRoute, safeNext } from '../js/router.js';
import { toLocalInput, fromLocalInput, formatSalary, relativeTime, label, emptyToNull, formatDate } from '../js/format.js';
import { scaleBars, donutSlices } from '../js/charts.js';

test('password rules mirror the backend', () => {
  assert.ok(rules.password('short1'));
  assert.ok(rules.password('onlyletters'));
  assert.ok(rules.password('12345678'));
  assert.ok(rules.password('a1'.repeat(40)));          // > 72 bytes
  assert.ok(rules.password('é1'.repeat(30) + 'é'));      // multi-byte counted in bytes
  assert.equal(rules.password('Password123'), null);
});

test('email, url and numeric rules', () => {
  assert.equal(rules.email('a@b.co'), null);
  for (const bad of ['a', 'a@b', 'a b@c.de', '@x.com']) assert.ok(rules.email(bad), bad);
  assert.equal(rules.httpUrl(''), null);
  assert.equal(rules.httpUrl('https://x.example/a'), null);
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', 'ftp://x', 'example.com']) assert.ok(rules.httpUrl(bad), bad);
  assert.ok(rules.nonNegativeInt('Salary')('-1')); assert.ok(rules.nonNegativeInt('Salary')('1.5')); assert.ok(rules.nonNegativeInt('Salary')('99999999999'));
  assert.equal(rules.nonNegativeInt('Salary')(''), null);
  assert.equal(rules.intBetween('Duration', 1, 1440)('60'), null); assert.ok(rules.intBetween('Duration', 1, 1440)('0')); assert.ok(rules.intBetween('Duration', 1, 1440)(''));
  assert.ok(rules.dateTime('Time')('')); assert.ok(rules.dateTime('Time')('nope')); assert.equal(rules.dateTime('Time')('2030-01-01T10:00'), null);
});

test('validate returns only the first error per field and salary range is checked', () => {
  const errors = validate({ a: '', b: 'x' }, { a: [rules.required('A'), rules.maxLen('A', 1)], b: [rules.maxLen('B', 5)] });
  assert.deepEqual(errors, { a: 'A is required' });
  assert.deepEqual(salaryRangeRule({ salary_min: '200', salary_max: '100' }), { salary_max: 'Maximum salary must be at least the minimum' });
  assert.deepEqual(salaryRangeRule({ salary_min: '', salary_max: '100' }), {});
});

test('router parsing, matching and safe redirects', () => {
  assert.deepEqual(parseHash('#/applications?q=a%20b&page=2'), { path: '/applications', query: { q: 'a b', page: '2' } });
  assert.deepEqual(parseHash(''), { path: '/', query: {} });
  assert.equal(buildHash('/x', { q: '', page: 2, s: null }), '#/x?page=2');
  const routes = [{ pattern: '/applications' }, { pattern: '/applications/:id' }];
  assert.equal(matchRoute(routes, '/applications/12').params.id, '12');
  assert.equal(matchRoute(routes, '/applications').route.pattern, '/applications');
  assert.equal(matchRoute(routes, '/nope'), null);
  assert.equal(matchRoute(routes, '/applications/12/extra'), null);
  assert.equal(safeNext('/applications'), '/applications');
  for (const bad of ['//evil.com', 'https://evil.com', 'javascript:alert(1)', '/\\evil', undefined]) assert.equal(safeNext(bad), '/', String(bad));
});

test('datetime-local conversion round-trips and handles bad input', () => {
  const iso = '2030-06-15T09:30:00.000Z';
  assert.equal(fromLocalInput(toLocalInput(iso)), '2030-06-15T09:30:00.000Z');
  assert.equal(fromLocalInput('garbage'), null); assert.equal(toLocalInput('garbage'), '');
});

test('formatting helpers', () => {
  assert.equal(formatSalary(100000, 150000, 'USD'), '100,000 – 150,000 USD'); assert.equal(formatSalary(null, null, 'USD'), ''); assert.equal(formatSalary(null, 5, 'EUR'), '5 EUR');
  assert.equal(label('full_time'), 'Full time');
  assert.equal(relativeTime(new Date(1000 + 2 * 86400000).toISOString(), 1000), 'in 2 days');
  assert.equal(relativeTime(new Date(1000 - 3600000).toISOString(), 1000), '1 hour ago');
  assert.deepEqual(emptyToNull({ a: ' x ', b: '  ', c: 3 }), { a: 'x', b: null, c: 3 });
  assert.equal(formatDate('2026-01-31', 'en-US'), 'Jan 31, 2026'); // no timezone shift for plain dates
});

test('chart math is safe for empty and zero data', () => {
  assert.deepEqual(scaleBars([], 100), []); assert.deepEqual(scaleBars([0, 0], 100), [0, 0]); assert.deepEqual(scaleBars([5, 10, -3], 100), [50, 100, 0]);
  const slices = donutSlices([1, 1, 2]);
  assert.ok(Math.abs(slices[2].end - slices[0].start - Math.PI * 2) < 1e-9);
  assert.deepEqual(donutSlices([0, 0]).map((s) => s.end - s.start), [0, 0]);
});
