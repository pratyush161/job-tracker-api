// Dependency-free SVG charts (accessible: each chart has a role, a title and a readable legend/table).
const NS = 'http://www.w3.org/2000/svg';
const COLORS = ['#2563eb', '#0891b2', '#7c3aed', '#d97706', '#16a34a', '#059669', '#dc2626', '#64748b'];

/** Pure helper (unit-tested): bar heights scaled to `max`, never negative, empty-safe. */
export function scaleBars(values, height) {
  const max = Math.max(0, ...values);
  return values.map((v) => (max === 0 ? 0 : Math.round((Math.max(v, 0) / max) * height)));
}

/** Pure helper (unit-tested): donut slices as { start, end } angles in radians. */
export function donutSlices(values) {
  const total = values.reduce((a, b) => a + Math.max(b, 0), 0);
  let angle = -Math.PI / 2;
  return values.map((v) => {
    const sweep = total === 0 ? 0 : (Math.max(v, 0) / total) * Math.PI * 2;
    const slice = { start: angle, end: angle + sweep };
    angle += sweep;
    return slice;
  });
}

const svgEl = (name, attrs = {}) => {
  const el = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
};

export function barChart(items, { title, height = 160 } = {}) {
  const width = Math.max(items.length * 48, 240);
  const svg = svgEl('svg', { viewBox: `0 0 ${width} ${height + 40}`, role: 'img', class: 'chart', 'aria-label': title || 'Bar chart' });
  const heights = scaleBars(items.map((i) => i.value), height);
  items.forEach((item, i) => {
    const x = i * 48 + 8;
    const bar = svgEl('rect', { x, y: height - heights[i] + 4, width: 32, height: heights[i], rx: 4, fill: COLORS[0] });
    const t = svgEl('title'); t.textContent = `${item.label}: ${item.value}`; bar.append(t);
    const value = svgEl('text', { x: x + 16, y: height - heights[i], 'text-anchor': 'middle', class: 'chart-value' });
    value.textContent = item.value;
    const lab = svgEl('text', { x: x + 16, y: height + 20, 'text-anchor': 'middle', class: 'chart-label' });
    lab.textContent = item.label;
    svg.append(bar, value, lab);
  });
  return svg;
}

export function donutChart(items, { title, size = 160 } = {}) {
  const r = size / 2 - 14; const c = size / 2; // stroke is 22 wide: keep it inside the viewBox
  const svg = svgEl('svg', { viewBox: `0 0 ${size} ${size}`, role: 'img', class: 'chart donut', 'aria-label': title || 'Donut chart' });
  const slices = donutSlices(items.map((i) => i.value));
  const total = items.reduce((a, b) => a + b.value, 0);
  if (total === 0) {
    svg.append(svgEl('circle', { cx: c, cy: c, r, fill: 'none', stroke: '#cbd5e1', 'stroke-width': 22 }));
  }
  slices.forEach((s, i) => {
    if (s.end - s.start < 0.0001) return;
    const full = s.end - s.start > Math.PI * 2 - 0.001;
    const p = (a) => `${c + r * Math.cos(a)} ${c + r * Math.sin(a)}`;
    const d = full ? `M ${c - r} ${c} A ${r} ${r} 0 1 1 ${c + r} ${c} A ${r} ${r} 0 1 1 ${c - r} ${c}`
      : `M ${p(s.start)} A ${r} ${r} 0 ${s.end - s.start > Math.PI ? 1 : 0} 1 ${p(s.end)}`;
    const path = svgEl('path', { d, fill: 'none', stroke: COLORS[i % COLORS.length], 'stroke-width': 22 });
    const t = svgEl('title'); t.textContent = `${items[i].label}: ${items[i].value}`; path.append(t);
    svg.append(path);
  });
  const text = svgEl('text', { x: c, y: c + 6, 'text-anchor': 'middle', class: 'chart-total' });
  text.textContent = total;
  svg.append(text);
  return svg;
}

export const colorFor = (i) => COLORS[i % COLORS.length];
