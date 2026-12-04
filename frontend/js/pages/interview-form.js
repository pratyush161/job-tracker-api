import { h } from '../dom.js';
import { api } from '../store.js';
import { ApiError } from '../api.js';
import { INTERVIEW_TYPES, label, toLocalInput, fromLocalInput, emptyToNull } from '../format.js';
import { validate, rules } from '../validate.js';
import { field, input, textarea, select, openDialog, showFieldErrors, formBanner, setBanner, withBusy, toast, applicationPicker } from '../ui.js';

/** Schedule (interview === null; `application` fixed or chosen via the picker) or edit an interview. */
export function openInterviewForm({ interview = null, application = null }, onSaved) {
  const v = interview || {};
  const f = {
    interview_type: field('Type', select(INTERVIEW_TYPES.map((t) => [t, label(t)]), v.interview_type ?? 'video')),
    scheduled_at: field('Date & time *', input({ type: 'datetime-local', value: v.scheduled_at ? toLocalInput(v.scheduled_at) : '', required: true }),
      { hint: 'Shown and entered in your local time zone' }),
    duration_minutes: field('Duration (minutes) *', input({ type: 'number', min: 5, max: 1440, step: 5, value: v.duration_minutes ?? 60 })),
    location: field('Location', input({ value: v.location ?? '' })),
    meeting_link: field('Meeting link', input({ type: 'url', value: v.meeting_link ?? '', placeholder: 'https://…' })),
    interviewer_name: field('Interviewer', input({ value: v.interviewer_name ?? '' })),
    notes: field('Notes', textarea({ value: v.notes ?? '' })),
  };
  if (interview) f.feedback = field('Feedback', textarea({ value: v.feedback ?? '' }));

  let chosen = application;
  const picker = !interview && !application
    ? field('Application *', applicationPicker(api, { onChange: (a) => { chosen = a; } })) : null;
  const banner = formBanner();
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, interview ? 'Save changes' : 'Schedule interview');
  let dialog;
  const RULES = {
    scheduled_at: [rules.dateTime('Date & time')],
    duration_minutes: [rules.intBetween('Duration', 1, 1440)],
    meeting_link: [rules.httpUrl, rules.maxLen('Meeting link', 1000)],
    location: [rules.maxLen('Location', 255)],
    interviewer_name: [rules.maxLen('Interviewer', 255)],
  };
  const form = h('form', { novalidate: true, class: 'form-grid',
    onsubmit: async (e) => {
      e.preventDefault();
      setBanner(banner, '');
      picker?.setError('');
      const values = Object.fromEntries(Object.entries(f).map(([k, w]) => [k, w.control.value]));
      const errors = validate(values, RULES);
      if (!interview && !chosen) { picker?.setError('Choose an application'); return; }
      if (showFieldErrors(f, errors)) return;
      const body = emptyToNull(values);
      body.scheduled_at = fromLocalInput(values.scheduled_at);
      body.duration_minutes = Number(values.duration_minutes);
      try {
        const saved = await withBusy(submit, () => (interview
          ? api.patch(`/interviews/${interview.id}`, body)
          : api.post(`/applications/${chosen.id}/interviews`, body)));
        toast(interview ? 'Interview updated' : 'Interview scheduled');
        dialog.close();
        onSaved?.(saved);
      } catch (err) {
        if (!(err instanceof ApiError)) throw err;
        showFieldErrors(f, err.fieldErrors || {});
        // 409 = overlaps another interview: shown prominently so the user can pick another slot
        setBanner(banner, err.status === 409 ? `Scheduling conflict: ${err.message}` : err.message);
        if (err.status === 409) f.scheduled_at.control.focus();
      }
    } },
    banner,
    application && !interview ? h('p', { class: 'span-all' }, `Application: ${application.company_name} – ${application.job_title}`) : null,
    picker ? h('div', { class: 'span-all' }, picker) : null,
    ...Object.values(f),
    h('div', { class: 'actions span-all' }, h('button', { class: 'btn', type: 'button', onclick: () => dialog.close() }, 'Cancel'), submit));
  dialog = openDialog(interview ? 'Edit interview' : 'Schedule interview', form, { wide: true });
}
