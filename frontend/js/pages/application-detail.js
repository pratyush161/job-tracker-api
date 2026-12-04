import { h, replace, safeUrl } from '../dom.js';
import { api } from '../store.js';
import { STATUSES, label, formatDate, formatDateTime, formatSalary } from '../format.js';
import { load, badge, confirmDialog, toast, field, select, input, withBusy } from '../ui.js';
import { openApplicationForm } from './application-form.js';
import { openInterviewForm } from './interview-form.js';
import { statusBadge } from './applications.js';
import { ApiError } from '../api.js';

export default function applicationDetailPage({ params }) {
  const id = Number(params.id);
  const root = h('div', {});
  const refresh = () => load(root, async () => {
    const [app, history, interviews] = await Promise.all([
      api.get(`/applications/${id}`), api.get(`/applications/${id}/history`), api.get(`/applications/${id}/interviews`)]);
    return { app, history, interviews };
  }, ({ app, history, interviews }) => {
    const jobUrl = safeUrl(app.job_url);
    const statusSel = field('Change status', select(STATUSES.map((s) => [s, label(s)]), app.status));
    const noteIn = field('Note (optional)', input({ maxlength: 500 }));
    const changeBtn = h('button', { class: 'btn btn-primary', type: 'submit' }, 'Update status');
    const statusForm = h('form', { class: 'inline-form', onsubmit: async (e) => {
      e.preventDefault();
      try {
        await withBusy(changeBtn, () => api.post(`/applications/${id}/status`, { status: statusSel.control.value, note: noteIn.control.value.trim() || null }));
        toast('Status updated'); refresh();
      } catch (err) { if (!(err instanceof ApiError)) throw err; toast(err.message, 'error'); }
    } }, statusSel, noteIn, changeBtn);

    return h('div', {},
      h('p', {}, h('a', { href: '#/applications' }, '← All applications')),
      h('div', { class: 'page-head' }, h('h1', {}, `${app.company_name} – ${app.job_title}`),
        h('div', { class: 'row-actions' },
          h('button', { class: 'btn', type: 'button', onclick: () => openApplicationForm(app, refresh) }, 'Edit'),
          h('button', { class: 'btn btn-danger', type: 'button', onclick: async () => {
            if (!(await confirmDialog('Delete this application? Its interviews, reminders and history will be deleted too.', { confirmText: 'Delete', danger: true }))) return;
            try { await api.del(`/applications/${id}`); toast('Application deleted'); location.hash = '#/applications'; } catch (e) { toast(e.message, 'error'); }
          } }, 'Delete'))),
      h('div', { class: 'grid-2' },
        h('section', { class: 'panel' }, h('h2', {}, 'Details'),
          h('dl', { class: 'details' },
            h('dt', {}, 'Status'), h('dd', {}, statusBadge(app.status)),
            h('dt', {}, 'Applied'), h('dd', {}, formatDate(app.applied_date) || '—'),
            h('dt', {}, 'Location'), h('dd', {}, app.location || '—'),
            h('dt', {}, 'Job type'), h('dd', {}, label(app.job_type) || '—'),
            h('dt', {}, 'Source'), h('dd', {}, app.source || '—'),
            h('dt', {}, 'Salary'), h('dd', {}, formatSalary(app.salary_min, app.salary_max, app.currency) || '—'),
            h('dt', {}, 'Contact'), h('dd', {}, [app.contact_name, app.contact_email].filter(Boolean).join(' · ') || '—'),
            h('dt', {}, 'Posting'), h('dd', {}, jobUrl ? h('a', { href: jobUrl, target: '_blank', rel: 'noopener noreferrer nofollow' }, 'Open job posting') : (app.job_url ? 'Invalid link hidden' : '—')),
            h('dt', {}, 'Notes'), h('dd', { class: 'pre' }, app.notes || '—')),
          statusForm),
        h('section', { class: 'panel' }, h('h2', {}, 'Status history'),
          history.length ? h('ol', { class: 'timeline', 'data-testid': 'history' }, history.map((e) => h('li', {},
            h('strong', {}, e.old_status ? `${label(e.old_status)} → ${label(e.new_status)}` : `Created as ${label(e.new_status)}`),
            h('span', {}, formatDateTime(e.changed_at)), e.note ? h('em', {}, e.note) : null))) : h('p', { class: 'hint' }, 'No history.'))),
      h('section', { class: 'panel' },
        h('div', { class: 'page-head' }, h('h2', {}, 'Interviews'),
          h('button', { class: 'btn btn-primary', type: 'button', 'data-testid': 'schedule-interview', onclick: () => openInterviewForm({ application: app }, refresh) }, '+ Schedule interview')),
        interviews.length ? h('ul', { class: 'list' }, interviews.map((i) => h('li', {},
          h('strong', {}, `${label(i.interview_type)} · ${formatDateTime(i.scheduled_at)}`), badge(label(i.status), i.status),
          h('span', {}, `${i.duration_minutes} min`))) ) : h('p', { class: 'hint' }, 'No interviews scheduled for this application.')));
  });
  refresh();
  return root;
}
