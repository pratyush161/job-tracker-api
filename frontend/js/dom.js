// Tiny, XSS-safe DOM helpers. Text is ALWAYS inserted as text nodes (never innerHTML), and event
// handlers must be functions, so server-provided data can never become markup or script.

const BOOLEAN_PROPS = new Set(['checked', 'disabled', 'selected', 'required', 'hidden', 'open', 'multiple', 'readOnly']);

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else if (key.startsWith('on')) {
      if (typeof value !== 'function') throw new TypeError(`Handler ${key} must be a function`);
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === 'style') applyStyle(el, value);
    else if (key === 'value') el.value = value;
    else if (BOOLEAN_PROPS.has(key)) el[key] = Boolean(value);
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  append(el, children);
  return el;
}

/** Apply "prop:value;prop:value" through the CSSOM. Unlike a style="" attribute this works under a strict CSP. */
function applyStyle(el, value) {
  const declarations = typeof value === 'string' ? value.split(';') : Object.entries(value).map(([k, v]) => `${k}:${v}`);
  for (const declaration of declarations) {
    const i = declaration.indexOf(':');
    if (i > 0) el.style.setProperty(declaration.slice(0, i).trim(), declaration.slice(i + 1).trim());
  }
}

export function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

export function replace(el, ...children) {
  el.replaceChildren();
  return append(el, children);
}

/** Return the URL only if it is an absolute http(s) URL; otherwise null (blocks javascript:, data:, ...). */
export function safeUrl(value) {
  if (!value || typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}

export function debounce(fn, ms) {
  let timer;
  const wrapped = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  wrapped.cancel = () => clearTimeout(timer);
  return wrapped;
}
