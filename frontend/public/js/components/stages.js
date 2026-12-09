import { h } from '../lib/ui.js';
import { STAGES } from '../lib/labels.js';

const HINT = { done: ' (selesai)', current: ' (sedang berjalan)', todo: '' };

// index is stageIndex()/stageFor(): steps before it are done, the one at it is current, 5 means all done.
// announce: false leaves out the role=status (the page has its own live region).
export function renderStages(el, index, { announce = true, currentHint = HINT.current } = {}) {
  el.replaceChildren(...STAGES.map((name, i) => {
    const state = i < index ? 'done' : i === index ? 'current' : 'todo';
    const text = [name, h('span', { class: 'visually-hidden' }, state === 'current' ? currentHint : HINT[state])];
    return h('li', { 'data-state': state }, announce && state === 'current' ? h('span', { role: 'status' }, text) : text);
  }));
}
