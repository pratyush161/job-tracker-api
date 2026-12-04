import { h } from '../dom.js';
import { api, refreshUnread } from '../store.js';
import { buildHash } from '../router.js';
import { label, formatDateTime } from '../format.js';
import { load, emptyState, badge, toast, select, confirmDialog } from '../ui.js';

const PAGE = 20;

export default function notificationsPage({ query }) {
  const state = { unread: query.unread || '', page: Number(query.page) || 1 };
  const go = (patch) => { Object.assign(state, patch); location.hash = buildHash('/notifications', state); };
  const results = h('div', { 'aria-live': 'polite' });
  const filter = select([['', 'All'], ['1', 'Unread only']], state.unread, { 'aria-label': 'Filter notifications' });
  filter.addEventListener('change', () => go({ unread: filter.value, page: 1 }));
  const act = async (fn, msg) => { try { await fn(); if (msg) toast(msg); refresh(); refreshUnread(); } catch (e) { toast(e.message, 'error'); } };

  const refresh = () => load(results, async () => {
    const rows = await api.get('/notifications', { unread_only: state.unread ? 'true' : '', limit: PAGE + 1, offset: (state.page - 1) * PAGE });
    return { rows: rows.slice(0, PAGE), hasNext: rows.length > PAGE };
  }, ({ rows, hasNext }) => {
    refreshUnread();
    if (!rows.length) return emptyState(state.unread ? 'No unread notifications' : 'No notifications yet', 'Reminders and status changes will show up here.');
    return h('div', {},
      h('ul', { class: 'cards' }, rows.map((n) => h('li', { class: `card${n.is_read ? '' : ' unread'}`, 'data-testid': 'notification-row' },
        h('div', {}, h('strong', {}, n.title), ' ', badge(label(n.type), 'info'), n.is_read ? null : badge('New', 'offer')),
        n.message ? h('div', { class: 'pre' }, n.message) : null,
        h('div', { class: 'hint' }, formatDateTime(n.created_at)),
        h('div', { class: 'row-actions' },
          n.application_id ? h('a', { class: 'btn btn-sm', href: `#/applications/${n.application_id}` }, 'View application') : null,
          n.is_read ? null : h('button', { class: 'btn btn-sm', type: 'button', onclick: () => act(() => api.patch(`/notifications/${n.id}/read`, {}), null) }, 'Mark as read'),
          h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: async () => {
            if (await confirmDialog('Delete this notification?', { confirmText: 'Delete', danger: true })) act(() => api.del(`/notifications/${n.id}`), 'Notification deleted');
          } }, 'Delete'))))),
      h('nav', { class: 'pager', 'aria-label': 'Pagination' },
        h('button', { class: 'btn', type: 'button', disabled: state.page <= 1, onclick: () => go({ page: state.page - 1 }) }, '‹ Previous'),
        h('span', {}, `Page ${state.page}`),
        h('button', { class: 'btn', type: 'button', disabled: !hasNext, onclick: () => go({ page: state.page + 1 }) }, 'Next ›')));
  });

  const root = h('div', {}, h('div', { class: 'page-head' }, h('h1', {}, 'Notifications'),
    h('button', { class: 'btn', type: 'button', 'data-testid': 'mark-all-read', onclick: () => act(() => api.post('/notifications/read-all', {}), 'All notifications marked as read') }, 'Mark all as read')),
    h('div', { class: 'toolbar' }, filter), results);
  refresh();
  return root;
}
