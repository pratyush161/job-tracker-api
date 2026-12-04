export const STATUSES = ['wishlist', 'applied', 'screening', 'interviewing', 'offer', 'accepted', 'rejected', 'withdrawn'];
export const JOB_TYPES = ['full_time', 'part_time', 'contract', 'internship', 'freelance'];
export const INTERVIEW_TYPES = ['phone', 'video', 'technical', 'hr', 'behavioral', 'onsite', 'other'];
export const INTERVIEW_STATUSES = ['scheduled', 'completed', 'cancelled'];

export const label = (value) => (value ? String(value).replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) : '');

export function formatDateTime(iso, locale) {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' });
}

export function formatDate(value, locale) {
  if (!value) return '';
  // plain dates (YYYY-MM-DD) must not shift with the timezone
  const d = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(locale, { dateStyle: 'medium' });
}

const pad = (n) => String(n).padStart(2, '0');

/** ISO instant -> value for <input type="datetime-local"> in the user's local time. */
export function toLocalInput(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Local datetime-local value -> ISO 8601 instant in UTC. */
export function fromLocalInput(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function formatSalary(min, max, currency) {
  if (min == null && max == null) return '';
  const fmt = (n) => Number(n).toLocaleString('en-US');
  const range = min != null && max != null ? `${fmt(min)} – ${fmt(max)}` : fmt(min ?? max);
  return `${range} ${currency || ''}`.trim();
}

export function relativeTime(iso, now = Date.now()) {
  const diff = new Date(iso).getTime() - now;
  if (Number.isNaN(diff)) return '';
  const abs = Math.abs(diff);
  const units = [['day', 86400000], ['hour', 3600000], ['minute', 60000]];
  for (const [name, ms] of units) {
    if (abs >= ms) {
      const n = Math.round(abs / ms);
      return diff > 0 ? `in ${n} ${name}${n === 1 ? '' : 's'}` : `${n} ${name}${n === 1 ? '' : 's'} ago`;
    }
  }
  return 'just now';
}

/** Blank strings -> null so the API clears optional fields; trims text. */
export function emptyToNull(obj) {
  const out = {};
  for (const [k, v] of Object.entries(obj)) out[k] = typeof v === 'string' ? v.trim() || null : v;
  return out;
}
