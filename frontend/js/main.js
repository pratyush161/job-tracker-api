import { h, replace } from './dom.js';
import { parseHash, matchRoute, buildHash } from './router.js';
import { state, subscribe, isAuthenticated, restoreSession, endSession, refreshUnread } from './store.js';
import { loginPage, registerPage } from './pages/auth.js';
import dashboardPage from './pages/dashboard.js';
import applicationsPage from './pages/applications.js';
import applicationDetailPage from './pages/application-detail.js';
import interviewsPage from './pages/interviews.js';
import remindersPage from './pages/reminders.js';
import notificationsPage from './pages/notifications.js';

const ROUTES = [
  { pattern: '/login', page: loginPage, public: true },
  { pattern: '/register', page: registerPage, public: true },
  { pattern: '/', page: dashboardPage, nav: 'dashboard' },
  { pattern: '/applications', page: applicationsPage, nav: 'applications' },
  { pattern: '/applications/:id', page: applicationDetailPage, nav: 'applications' },
  { pattern: '/interviews', page: interviewsPage, nav: 'interviews' },
  { pattern: '/reminders', page: remindersPage, nav: 'reminders' },
  { pattern: '/notifications', page: notificationsPage, nav: 'notifications' },
];
const NAV = [['dashboard', '/', 'Dashboard'], ['applications', '/applications', 'Applications'], ['interviews', '/interviews', 'Interviews'],
  ['reminders', '/reminders', 'Reminders'], ['notifications', '/notifications', 'Notifications']];

const app = document.getElementById('app');
let currentNav = '';
let unreadTimer = null;

function header() {
  return h('header', { class: 'topbar' },
    h('a', { class: 'brand', href: '#/' }, 'Job Tracker'),
    h('nav', { 'aria-label': 'Main' }, h('ul', {}, NAV.map(([key, path, text]) => h('li', {},
      h('a', { href: `#${path}`, 'aria-current': key === currentNav ? 'page' : null },
        text, key === 'notifications' && state.unread > 0 ? h('span', { class: 'count', 'data-testid': 'unread-badge', 'aria-label': `${state.unread} unread` }, state.unread > 99 ? '99+' : state.unread) : null))))),
    h('div', { class: 'user' }, h('span', { class: 'user-name', 'data-testid': 'user-name' }, state.user?.full_name || ''),
      h('button', { class: 'btn btn-sm', type: 'button', 'data-testid': 'logout', onclick: () => endSession(false) }, 'Log out')));
}

let view;
function paintChrome() {
  const existing = document.querySelector('.topbar');
  if (existing && isAuthenticated()) existing.replaceWith(header());
}

async function render() {
  const { path, query } = parseHash(location.hash);
  const match = matchRoute(ROUTES, path);
  const authed = isAuthenticated();
  if (!match) { location.hash = buildHash('/'); return; }
  if (!match.route.public && !authed) { location.hash = buildHash('/login', { next: path }); return; }
  if (match.route.public && authed) { location.hash = buildHash('/'); return; }
  if (!match.route.public && !state.user && !(await restoreSession())) { location.hash = buildHash('/login', { expired: '1' }); return; }

  const activeId = document.activeElement?.id; // keep typing focus when only the query string changed
  currentNav = match.route.nav || '';
  const page = match.route.page({ params: match.params, query });
  if (match.route.public) {
    replace(app, page);
    clearInterval(unreadTimer);
  } else {
    view = h('main', { id: 'main', class: 'content', tabindex: '-1' }, page);
    replace(app, header(), view);
    view.focus({ preventScroll: true });
    refreshUnread();
    clearInterval(unreadTimer);
    unreadTimer = setInterval(refreshUnread, 60000);
  }
  if (activeId === 'search-applications') {
    const el = document.getElementById(activeId);
    el?.focus();
    el?.setSelectionRange?.(el.value.length, el.value.length);
  }
  document.title = `${match.route.nav ? NAV.find((n) => n[0] === match.route.nav)[2] : 'Sign in'} · Job Tracker`;
}

subscribe(paintChrome);
window.addEventListener('hashchange', render);
render();
