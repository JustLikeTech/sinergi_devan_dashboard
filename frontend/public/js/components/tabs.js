// ARIA tabs over a `.tabs` root: [role=tablist] buttons with aria-controls and [role=tabpanel] panels. The URL hash holds the tab.
export function tabFromHash(hash, ids) {
  const id = String(hash).replace(/^#/, '');
  return ids.includes(id) ? id : ids[0];
}

export function initTabs(root) {
  const tabs = [...root.querySelectorAll('[role=tab]')];
  const ids = tabs.map((t) => t.getAttribute('aria-controls'));
  const select = (id, { focus = false, push = false } = {}) => {
    tabs.forEach((t, i) => {
      const on = ids[i] === id;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(ids[i]).hidden = !on;
      if (on && focus) t.focus();
    });
    if (push && location.hash !== `#${id}`) history.replaceState(null, '', `#${id}`);
  };
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => select(ids[i], { push: true }));
    t.addEventListener('keydown', (e) => {
      const to = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      select(ids[to], { focus: true, push: true });
    });
  });
  window.addEventListener('hashchange', () => select(tabFromHash(location.hash, ids)));
  select(tabFromHash(location.hash, ids));
}
