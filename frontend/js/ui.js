import { h, replace, debounce } from './dom.js';

// ---- toasts (aria-live region created once) -------------------------------------------------
let toastHost;
export function toast(message, type = 'success') {
  if (!toastHost) {
    toastHost = h('div', { class: 'toasts', role: 'status', 'aria-live': 'polite' });
    document.body.append(toastHost);
  }
  const el = h('div', { class: `toast toast-${type}` }, message);
  toastHost.append(el);
  setTimeout(() => el.remove(), type === 'error' ? 7000 : 3500);
}

// ---- states --------------------------------------------------------------------------------
export const spinner = (text = 'Loading…') =>
  h('div', { class: 'state', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), h('span', {}, text));

export const emptyState = (title, hint, action) =>
  h('div', { class: 'state empty' }, h('strong', {}, title), hint ? h('p', {}, hint) : null, action || null);

export const errorState = (message, onRetry) =>
  h('div', { class: 'state error', role: 'alert' }, h('strong', {}, 'Something went wrong'), h('p', {}, message),
    onRetry ? h('button', { class: 'btn', type: 'button', onclick: onRetry }, 'Try again') : null);

/** Replace `host` content with a spinner, run `loader`, then render or show an error with retry. */
export async function load(host, loader, render) {
  replace(host, spinner());
  try {
    const data = await loader();
    replace(host, render(data));
  } catch (err) {
    if (err?.status === 401) return; // session handling redirects to login
    replace(host, errorState(err?.message || 'Unexpected error', () => load(host, loader, render)));
  }
}

// ---- dialogs -------------------------------------------------------------------------------
export function openDialog(title, body, { onClose, wide = false } = {}) {
  const dialog = h('dialog', { class: `dialog${wide ? ' wide' : ''}`, 'aria-labelledby': 'dlg-title' });
  const close = () => {
    dialog.close();
  };
  dialog.append(
    h('div', { class: 'dialog-head' }, h('h2', { id: 'dlg-title' }, title),
      h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close dialog', onclick: close }, '×')),
    h('div', { class: 'dialog-body' }, body),
  );
  dialog.addEventListener('close', () => {
    dialog.remove();
    onClose?.();
  });
  document.body.append(dialog);
  dialog.showModal();
  return { close, dialog };
}

export function confirmDialog(message, { confirmText = 'Confirm', danger = false, title = 'Please confirm' } = {}) {
  return new Promise((resolve) => {
    let answer = false;
    const { close } = openDialog(
      title,
      h('div', {},
        h('p', {}, message),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', type: 'button', onclick: () => close() }, 'Cancel'),
          h('button', { class: `btn ${danger ? 'btn-danger' : 'btn-primary'}`, type: 'button', 'data-testid': 'confirm-ok',
            onclick: () => { answer = true; close(); } }, confirmText))),
      { onClose: () => resolve(answer) },
    );
  });
}

// ---- forms ---------------------------------------------------------------------------------
let fieldSeq = 0;
/** Labelled control with an error slot linked through aria-describedby. */
export function field(labelText, control, { hint, name } = {}) {
  const id = control.id || `f${++fieldSeq}`;
  control.id = id;
  if (name) control.name = name;
  const error = h('div', { class: 'field-error', id: `${id}-err`, role: 'alert' });
  control.setAttribute('aria-describedby', `${id}-err`);
  const wrap = h('div', { class: 'field' }, h('label', { for: id }, labelText), control,
    hint ? h('small', { class: 'hint' }, hint) : null, error);
  wrap.setError = (msg) => {
    error.textContent = msg || '';
    control.toggleAttribute('aria-invalid', Boolean(msg));
    if (msg) control.setAttribute('aria-invalid', 'true');
  };
  wrap.control = control;
  return wrap;
}

export const input = (attrs = {}) => h('input', { type: 'text', ...attrs });
export const textarea = (attrs = {}) => h('textarea', { rows: 3, ...attrs });
export function select(options, value = '', attrs = {}) {
  const el = h('select', attrs, options.map(([v, text]) => h('option', { value: v, selected: v === value }, text)));
  el.value = value;
  return el;
}

/** Show server/client field errors on a { name: fieldWrap } map; returns true when something was shown. */
export function showFieldErrors(fields, errors) {
  let any = false;
  for (const [name, wrap] of Object.entries(fields)) {
    const msg = errors[name];
    wrap.setError(msg || '');
    if (msg) any = true;
  }
  const first = Object.entries(fields).find(([name]) => errors[name]);
  first?.[1].control.focus();
  return any;
}

export const formBanner = () => h('div', { class: 'form-banner', role: 'alert', hidden: true });
export function setBanner(el, message) {
  el.textContent = message || '';
  el.hidden = !message;
}

/** Disable a submit button while an async action runs. */
export async function withBusy(button, fn) {
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  try {
    return await fn();
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
  }
}

// ---- badges, pagination ----------------------------------------------------------------------
export const badge = (text, kind = 'neutral') => h('span', { class: `badge badge-${kind}` }, text);

export function pagination({ page, pages, total, onPage }) {
  if (!pages || pages <= 1) return h('div', { class: 'pager' }, total != null ? h('span', {}, `${total} result${total === 1 ? '' : 's'}`) : null);
  return h('nav', { class: 'pager', 'aria-label': 'Pagination' },
    h('button', { class: 'btn', type: 'button', disabled: page <= 1, onclick: () => onPage(page - 1) }, '‹ Previous'),
    h('span', { 'aria-live': 'polite' }, `Page ${page} of ${pages}${total != null ? ` · ${total} results` : ''}`),
    h('button', { class: 'btn', type: 'button', disabled: page >= pages, onclick: () => onPage(page + 1) }, 'Next ›'));
}

/** Searchable picker for an application (works with thousands of rows: server-side search, 8 results). */
export function applicationPicker(api, { initial = null, onChange }) {
  let selected = initial;
  const status = h('div', { class: 'picker-selected', 'aria-live': 'polite' });
  const results = h('ul', { class: 'picker-results', role: 'listbox' });
  const search = input({ type: 'search', placeholder: 'Search company or job title…', 'aria-label': 'Search applications' });
  const show = () => {
    replace(status, selected ? h('span', {}, `Selected: ${selected.company_name} – ${selected.job_title} `,
      h('button', { class: 'link', type: 'button', onclick: () => choose(null) }, 'clear')) : 'No application selected');
  };
  const choose = (app) => { selected = app; show(); replace(results); onChange?.(app); };
  const run = debounce(async () => {
    const q = search.value.trim();
    if (!q) return replace(results);
    try {
      const page = await api.get('/applications', { q, page_size: 8, sort_by: 'updated_at' });
      replace(results, page.items.length
        ? page.items.map((a) => h('li', { role: 'option' }, h('button', { class: 'link', type: 'button', onclick: () => choose(a) }, `${a.company_name} – ${a.job_title}`)))
        : h('li', { class: 'hint' }, 'No matches'));
    } catch { replace(results, h('li', { class: 'hint' }, 'Search failed')); }
  }, 250);
  search.addEventListener('input', run);
  show();
  const el = h('div', { class: 'picker' }, search, results, status);
  el.getValue = () => selected;
  return el;
}
