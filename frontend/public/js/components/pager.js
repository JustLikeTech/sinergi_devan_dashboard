import { h } from '../lib/ui.js';

export const pageCount = (total, limit) => Math.max(1, Math.ceil(total / limit));

export function pagerState(page, total, limit) {
  const last = pageCount(total, limit);
  return { prevDisabled: page <= 1, nextDisabled: page >= last, label: `Halaman ${page} dari ${last}` };
}

// aria-disabled keeps the buttons focusable; the re-render restores focus to the button that had it.
export function renderPager(container, { page, total, limit, onPage }) {
  const st = pagerState(page, total, limit);
  const had = container.contains(document.activeElement) ? document.activeElement.dataset.dir : null;
  const btn = (dir, off, to, label) => h('button', {
    type: 'button', class: 'btn sec', 'data-dir': dir, 'aria-disabled': String(off),
    onclick: () => { if (!off) onPage(to); },
  }, label);
  const nav = h('nav', { class: 'pager', 'aria-label': 'Halaman' },
    btn('prev', st.prevDisabled, page - 1, 'Sebelumnya'), h('span', { class: 'pager-now' }, st.label),
    btn('next', st.nextDisabled, page + 1, 'Berikutnya'));
  container.replaceChildren(nav);
  if (had) nav.querySelector(`[data-dir=${had}]`)?.focus();
}
