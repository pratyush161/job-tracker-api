import { h, safeUrl } from '../dom.js';
import { api } from '../store.js';
import { buildHash } from '../router.js';
import { label, formatDateTime, INTERVIEW_STATUSES } from '../format.js';
import { load, emptyState, badge, confirmDialog, toast, select } from '../ui.js';
import { openInterviewForm } from './interview-form.js';

const PAGE = 15;

export default function interviewsPage({ query }) {
  const state = { status: query.status || '', upcoming: query.upcoming || '', page: Number(query.page) || 1 };
  const go = (patch) => { Object.assign(state, patch); location.hash = buildHash('/interviews', state); };
  const results = h('div', { 'aria-live': 'polite' });
  const status = select([['', 'All statuses'], ...INTERVIEW_STATUSES.map((s) => [s, label(s)])], state.status, { 'aria-label': 'Filter by status' });
  status.addEventListener('change', () => go({ status: status.value, page: 1 }));
  const upcoming = select([['', 'All dates'], ['1', 'Upcoming only']], state.upcoming, { 'aria-label': 'Filter by date' });
  upcoming.addEventListener('change', () => go({ upcoming: upcoming.value, page: 1 }));

  const act = async (fn, okMsg) => { try { await fn(); toast(okMsg); refresh(); } catch (e) { toast(e.message, 'error'); } };
  const refresh = () => load(results, async () => {
    // fetch one extra row to know whether a next page exists (the endpoint returns a plain list)
    const rows = await api.get('/interviews', { status: state.status, upcoming_only: state.upcoming ? 'true' : '', limit: PAGE + 1, offset: (state.page - 1) * PAGE });
    return { rows: rows.slice(0, PAGE), hasNext: rows.length > PAGE };
  }, ({ rows, hasNext }) => {
    if (!rows.length) return emptyState('No interviews found', state.status || state.upcoming ? 'Try different filters.' : 'Schedule one from here or from an application.');
    return h('div', {},
      h('ul', { class: 'cards' }, rows.map((i) => {
        const link = safeUrl(i.meeting_link);
        return h('li', { class: 'card', 'data-testid': 'interview-row' },
          h('div', {}, h('strong', {}, formatDateTime(i.scheduled_at)), ' ', badge(label(i.status), i.status)),
          h('div', {}, `${label(i.interview_type)} · ${i.duration_minutes} min · `, h('a', { href: `#/applications/${i.application_id}` }, 'View application')),
          i.location ? h('div', {}, `Location: ${i.location}`) : null,
          link ? h('div', {}, h('a', { href: link, target: '_blank', rel: 'noopener noreferrer nofollow' }, 'Join meeting')) : null,
          i.interviewer_name ? h('div', {}, `Interviewer: ${i.interviewer_name}`) : null,
          h('div', { class: 'row-actions' },
            h('button', { class: 'btn btn-sm', type: 'button', onclick: () => openInterviewForm({ interview: i }, refresh) }, 'Edit / reschedule'),
            i.status === 'scheduled' ? h('button', { class: 'btn btn-sm', type: 'button', onclick: () => act(() => api.patch(`/interviews/${i.id}`, { status: 'completed' }), 'Marked as completed') }, 'Mark completed') : null,
            i.status === 'scheduled' ? h('button', { class: 'btn btn-sm', type: 'button', onclick: async () => {
              if (await confirmDialog('Cancel this interview?', { confirmText: 'Cancel interview', danger: true })) act(() => api.patch(`/interviews/${i.id}`, { status: 'cancelled' }), 'Interview cancelled');
            } }, 'Cancel') : null,
            h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: async () => {
              if (await confirmDialog('Delete this interview permanently?', { confirmText: 'Delete', danger: true })) act(() => api.del(`/interviews/${i.id}`), 'Interview deleted');
            } }, 'Delete')));
      })),
      h('nav', { class: 'pager', 'aria-label': 'Pagination' },
        h('button', { class: 'btn', type: 'button', disabled: state.page <= 1, onclick: () => go({ page: state.page - 1 }) }, '‹ Previous'),
        h('span', {}, `Page ${state.page}`),
        h('button', { class: 'btn', type: 'button', disabled: !hasNext, onclick: () => go({ page: state.page + 1 }) }, 'Next ›')));
  });

  const root = h('div', {}, h('div', { class: 'page-head' }, h('h1', {}, 'Interviews'),
    h('button', { class: 'btn btn-primary', type: 'button', 'data-testid': 'new-interview', onclick: () => openInterviewForm({}, refresh) }, '+ Schedule interview')),
    h('div', { class: 'toolbar' }, status, upcoming), results);
  refresh();
  return root;
}
