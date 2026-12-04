import test from 'node:test';
import assert from 'node:assert/strict';
import { createApi, normalizeError, buildQuery, tokenExpiry, isTokenExpired, ApiError } from '../js/api.js';

const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt = (exp) => `${b64({ alg: 'HS256' })}.${b64({ sub: '1', exp })}.sig`;
const future = () => Math.floor(Date.now() / 1000) + 3600;
const memoryStorage = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }; };
const res = (status, body, headers = {}) => ({ status, ok: status >= 200 && status < 300, json: async () => { if (body === undefined) throw new Error('no body'); return body; }, headers: { get: (k) => headers[k] ?? null } });

function setup(handler, token = jwt(future())) {
  const calls = []; const storage = memoryStorage(); let unauthorized = 0;
  if (token) storage.setItem('jt.token', token);
  const api = createApi({ baseUrl: '/api/v1', storage, onUnauthorized: () => { unauthorized++; }, fetchImpl: async (url, init) => { calls.push({ url, init }); return handler(url, init); } });
  return { api, calls, storage, unauthorized: () => unauthorized };
}

test('sends bearer token, JSON body and builds query strings without empty values', async () => {
  const { api, calls } = setup(() => res(200, { ok: true }));
  await api.post('/applications', { a: 1 });
  await api.get('/applications', { q: 'x y', status: '', page: 2, none: null });
  assert.equal(calls[0].init.headers.Authorization.startsWith('Bearer '), true);
  assert.equal(calls[0].init.headers['Content-Type'], 'application/json');
  assert.equal(calls[0].init.body, '{"a":1}');
  assert.equal(calls[1].url, '/api/v1/applications?q=x+y&page=2');
  assert.equal(calls[1].init.method, 'GET');
});

test('204 returns null; successful JSON is parsed', async () => {
  const { api } = setup((url, init) => (init.method === 'DELETE' ? res(204) : res(200, { id: 1 })));
  assert.equal(await api.del('/x/1'), null);
  assert.deepEqual(await api.get('/x/1'), { id: 1 });
});

test('401 on an authenticated call clears the token and signals session expiry', async () => {
  const { api, storage, unauthorized } = setup(() => res(401, { detail: 'Invalid token' }));
  await assert.rejects(api.get('/auth/me'), (e) => e instanceof ApiError && e.status === 401);
  assert.equal(storage.getItem('jt.token'), null);
  assert.equal(unauthorized(), 1);
});

test('a login failure (auth:false) does NOT trigger session expiry', async () => {
  const { api, unauthorized } = setup(() => res(401, { detail: 'Incorrect email or password' }), null);
  await assert.rejects(api.post('/auth/login/json', {}, { auth: false }), (e) => e.status === 401 && e.message === 'Incorrect email or password');
  assert.equal(unauthorized(), 0);
});

test('an expired or missing token is rejected locally without any network call', async () => {
  const { api, calls, unauthorized } = setup(() => res(200, {}), jwt(Math.floor(Date.now() / 1000) - 10));
  await assert.rejects(api.get('/applications'), (e) => e.status === 401);
  assert.equal(calls.length, 0);
  assert.equal(unauthorized(), 1);
  const none = setup(() => res(200, {}), null);
  await assert.rejects(none.api.get('/applications'), (e) => e.status === 401);
  assert.equal(none.calls.length, 0);
});

test('malformed tokens count as expired', () => {
  for (const t of ['', 'abc', 'a.b.c', 'a..c', `${b64({})}.${b64({})}.x`]) assert.equal(isTokenExpired(t), true, t);
  assert.equal(tokenExpiry(jwt(123)), 123);
});

test('validation errors (422) become per-field messages', () => {
  const { message, fieldErrors } = normalizeError(422, { detail: [
    { loc: ['body', 'salary_max'], msg: 'Value error, salary_min must be <= salary_max', type: 'value_error' },
    { loc: ['body', 'company_name'], msg: 'String should have at least 1 character' },
    { loc: ['body', 'company_name'], msg: 'second error is ignored' }] });
  assert.equal(message, 'Please correct the highlighted fields.');
  assert.deepEqual(fieldErrors, { salary_max: 'salary_min must be <= salary_max', company_name: 'String should have at least 1 character' });
});

test('429 mentions Retry-After; 5xx never leaks server detail; network failure is explained', async () => {
  assert.match(normalizeError(429, { detail: 'x' }, '30').message, /Try again in 30 s/);
  assert.equal(normalizeError(500, { detail: 'Traceback (most recent call last)' }).message.includes('Traceback'), false);
  assert.match(normalizeError(500, null).message, /server had a problem/);
  const { api } = setup(() => { throw new TypeError('fetch failed'); });
  await assert.rejects(api.get('/applications'), (e) => e.status === 0 && /Cannot reach the server/.test(e.message));
});

test('409 conflict message from the server is passed through (interview overlap)', async () => {
  const { api } = setup(() => res(409, { detail: 'Time slot overlaps with interview #4' }));
  await assert.rejects(api.post('/applications/1/interviews', {}), (e) => e.status === 409 && /overlaps/.test(e.message));
});

test('non-JSON error bodies are handled', async () => {
  const { api } = setup(() => res(502, undefined));
  await assert.rejects(api.get('/x'), (e) => e.status === 502 && /server had a problem/.test(e.message));
});

test('buildQuery', () => { assert.equal(buildQuery({}), ''); assert.equal(buildQuery({ a: 0, b: false }), '?a=0&b=false'); });
