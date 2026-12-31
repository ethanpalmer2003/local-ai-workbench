import { api } from '../api.js';
import { card, el, failure, pageQuery, registerPageFilter } from '../components.js';

function targetTitle(id) {
  return id.charAt(0).toUpperCase() + id.slice(1);
}

function stateChip(text, state, title = state) {
  return el('span', { class: 'state-chip', 'data-state': state, title, text });
}

function stateLabel(state) {
  return el('span', { class: 'state-label', 'data-state': state, text: state });
}

function targetState(target, state, reason = '') {
  const title = reason ? `${targetTitle(target)}: ${state} (${reason})` : `${targetTitle(target)}: ${state}`;
  return el('span', {
    class: 'state-label',
    'data-state': state,
    title,
    text: `${targetTitle(target)} ${state}`,
  });
}

function allSame(values) {
  return values.every((value) => value === values[0]);
}

function stateForStates(targets, states) {
  const values = targets.map((target) => states[target]);
  if (allSame(values)) return [stateLabel(values[0])];
  return targets.map((target, index) => targetState(target, values[index]));
}

function stateForFlags(targets, flags, reasons = {}) {
  const states = Object.fromEntries(targets.map((target) => [target, flags[target] ? 'active' : 'inactive']));
  const values = targets.map((target) => states[target]);
  const targetReasons = targets.map((target) => reasons[target] || '');
  if (allSame(values) && allSame(targetReasons)) return [stateLabel(values[0])];
  return targets.map((target, index) => targetState(target, values[index], targetReasons[index]));
}

function reasonText(targets, reasons) {
  const values = targets.map((target) => reasons[target] || '');
  if (allSame(values)) return values[0] || '';
  return targets
    .filter((target) => reasons[target])
    .map((target) => `${targetTitle(target)}: ${reasons[target]}`)
    .join('; ');
}

function defaultChips(child, targets) {
  const values = targets.map((target) => child.defaults[target] || '');
  if (values.every((value) => value === values[0])) {
    const value = values[0];
    if (value) return [stateChip(value, 'default', `default on ${targets.map(targetTitle).join(' and ')}`)];
    return [
      el('span', {
        class: 'muted',
        text: 'none',
        title: `no default on ${targets.map(targetTitle).join(' or ')}`,
      }),
    ];
  }
  return targets.map((target, index) =>
    values[index]
      ? stateChip(`${targetTitle(target)}: ${values[index]}`, 'default')
      : el('span', { class: 'muted', text: `${targetTitle(target)}: none` }),
  );
}

function frameworkStates(row, targets) {
  return el(
    'span',
    { class: 'taxonomy-framework' },
    el('span', { text: row.id }),
    ...stateForStates(targets, row.states),
  );
}

function purposeDetails(parent, targets) {
  const details = el('details', { class: 'taxonomy-parent' });
  details.append(el('summary', { text: parent.title }));
  for (const child of parent.children) {
    const alternatives = child.frameworks.filter((row) =>
      targets.some((target) => row.states[target] !== 'default'),
    );
    const searchable = [
      parent.title,
      child.title,
      ...targets.map((target) => `${target} ${child.defaults[target] || 'none'}`),
      ...child.frameworks.flatMap((row) =>
        targets.map((target) => `${row.id} ${target} ${row.states[target]}`),
      ),
    ]
      .join(' ')
      .toLowerCase();
    const head = [el('span', { text: child.title }), ...defaultChips(child, targets)];
    const leaf = el(alternatives.length ? 'details' : 'div', {
      class: alternatives.length ? 'taxonomy-leaf' : 'taxonomy-leaf taxonomy-leaf-static',
    });
    leaf.dataset.search = searchable;
    if (alternatives.length) {
      leaf.append(el('summary', {}, ...head));
      leaf.append(
        el(
          'div',
          { class: 'taxonomy-alternatives' },
          ...alternatives.map((row) => frameworkStates(row, targets)),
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

function setAllOpen(root, open) {
  root.querySelectorAll('details').forEach((node) => {
    if (!node.hidden) node.open = open;
  });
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
      const targets = payload.targets;
      const tree = el('div');
      payload.tree.forEach((parent) => tree.append(purposeDetails(parent, targets)));
      const frameworks = el(
        'div',
        {},
        ...payload.frameworks.map((row) =>
          itemRow(
            row.id,
            [
              row.id,
              ...row.purposes,
              ...row.tools,
              ...targets.map((target) => `${target} ${row.active[target] ? 'active' : 'inactive'}`),
            ].join(' '),
            ...stateForFlags(targets, row.active),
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
            `${row.id} ${row.tool} ${targets.map((target) => `${target} ${row.active[target]}`).join(' ')}`,
            ...stateForFlags(targets, row.active),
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
          const reasons = reasonText(targets, tool.reason);
          groupDetails.append(
            itemRow(
              tool.name,
              [
                group.title,
                tool.name,
                ...targets.map((target) => `${target} ${tool.in_use[target]} ${tool.reason[target]}`),
              ].join(' '),
              ...stateForFlags(targets, tool.in_use, tool.reason),
              el('span', { class: 'muted', text: reasons }),
            ),
          );
        });
        groups.append(groupDetails);
      });
      const skipped = el(
        'div',
        {},
        ...payload.skipped.map((row) => {
          const flags = Object.fromEntries(targets.map((target) => [target, row.targets[target].in_use]));
          const reasons = Object.fromEntries(targets.map((target) => [target, row.targets[target].reason]));
          return itemRow(
            row.name,
            [
              row.name,
              ...targets.map((target) => `${target} ${row.targets[target].in_use} ${row.targets[target].reason}`),
            ].join(' '),
            ...stateForFlags(targets, flags, reasons),
            el('span', { class: 'muted', text: reasonText(targets, reasons) }),
          );
        }),
      );
      const controls = el(
        'div',
        { class: 'taxonomy-controls' },
        el('button', { type: 'button', text: 'Open all', onclick: () => setAllOpen(holder, true) }),
        el('button', { type: 'button', text: 'Close all', onclick: () => setAllOpen(holder, false) }),
      );
      holder.replaceChildren(
        el('p', { class: 'muted', text: `Targets: ${targets.map(targetTitle).join(', ')}` }),
        controls,
        section('Purpose tree', tree),
        section('Frameworks', frameworks),
        section('Harnesses', harnesses),
        section('Tool groups', groups),
        section('Skipped tools', skipped),
      );
      applyFilter(holder, pageQuery());
      registerPageFilter(holder, () => applyFilter(holder, pageQuery()));
      holder.querySelector('details.taxonomy-section')?.setAttribute('open', '');
      holder.querySelectorAll('details.taxonomy-parent').forEach((node) => {
        node.open = true;
      });
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Taxonomy', holder, message));
  await load();
}
