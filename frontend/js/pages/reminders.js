import { h } from '../dom.js';
import { api, refreshUnread } from '../store.js';
import { ApiError } from '../api.js';
import { buildHash } from '../router.js';
import { formatDateTime, toLocalInput, fromLocalInput, emptyToNull, relativeTime } from '../format.js';
import { validate, rules } from '../validate.js';
import { load, emptyState, badge, confirmDialog, toast, field, input, textarea, select, openDialog, showFieldErrors, formBanner, setBanner, withBusy, applicationPicker, pagination } from '../ui.js';

const PAGE = 15;

function openReminderForm(reminder, onSaved) {
  const v = reminder || {};
  const f = {
    title: field('Title *', input({ value: v.title ?? '', maxlength: 255, required: true })),
    remind_at: field('Remind me at *', input({ type: 'datetime-local', value: v.remind_at ? toLocalInput(v.remind_at) : '', required: true }),
      { hint: 'Your local time zone' }),
    message: field('Message', textarea({ value: v.message ?? '' })),
  };
  let chosen = null;
  const picker = reminder ? null : field('Related application (optional)', applicationPicker(api, { onChange: (a) => { chosen = a; } }));
  const banner = formBanner();
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, reminder ? 'Save changes' : 'Create reminder');
  let dialog;
  const form = h('form', { novalidate: true, class: 'form-grid', onsubmit: async (e) => {
    e.preventDefault();
    setBanner(banner, '');
    const values = Object.fromEntries(Object.entries(f).map(([k, w]) => [k, w.control.value]));
    const errors = validate(values, { title: [rules.required('Title'), rules.maxLen('Title', 255)], remind_at: [rules.dateTime('Reminder time')] });
    if (showFieldErrors(f, errors)) return;
    const body = emptyToNull(values);
    body.remind_at = fromLocalInput(values.remind_at);
    if (!reminder && chosen) body.application_id = chosen.id;
    try {
      const saved = await withBusy(submit, () => (reminder ? api.patch(`/reminders/${reminder.id}`, body) : api.post('/reminders', body)));
      toast(reminder ? 'Reminder updated' : 'Reminder created');
      dialog.close();
      onSaved?.(saved);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      showFieldErrors(f, err.fieldErrors || {});
      setBanner(banner, err.message);
    }
  } }, banner, f.title, f.remind_at, f.message, picker ? h('div', { class: 'span-all' }, picker) : null,
  h('div', { class: 'actions span-all' }, h('button', { class: 'btn', type: 'button', onclick: () => dialog.close() }, 'Cancel'), submit));
  dialog = openDialog(reminder ? 'Edit / reschedule reminder' : 'New reminder', form);
}

export default function remindersPage({ query }) {
  const state = { filter: query.filter || '', page: Number(query.page) || 1 };
  const go = (patch) => { Object.assign(state, patch); location.hash = buildHash('/reminders', state); };
  const results = h('div', { 'aria-live': 'polite' });
  const filter = select([['', 'All'], ['pending', 'Open (not completed)'], ['completed', 'Completed']], state.filter, { 'aria-label': 'Filter reminders' });
  filter.addEventListener('change', () => go({ filter: filter.value, page: 1 }));
  const act = async (fn, msg) => { try { await fn(); toast(msg); refresh(); refreshUnread(); } catch (e) { toast(e.message, 'error'); } };

  const refresh = () => load(results, async () => {
    const rows = await api.get('/reminders', { is_completed: state.filter === 'pending' ? 'false' : state.filter === 'completed' ? 'true' : '', limit: PAGE + 1, offset: (state.page - 1) * PAGE });
    return { rows: rows.slice(0, PAGE), hasNext: rows.length > PAGE };
  }, ({ rows, hasNext }) => {
    if (!rows.length) return emptyState('No reminders', 'Create a reminder to follow up on an application.',
      h('button', { class: 'btn btn-primary', type: 'button', onclick: () => openReminderForm(null, refresh) }, 'New reminder'));
    return h('div', {},
      h('ul', { class: 'cards' }, rows.map((r) => h('li', { class: `card${r.is_completed ? ' done' : ''}`, 'data-testid': 'reminder-row' },
        h('div', {}, h('strong', {}, r.title), ' ',
          r.is_completed ? badge('Completed', 'accepted') : r.notified ? badge('Delivered', 'info') : badge('Pending', 'neutral'),
          r.failed_at ? badge('Delivery failed', 'rejected') : null),
        h('div', {}, `${formatDateTime(r.remind_at)} (${relativeTime(r.remind_at)})`),
        r.message ? h('div', { class: 'pre' }, r.message) : null,
        r.application_id ? h('div', {}, h('a', { href: `#/applications/${r.application_id}` }, 'View application')) : null,
        h('div', { class: 'row-actions' },
          h('button', { class: 'btn btn-sm', type: 'button', onclick: () => act(() => api.patch(`/reminders/${r.id}`, { is_completed: !r.is_completed }), r.is_completed ? 'Reminder re-opened' : 'Reminder completed') }, r.is_completed ? 'Re-open' : 'Complete'),
          h('button', { class: 'btn btn-sm', type: 'button', onclick: () => openReminderForm(r, () => { refresh(); refreshUnread(); }) }, 'Edit / reschedule'),
          h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: async () => {
            if (await confirmDialog('Delete this reminder?', { confirmText: 'Delete', danger: true })) act(() => api.del(`/reminders/${r.id}`), 'Reminder deleted');
          } }, 'Delete'))))),
      h('nav', { class: 'pager', 'aria-label': 'Pagination' },
        h('button', { class: 'btn', type: 'button', disabled: state.page <= 1, onclick: () => go({ page: state.page - 1 }) }, '‹ Previous'),
        h('span', {}, `Page ${state.page}`),
        h('button', { class: 'btn', type: 'button', disabled: !hasNext, onclick: () => go({ page: state.page + 1 }) }, 'Next ›')));
  });

  const root = h('div', {}, h('div', { class: 'page-head' }, h('h1', {}, 'Reminders'),
    h('button', { class: 'btn btn-primary', type: 'button', 'data-testid': 'new-reminder', onclick: () => openReminderForm(null, () => { refresh(); refreshUnread(); }) }, '+ New reminder')),
    h('div', { class: 'toolbar' }, filter), results);
  refresh();
  return root;
}
