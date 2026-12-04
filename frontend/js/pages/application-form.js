import { h } from '../dom.js';
import { api } from '../store.js';
import { ApiError } from '../api.js';
import { STATUSES, JOB_TYPES, label, emptyToNull } from '../format.js';
import { validate, rules, salaryRangeRule } from '../validate.js';
import { field, input, textarea, select, openDialog, showFieldErrors, formBanner, setBanner, withBusy, toast } from '../ui.js';

const RULES = {
  company_name: [rules.required('Company'), rules.maxLen('Company', 255)],
  job_title: [rules.required('Job title'), rules.maxLen('Job title', 255)],
  job_url: [rules.httpUrl, rules.maxLen('Job URL', 1000)],
  location: [rules.maxLen('Location', 255)],
  source: [rules.maxLen('Source', 100)],
  salary_min: [rules.nonNegativeInt('Minimum salary')],
  salary_max: [rules.nonNegativeInt('Maximum salary')],
  currency: [(v) => (/^[A-Za-z]{3}$/.test((v || '').trim()) ? null : 'Use a 3-letter currency code, e.g. USD')],
  applied_date: [rules.notFuture('Applied date')],
  contact_name: [rules.maxLen('Contact name', 255)],
  contact_email: [rules.email],
};

/** Create (app === null) or edit an application in a dialog. `onSaved(savedApplication)` runs after success. */
export function openApplicationForm(app, onSaved) {
  const v = app || {};
  const f = {
    company_name: field('Company *', input({ value: v.company_name ?? '', maxlength: 255, required: true, autocomplete: 'off' })),
    job_title: field('Job title *', input({ value: v.job_title ?? '', maxlength: 255, required: true })),
    job_url: field('Job posting URL', input({ type: 'url', value: v.job_url ?? '', maxlength: 1000, placeholder: 'https://…' })),
    location: field('Location', input({ value: v.location ?? '' })),
    job_type: field('Job type', select([['', '—'], ...JOB_TYPES.map((t) => [t, label(t)])], v.job_type ?? '')),
    source: field('Source', input({ value: v.source ?? '', placeholder: 'LinkedIn, referral…' })),
    salary_min: field('Salary min', input({ type: 'number', min: 0, step: 1000, value: v.salary_min ?? '' })),
    salary_max: field('Salary max', input({ type: 'number', min: 0, step: 1000, value: v.salary_max ?? '' })),
    currency: field('Currency', input({ value: v.currency ?? 'USD', maxlength: 3 })),
    applied_date: field('Applied date', input({ type: 'date', value: v.applied_date ?? '' })),
    contact_name: field('Contact name', input({ value: v.contact_name ?? '' })),
    contact_email: field('Contact email', input({ type: 'email', value: v.contact_email ?? '' })),
    notes: field('Notes', textarea({ value: v.notes ?? '' })),
  };
  if (!app) f.status = field('Status', select(STATUSES.map((s) => [s, label(s)]), 'applied'));

  const banner = formBanner();
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, app ? 'Save changes' : 'Create application');
  let dialog;
  const form = h('form', { novalidate: true, class: 'form-grid',
    onsubmit: async (e) => {
      e.preventDefault();
      setBanner(banner, '');
      const values = Object.fromEntries(Object.entries(f).map(([k, w]) => [k, w.control.value]));
      const errors = { ...validate(values, RULES), ...salaryRangeRule(values) };
      if (showFieldErrors(f, errors)) return;
      const body = emptyToNull(values);
      for (const k of ['salary_min', 'salary_max']) body[k] = values[k] === '' ? null : Number(values[k]);
      body.currency = values.currency.trim().toUpperCase();
      try {
        const saved = await withBusy(submit, () => (app ? api.patch(`/applications/${app.id}`, body) : api.post('/applications', body)));
        toast(app ? 'Application updated' : 'Application created');
        dialog.close();
        onSaved?.(saved);
      } catch (err) {
        if (!(err instanceof ApiError)) throw err;
        if (!showFieldErrors(f, err.fieldErrors || {})) setBanner(banner, err.message);
        else setBanner(banner, err.message);
      }
    } },
    banner, ...Object.values(f),
    h('div', { class: 'actions span-all' }, h('button', { class: 'btn', type: 'button', onclick: () => dialog.close() }, 'Cancel'), submit));
  dialog = openDialog(app ? 'Edit application' : 'New application', form, { wide: true });
  Object.values(f)[0].control.focus();
}
