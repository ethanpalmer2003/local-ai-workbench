import { api } from '../api.js';
import { card, el, failure, pageQuery, registerPageFilter } from '../components.js';

function stateChip(text, state) {
  return el('span', { class: 'state-chip', 'data-state': state, title: state, text });
}

function stateLabel(state) {
  return el('span', { class: 'state-label', 'data-state': state, text: state });
}

function purposeDetails(parent) {
  const details = el('details', { class: 'taxonomy-parent' });
  details.append(el('summary', { text: parent.title }));
  for (const child of parent.children) {
    const others = child.frameworks.filter((row) => row.state !== 'default');
    const searchable = [
      parent.title,
      child.title,
      child.default || '',
      ...child.frameworks.map((row) => `${row.id} ${row.state}`),
    ]
      .join(' ')
      .toLowerCase();
    const head = [
      el('span', { text: child.title }),
      child.default ? stateChip(child.default, 'default') : el('span', { class: 'muted', text: 'none' }),
    ];
    const leaf = el(others.length ? 'details' : 'div', {
      class: others.length ? 'taxonomy-leaf' : 'taxonomy-leaf taxonomy-leaf-static',
    });
    leaf.dataset.search = searchable;
    if (others.length) {
      leaf.append(el('summary', {}, ...head));
      leaf.append(
        el(
          'div',
          { class: 'state-chips' },
          ...others.map((row) => stateChip(row.id, row.state)),
        ),
      );
    } else {
      leaf.append(...head);
    }
    details.append(leaf);
  }
  return details;
}

function itemRow(text, searchable, ...extra) {
  const row = el('div', { class: 'taxonomy-item' });
  row.dataset.search = searchable.toLowerCase();
  row.append(el('span', { text }), ...extra);
  return row;
}

function section(title, ...children) {
  const details = el('details', { class: 'taxonomy-section' });
  details.append(el('summary', { text: title }), ...children);
  return details;
}

function applyFilter(root, query) {
  const leaves = [...root.querySelectorAll('.taxonomy-leaf')];
  for (const leaf of leaves) {
    leaf.hidden = Boolean(query) && !(leaf.dataset.search || '').includes(query);
    if (query && leaf.tagName === 'DETAILS') leaf.open = !leaf.hidden;
  }
  for (const parent of root.querySelectorAll('details.taxonomy-parent')) {
    const parentLeaves = [...parent.querySelectorAll('.taxonomy-leaf')];
    const visible = parentLeaves.some((leaf) => !leaf.hidden);
    parent.hidden = Boolean(query) && !visible;
    if (query) parent.open = visible;
  }
  for (const item of root.querySelectorAll('.taxonomy-item')) {
    item.hidden = Boolean(query) && !(item.dataset.search || '').includes(query);
  }
  for (const group of root.querySelectorAll('details.taxonomy-group')) {
    const items = [...group.querySelectorAll('.taxonomy-item')];
    const visible = items.some((item) => !item.hidden);
    group.hidden = Boolean(query) && !visible;
    if (query) group.open = visible;
  }
}

export async function render(container) {
  const holder = el('div', { class: 'taxonomy-tree' });
  const message = el('p', { class: 'muted', text: '' });

  const load = async () => {
    try {
      const payload = await api.taxonomy();
      const tree = el('div');
      payload.tree.forEach((parent) => tree.append(purposeDetails(parent)));
      const frameworks = el(
        'div',
        {},
        ...payload.frameworks.map((row) =>
          itemRow(
            row.id,
            [row.id, ...row.purposes, ...row.tools, row.active ? 'active' : 'inactive'].join(' '),
            stateLabel(row.active ? 'active' : 'inactive'),
            el('span', { class: 'muted', text: row.purposes.join(', ') }),
            el('span', { class: 'muted', text: row.tools.join(', ') }),
          ),
        ),
      );
      const harnesses = el(
        'div',
        {},
        ...payload.harnesses.map((row) =>
          itemRow(
            row.id,
            `${row.id} ${row.tool} ${row.active ? 'active' : 'inactive'}`,
            stateLabel(row.active ? 'active' : 'inactive'),
            el('span', { class: 'muted', text: row.tool }),
          ),
        ),
      );
      const groups = el('div');
      payload.groups.forEach((group) => {
        const groupDetails = el('details', { class: 'taxonomy-group' });
        const label = group.parent ? `${group.parent} / ${group.title}` : group.title;
        groupDetails.append(el('summary', { text: label }));
        group.tools.forEach((tool) => {
          groupDetails.append(
            itemRow(
              tool.name,
              `${group.title} ${tool.name} ${tool.reason} ${tool.in_use ? 'yes' : 'no'}`,
              stateLabel(tool.in_use ? 'active' : 'inactive'),
              el('span', { class: 'muted', text: tool.reason }),
            ),
          );
        });
        groups.append(groupDetails);
      });
      const skipped = el(
        'div',
        {},
        ...payload.skipped.map((row) =>
          itemRow(row.name, `${row.name} ${row.reason}`, el('span', { class: 'muted', text: row.reason })),
        ),
      );
      holder.replaceChildren(
        el('p', { class: 'muted', text: `Platform: ${payload.target}` }),
        section('Purpose tree', tree),
        section('Frameworks', frameworks),
        section('Harnesses', harnesses),
        section('Tool groups', groups),
        section('Skipped tools', skipped),
      );
      applyFilter(holder, pageQuery());
      registerPageFilter(holder, () => applyFilter(holder, pageQuery()));
      holder.querySelector('details.taxonomy-section')?.setAttribute('open', '');
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Taxonomy', holder, message));
  await load();
}
