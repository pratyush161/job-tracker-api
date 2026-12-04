// HTTP client for the Job Tracker API. Framework independent: `fetch` and storage are injectable,
// so this module is unit-tested under Node without a browser.

export class ApiError extends Error {
  constructor(status, message, { fieldErrors = {}, retryAfter = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.retryAfter = retryAfter;
  }
}

/** Convert the backend's error payloads into { message, fieldErrors }. */
export function normalizeError(status, payload, retryAfter = null) {
  const detail = payload && typeof payload === 'object' ? payload.detail : undefined;
  if (Array.isArray(detail)) {
    const fieldErrors = {};
    for (const item of detail) {
      const loc = Array.isArray(item.loc) ? item.loc.filter((p) => p !== 'body' && p !== 'query') : [];
      const field = loc.length ? String(loc[loc.length - 1]) : '_';
      if (!(field in fieldErrors)) fieldErrors[field] = String(item.msg || 'Invalid value').replace(/^Value error, /, '');
    }
    return { message: 'Please correct the highlighted fields.', fieldErrors };
  }
  if (status === 429) {
    const wait = retryAfter ? ` Try again in ${retryAfter} s.` : ' Please try again shortly.';
    return { message: `Too many requests.${wait}`, fieldErrors: {} };
  }
  if (status >= 500) return { message: 'The server had a problem. Please try again.', fieldErrors: {} }; // never show 5xx internals
  if (typeof detail === 'string' && detail) return { message: detail, fieldErrors: {} };
  if (status === 0) return { message: 'Cannot reach the server. Check your connection and try again.', fieldErrors: {} };
  if (status === 413) return { message: 'The request is too large.', fieldErrors: {} };
  return { message: `Request failed (${status}).`, fieldErrors: {} };
}

export function buildQuery(params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    search.append(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

/** Decode a JWT's expiry (seconds since epoch) WITHOUT verifying it; the server is the authority. */
export function tokenExpiry(token) {
  try {
    const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const json = typeof atob === 'function' ? atob(part) : Buffer.from(part, 'base64').toString('utf8');
    const exp = JSON.parse(json).exp;
    return typeof exp === 'number' ? exp : null;
  } catch {
    return null;
  }
}

export function isTokenExpired(token, nowMs = Date.now(), skewSeconds = 5) {
  const exp = tokenExpiry(token);
  return exp === null || exp * 1000 <= nowMs + skewSeconds * 1000;
}

const TOKEN_KEY = 'jt.token';

export function createApi({
  baseUrl = '/api/v1',
  fetchImpl = (...args) => globalThis.fetch(...args),
  storage = globalThis.sessionStorage,
  onUnauthorized = () => {},
  timeoutMs = 20000,
} = {}) {
  const getToken = () => {
    try {
      return storage?.getItem(TOKEN_KEY) || null;
    } catch {
      return null;
    }
  };
  const setToken = (token) => {
    try {
      if (token) storage?.setItem(TOKEN_KEY, token);
      else storage?.removeItem(TOKEN_KEY);
    } catch {
      /* storage unavailable */
    }
  };

  async function request(method, path, { query, body, auth = true } = {}) {
    const headers = { Accept: 'application/json' };
    const token = getToken();
    if (auth) {
      if (!token || isTokenExpired(token)) {
        setToken(null);
        onUnauthorized();
        throw new ApiError(401, 'Your session has expired. Please sign in again.');
      }
      headers.Authorization = `Bearer ${token}`;
    }
    let payload;
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      payload = JSON.stringify(body);
    }
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    let response;
    try {
      response = await fetchImpl(`${baseUrl}${path}${buildQuery(query)}`, {
        method,
        headers,
        body: payload,
        signal: controller?.signal,
        credentials: 'same-origin',
        cache: 'no-store',
      });
    } catch {
      throw new ApiError(0, normalizeError(0, null).message);
    } finally {
      if (timer) clearTimeout(timer);
    }

    if (response.status === 204) return null;
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (response.ok) return data;

    const retryAfter = response.headers?.get?.('Retry-After') ?? null;
    const { message, fieldErrors } = normalizeError(response.status, data, retryAfter);
    if (response.status === 401 && auth) {
      setToken(null);
      onUnauthorized();
      throw new ApiError(401, 'Your session has expired. Please sign in again.');
    }
    throw new ApiError(response.status, message, { fieldErrors, retryAfter });
  }

  return {
    getToken,
    setToken,
    get: (path, query) => request('GET', path, { query }),
    post: (path, body, opts = {}) => request('POST', path, { body, ...opts }),
    put: (path, body) => request('PUT', path, { body }),
    patch: (path, body) => request('PATCH', path, { body }),
    del: (path) => request('DELETE', path),
    request,
  };
}
