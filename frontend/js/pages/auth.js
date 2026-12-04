import { h } from '../dom.js';
import { ApiError } from '../api.js';
import { login, register } from '../store.js';
import { safeNext, buildHash } from '../router.js';
import { validate, rules } from '../validate.js';
import { field, input, showFieldErrors, formBanner, setBanner, withBusy } from '../ui.js';

function shell(title, ...children) {
  return h('main', { class: 'auth', id: 'main' },
    h('div', { class: 'auth-card' }, h('h1', {}, 'Job Tracker'), h('h2', {}, title), ...children));
}

export function loginPage({ query }) {
  const f = {
    email: field('Email', input({ type: 'email', autocomplete: 'username', required: true })),
    password: field('Password', input({ type: 'password', autocomplete: 'current-password', required: true })),
  };
  const banner = formBanner();
  const submit = h('button', { class: 'btn btn-primary block', type: 'submit' }, 'Sign in');
  const form = h('form', { novalidate: true, onsubmit: async (e) => {
    e.preventDefault();
    setBanner(banner, '');
    const values = { email: f.email.control.value.trim(), password: f.password.control.value };
    const errors = validate(values, { email: [rules.required('Email'), rules.email], password: [rules.required('Password')] });
    if (showFieldErrors(f, errors)) return;
    try {
      await withBusy(submit, () => login(values.email, values.password));
      location.hash = buildHash(safeNext(query.next));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setBanner(banner, err.status === 401 ? 'Incorrect email or password.' : err.message);
    }
  } }, banner, f.email, f.password, submit);
  return shell('Sign in',
    query.expired ? h('div', { class: 'notice', role: 'status' }, 'Your session has expired. Please sign in again.') : null,
    form, h('p', { class: 'center' }, 'No account? ', h('a', { href: '#/register' }, 'Create one')));
}

export function registerPage() {
  const f = {
    full_name: field('Full name', input({ autocomplete: 'name', required: true, maxlength: 255 })),
    email: field('Email', input({ type: 'email', autocomplete: 'username', required: true })),
    password: field('Password', input({ type: 'password', autocomplete: 'new-password', required: true }),
      { hint: 'At least 8 characters, with a letter and a digit' }),
    confirm: field('Confirm password', input({ type: 'password', autocomplete: 'new-password', required: true })),
  };
  const banner = formBanner();
  const submit = h('button', { class: 'btn btn-primary block', type: 'submit' }, 'Create account');
  const form = h('form', { novalidate: true, onsubmit: async (e) => {
    e.preventDefault();
    setBanner(banner, '');
    const values = Object.fromEntries(Object.entries(f).map(([k, w]) => [k, w.control.value]));
    values.email = values.email.trim();
    const errors = validate(values, {
      full_name: [rules.required('Name'), rules.maxLen('Name', 255)],
      email: [rules.required('Email'), rules.email],
      password: [rules.password],
      confirm: [(v, all) => (v === all.password ? null : 'Passwords do not match')],
    });
    if (showFieldErrors(f, errors)) return;
    try {
      await withBusy(submit, () => register({ full_name: values.full_name.trim(), email: values.email, password: values.password }));
      location.hash = buildHash('/');
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      showFieldErrors(f, err.fieldErrors || {});
      setBanner(banner, err.status === 409 ? 'An account with this email already exists.' : err.message);
    }
  } }, banner, ...Object.values(f), submit);
  return shell('Create your account', form, h('p', { class: 'center' }, 'Already registered? ', h('a', { href: '#/login' }, 'Sign in')));
}
