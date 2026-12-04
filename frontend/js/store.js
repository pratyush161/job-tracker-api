import { createApi, isTokenExpired, tokenExpiry } from './api.js';
import { buildHash } from './router.js';

const listeners = new Set();
export const state = { user: null, unread: 0 };
let expiryTimer = null;

export const api = createApi({
  baseUrl: document.querySelector('meta[name="jt-api-base"]')?.content || '/api/v1',
  onUnauthorized: () => endSession(true),
});

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
const emit = () => listeners.forEach((fn) => fn(state));

export const isAuthenticated = () => Boolean(api.getToken()) && !isTokenExpired(api.getToken());

function scheduleExpiry() {
  clearTimeout(expiryTimer);
  const exp = tokenExpiry(api.getToken() || '');
  if (!exp) return;
  const ms = Math.min(exp * 1000 - Date.now(), 2 ** 31 - 1);
  expiryTimer = setTimeout(() => endSession(true), Math.max(ms, 0));
}

export function endSession(expired = false) {
  api.setToken(null);
  clearTimeout(expiryTimer);
  state.user = null;
  state.unread = 0;
  emit();
  location.hash = buildHash('/login', expired ? { expired: '1' } : {});
}

export async function login(email, password) {
  const data = await api.post('/auth/login/json', { email, password }, { auth: false });
  api.setToken(data.access_token);
  scheduleExpiry();
  state.user = await api.get('/auth/me');
  emit();
}

export async function register(payload) {
  await api.post('/auth/register', payload, { auth: false });
  await login(payload.email, payload.password);
}

export async function restoreSession() {
  if (!isAuthenticated()) return false;
  try {
    state.user = await api.get('/auth/me');
    scheduleExpiry();
    emit();
    return true;
  } catch {
    return false;
  }
}

export async function refreshUnread() {
  if (!isAuthenticated()) return;
  try {
    state.unread = (await api.get('/notifications/unread-count')).unread;
    emit();
  } catch {
    /* badge is best-effort */
  }
}
