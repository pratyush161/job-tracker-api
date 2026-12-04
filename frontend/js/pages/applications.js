import { h, replace, debounce, safeUrl } from '../dom.js';
import { api } from '../store.js';
import { buildHash } from '../router.js';
import { STATUSES, JOB_TYPES, label, formatDate, formatSalary } from '../format.js';
import { load, emptyState, pagination, badge, confirmDialog, toast, input, select } from '../ui.js';
import { openApplicationForm } from './application-form.js';

export const statusBadge = (s) => badge(label(s), s);

export default function applicationsPage({ query }) {
  const state = {
    q: query.q || '', status: query.status || '', job_type: query.job_type || '',
    sort_by: query.sort_by || 'created_at', order: query.order || 'desc', page: Number(query.page) || 1,
  };
  const results = h('div', { 'aria-live': 'polite' });
  const go = (patch) => { Object.assign(state, patch); location.hash = buildHash('/applications', state); };

  const search = input({ id: 'search-applications', type: 'search', value: state.q, placeholder: 'Search company or title…', 'aria-label': 'Search applications', maxlength: 100 });
  search.addEventListener('input', debounce(() => go({ q: search.value.trim(), page: 1 }), 350));
  const status = select([['', 'All statuses'], ...STATUSES.map((s) => [s, label(s)])], state.status, { 'aria-label': 'Filter by status' });
  status.addEventListener('change', () => go({ status: status.value, page: 1 }));
  const type = select([['', 'All job types'], ...JOB_TYPES.map((s) => [s, label(s)])], state.job_type, { 'aria-label': 'Filter by job type' });
  type.addEventListener('change', () => go({ job_type: type.value, page: 1 }));
  const sort = select([['created_at', 'Date added'], ['updated_at', 'Last updated'], ['applied_date', 'Applied date'], ['company_name', 'Company'], ['job_title', 'Job title']], state.sort_by, { 'aria-label': 'Sort by' });
  sort.addEventListener('change', () => go({ sort_by: sort.value, page: 1 }));
  const order = h('button', { class: 'btn', type: 'button', 'aria-label': `Sort order: ${state.order === 'asc' ? 'ascending' : 'descending'}. Click to reverse`,
    onclick: () => go({ order: state.order === 'asc' ? 'desc' : 'asc', page: 1 }) }, state.order === 'asc' ? '↑ Asc' : '↓ Desc');

  const refresh = () => load(results, () => api.get('/applications', {
    q: state.q, status: state.status, job_type: state.job_type, sort_by: state.sort_by, order: state.order, page: state.page, page_size: 15,
  }), (data) => {
    if (data.pages && state.page > data.pages) { go({ page: data.pages }); return h('div', {}); }
    if (!data.items.length) {
      const filtered = state.q || state.status || state.job_type;
      return emptyState(filtered ? 'No applications match your filters' : 'No applications yet',
        filtered ? 'Try clearing the search or filters.' : 'Track your first job application.',
        filtered ? h('button', { class: 'btn', type: 'button', onclick: () => go({ q: '', status: '', job_type: '', page: 1 }) }, 'Clear filters')
          : h('button', { class: 'btn btn-primary', type: 'button', onclick: () => openApplicationForm(null, refresh) }, 'New application'));
    }
    return h('div', {},
      h('div', { class: 'scroll-x' }, h('table', { class: 'table responsive' },
        h('caption', { class: 'sr-only' }, 'Job applications'),
        h('thead', {}, h('tr', {}, ['Company', 'Title', 'Status', 'Applied', 'Source', 'Salary', 'Actions'].map((c) => h('th', { scope: 'col' }, c)))),
        h('tbody', {}, data.items.map((a) => h('tr', { 'data-testid': 'application-row' },
          h('td', { 'data-label': 'Company' }, h('a', { href: `#/applications/${a.id}` }, a.company_name)),
          h('td', { 'data-label': 'Title' }, a.job_title),
          h('td', { 'data-label': 'Status' }, statusBadge(a.status)),
          h('td', { 'data-label': 'Applied' }, formatDate(a.applied_date) || '—'),
          h('td', { 'data-label': 'Source' }, a.source || '—'),
          h('td', { 'data-label': 'Salary' }, formatSalary(a.salary_min, a.salary_max, a.currency) || '—'),
          h('td', { 'data-label': 'Actions', class: 'row-actions' },
            h('button', { class: 'btn btn-sm', type: 'button', 'aria-label': `Edit ${a.company_name}`, onclick: () => openApplicationForm(a, refresh) }, 'Edit'),
            h('button', { class: 'btn btn-sm btn-danger', type: 'button', 'aria-label': `Delete ${a.company_name}`, onclick: async () => {
              if (!(await confirmDialog(`Delete the application to ${a.company_name}? Its interviews, reminders and history will be deleted too.`, { confirmText: 'Delete', danger: true }))) return;
              try { await api.del(`/applications/${a.id}`); toast('Application deleted'); refresh(); } catch (e) { toast(e.message, 'error'); }
            } }, 'Delete')))))) ),
      pagination({ page: data.page, pages: data.pages, total: data.total, onPage: (p) => go({ page: p }) }));
  });

  const root = h('div', {},
    h('div', { class: 'page-head' }, h('h1', {}, 'Applications'),
      h('button', { class: 'btn btn-primary', type: 'button', 'data-testid': 'new-application', onclick: () => openApplicationForm(null, refresh) }, '+ New application')),
    h('div', { class: 'toolbar', role: 'search' }, search, status, type, sort, order), results);
  refresh();
  return root;
}
