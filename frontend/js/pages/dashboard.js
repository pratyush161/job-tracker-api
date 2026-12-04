import { h } from '../dom.js';
import { api, refreshUnread } from '../store.js';
import { label, formatDateTime, formatDate, STATUSES, relativeTime } from '../format.js';
import { barChart, donutChart, colorFor } from '../charts.js';
import { load, badge } from '../ui.js';

const card = (title, value, hint) =>
  h('div', { class: 'stat' }, h('div', { class: 'stat-value', 'data-testid': `stat-${title.toLowerCase().replace(/\W+/g, '-')}` }, value),
    h('div', { class: 'stat-label' }, title), hint ? h('small', {}, hint) : null);

export default function dashboardPage() {
  const root = h('div', {});
  const content = h('div', {});
  root.append(h('h1', {}, 'Dashboard'), content);

  load(content, async () => {
    const [summary, stats, timeline, sources, upcoming, recent] = await Promise.all([
      api.get('/dashboard/summary'), api.get('/dashboard/statistics'), api.get('/dashboard/timeline', { months: 6 }),
      api.get('/dashboard/sources'), api.get('/dashboard/upcoming', { days: 14 }),
      api.get('/applications', { sort_by: 'updated_at', order: 'desc', page_size: 6 }),
    ]);
    refreshUnread();
    return { summary, stats, timeline, sources, upcoming, recent };
  }, ({ summary, stats, timeline, sources, upcoming, recent }) => {
    const statusItems = STATUSES.map((s) => ({ label: label(s), value: summary.by_status[s] || 0 }));
    return h('div', { class: 'dashboard' },
      h('section', { class: 'stats', 'aria-label': 'Summary' },
        card('Total applications', summary.total_applications), card('Active', summary.active_applications),
        card('Upcoming interviews', summary.upcoming_interviews), card('Pending reminders', summary.pending_reminders),
        card('Unread notifications', summary.unread_notifications),
        card('Response rate', `${summary.response_rate}%`, 'of submitted applications'),
        card('Interview rate', `${summary.interview_rate}%`), card('Offer rate', `${summary.offer_rate}%`)),
      h('div', { class: 'grid-2' },
        h('section', { class: 'panel' }, h('h2', {}, 'Applications by status'),
          summary.total_applications === 0 ? h('p', { class: 'hint' }, 'No applications yet.') : h('div', { class: 'donut-wrap' },
            donutChart(statusItems, { title: 'Applications by status' }),
            h('ul', { class: 'legend' }, statusItems.map((s, i) => h('li', {}, h('span', { class: 'dot', style: `background:${colorFor(i)}` }), `${s.label}: ${s.value}`))))),
        h('section', { class: 'panel' }, h('h2', {}, 'Applications per month'),
          h('div', { class: 'scroll-x' }, barChart(timeline.map((t) => ({ label: t.month.slice(2), value: t.applications })), { title: 'Applications per month' })))),
      h('div', { class: 'grid-2' },
        h('section', { class: 'panel' }, h('h2', {}, 'Funnel'),
          h('ul', { class: 'bars' }, stats.funnel.map((s) => h('li', {}, h('span', {}, label(s.stage)),
            h('span', { class: 'bar', style: `--w:${summary.total_applications ? Math.round((s.count / summary.total_applications) * 100) : 0}%` }), h('strong', {}, s.count)))),
          h('p', { class: 'hint' }, stats.average_days_to_first_response != null ? `Average time to first response: ${stats.average_days_to_first_response} days` : 'No responses yet'),
          h('p', { class: 'hint' }, `Interviews: ${stats.completed_interviews} completed of ${stats.total_interviews}`)),
        h('section', { class: 'panel' }, h('h2', {}, 'Top sources'),
          sources.length ? h('ul', { class: 'bars' }, sources.slice(0, 6).map((s) => h('li', {}, h('span', {}, s.source), h('span', { class: 'bar', style: `--w:${Math.round((s.count / sources[0].count) * 100)}%` }), h('strong', {}, s.count))))
            : h('p', { class: 'hint' }, 'No source data yet.'))),
      h('div', { class: 'grid-2' },
        h('section', { class: 'panel' }, h('h2', {}, 'Upcoming interviews (14 days)'),
          upcoming.interviews.length ? h('ul', { class: 'list' }, upcoming.interviews.map((i) => h('li', {},
            h('a', { href: `#/applications/${i.application_id}` }, `${label(i.interview_type)} interview`), h('span', {}, formatDateTime(i.scheduled_at)), badge(relativeTime(i.scheduled_at), 'info'))))
            : h('p', { class: 'hint' }, 'Nothing scheduled.')),
        h('section', { class: 'panel' }, h('h2', {}, 'Upcoming reminders (14 days)'),
          upcoming.reminders.length ? h('ul', { class: 'list' }, upcoming.reminders.map((r) => h('li', {}, h('span', {}, r.title), h('span', {}, formatDateTime(r.remind_at)))))
            : h('p', { class: 'hint' }, 'No reminders due.'))),
      h('section', { class: 'panel' }, h('h2', {}, 'Recent activity'),
        recent.items.length ? h('ul', { class: 'list' }, recent.items.map((a) => h('li', {},
          h('a', { href: `#/applications/${a.id}` }, `${a.company_name} – ${a.job_title}`), badge(label(a.status), a.status),
          h('span', {}, `updated ${formatDate(a.updated_at)}`)))) : h('p', { class: 'hint' }, 'Create your first application to get started.')));
  });
  return root;
}
