// Client-side validation. It mirrors the server rules for fast feedback; the server stays authoritative.

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export const rules = {
  required: (label) => (v) => (String(v ?? '').trim() ? null : `${label} is required`),
  maxLen: (label, n) => (v) => (String(v ?? '').length > n ? `${label} must be at most ${n} characters` : null),
  email: (v) => (!v ? null : v.length > 254 || !EMAIL_RE.test(v) ? 'Enter a valid email address' : null),
  password: (v) => {
    if (!v || v.length < 8) return 'Password must be at least 8 characters';
    if (new TextEncoder().encode(v).length > 72) return 'Password must be at most 72 bytes';
    if (!/[A-Za-z]/.test(v) || !/\d/.test(v)) return 'Password must contain at least one letter and one digit';
    return null;
  },
  httpUrl: (v) => {
    if (!v) return null;
    try {
      const u = new URL(v);
      return u.protocol === 'http:' || u.protocol === 'https:' ? null : 'URL must start with http:// or https://';
    } catch {
      return 'Enter a valid URL starting with http:// or https://';
    }
  },
  nonNegativeInt: (label) => (v) => {
    if (v === '' || v === null || v === undefined) return null;
    return /^\d+$/.test(String(v)) && Number(v) <= 2147483647 ? null : `${label} must be a whole number of 0 or more`;
  },
  intBetween: (label, min, max) => (v) => {
    if (v === '' || v === null || v === undefined) return `${label} is required`;
    const n = Number(v);
    return Number.isInteger(n) && n >= min && n <= max ? null : `${label} must be between ${min} and ${max}`;
  },
  dateTime: (label) => (v) => (!v ? `${label} is required` : Number.isNaN(new Date(v).getTime()) ? `Enter a valid ${label.toLowerCase()}` : null),
  notFuture: (label) => (v) => (!v ? null : new Date(`${v}T00:00:00`).getTime() > Date.now() + 86400000 ? `${label} cannot be in the future` : null),
};

/** Run a rules map { field: [rule, ...] } over values; returns { field: message } for failures only. */
export function validate(values, ruleMap) {
  const errors = {};
  for (const [field, list] of Object.entries(ruleMap)) {
    for (const rule of list) {
      const message = rule(values[field], values);
      if (message) {
        errors[field] = message;
        break;
      }
    }
  }
  return errors;
}

export function salaryRangeRule(values) {
  const { salary_min: min, salary_max: max } = values;
  if (min !== '' && max !== '' && min != null && max != null && Number(min) > Number(max)) {
    return { salary_max: 'Maximum salary must be at least the minimum' };
  }
  return {};
}
