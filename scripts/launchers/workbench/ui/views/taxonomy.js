import { api } from '../api.js';
import { card, el, failure, pageQuery, registerPageFilter } from '../components.js';

function badgeNode(badge) {
  if (badge.state === 'muted') return el('span', { class: 'muted', title: badge.title, text: badge.text });
  if (badge.state === 'default') {
    return el('span', { class: 'state-chip', 'data-state': 'default', title: badge.title, text: badge.text });
  }
  return el('span', { class: 'state-label', 'data-state': badge.state, title: badge.title, text: badge.text });
}

function nodeHead(node) {
  return [
    el('span', { text: node.title }),
    ...node.badges.map(badgeNode),
    ...node.meta.map((text) => el('span', { class: 'muted', text })),
  ];
}

function renderNode(node) {
  if (Array.isArray(node.children) && node.children.length) {
    const details = el('details', { class: `taxonomy-node taxonomy-${node.kind}` });
    details.dataset.search = node.search || '';
    details.dataset.defaultOpen = node.open ? '1' : '0';
    details.open = Boolean(node.open);
    details.append(el('summary', {}, ...nodeHead(node)));
    const children = el('div', { class: 'taxonomy-children' });
    node.children.forEach((child) => children.append(renderNode(child)));
    details.append(children);
    return details;
  }
  const row = el('div', { class: `taxonomy-node taxonomy-node-static taxonomy-${node.kind}` });
  row.dataset.search = node.search || '';
  row.append(...nodeHead(node));
  return row;
}

function setAllOpen(root, open) {
  root.querySelectorAll('details.taxonomy-node').forEach((node) => {
    if (!node.hidden) node.open = open;
  });
}

function applyFilter(root, query) {
  for (const node of root.querySelectorAll('.taxonomy-node')) {
    node.hidden = Boolean(query) && !(node.dataset.search || '').includes(query);
    if (node.tagName !== 'DETAILS') continue;
    if (!query) node.open = node.dataset.defaultOpen === '1';
    else if (!node.hidden) node.open = true;
  }
}

export async function render(container) {
  const holder = el('div', { class: 'taxonomy-tree' });
  const message = el('p', { class: 'muted', text: '' });

  const load = async () => {
    try {
      const payload = await api.taxonomy();
      const tree = el('div', { class: 'taxonomy-root' });
      payload.sections.forEach((entry) => tree.append(renderNode(entry)));
      const controls = el(
        'div',
        { class: 'taxonomy-controls' },
        el('button', { type: 'button', text: 'Open all', onclick: () => setAllOpen(holder, true) }),
        el('button', { type: 'button', text: 'Close all', onclick: () => setAllOpen(holder, false) }),
      );
      holder.replaceChildren(el('p', { class: 'muted', text: payload.header }), controls, tree);
      applyFilter(holder, pageQuery());
      registerPageFilter(holder, () => applyFilter(holder, pageQuery()));
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Taxonomy', holder, message));
  await load();
}
