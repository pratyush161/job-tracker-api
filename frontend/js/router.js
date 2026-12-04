// Hash router: "#/applications/12?page=2" -> { path: "/applications/12", query: { page: "2" } }.

export function parseHash(hash) {
  const raw = (hash || '').replace(/^#/, '') || '/';
  const [path, queryString = ''] = raw.split('?');
  const query = Object.fromEntries(new URLSearchParams(queryString));
  return { path: path.startsWith('/') ? path : `/${path}`, query };
}

export function buildHash(path, query = {}) {
  const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== '' && v != null)).toString();
  return `#${path}${qs ? `?${qs}` : ''}`;
}

/** routes: [{ pattern: '/applications/:id', ...rest }]; returns { route, params } or null. */
export function matchRoute(routes, path) {
  for (const route of routes) {
    const names = [];
    const regex = new RegExp(
      `^${route.pattern.replace(/:([A-Za-z_]+)/g, (_, n) => (names.push(n), '([^/]+)'))}/?$`,
    );
    const m = regex.exec(path);
    if (m) return { route, params: Object.fromEntries(names.map((n, i) => [n, decodeURIComponent(m[i + 1])])) };
  }
  return null;
}

/** Only allow in-app redirect targets such as "/applications" (no open redirects). */
export function safeNext(next) {
  return typeof next === 'string' && /^\/[A-Za-z0-9/_-]*$/.test(next) && !next.startsWith('//') ? next : '/';
}
