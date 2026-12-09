import { h } from '../lib/ui.js';

export const pageCount = (total, limit) => Math.max(1, Math.ceil(total / limit));

export function renderPager(container, { page, total, limit, onPage }) {
  const last = pageCount(total, limit);
  container.replaceChildren(h('nav', { class: 'pager', 'aria-label': 'Halaman' },
    h('button', { type: 'button', class: 'btn sec', disabled: page <= 1, onclick: () => onPage(page - 1) }, 'Sebelumnya'),
    h('span', { class: 'pager-now' }, `Halaman ${page} dari ${last}`),
    h('button', { type: 'button', class: 'btn sec', disabled: page >= last, onclick: () => onPage(page + 1) }, 'Berikutnya')));
}
