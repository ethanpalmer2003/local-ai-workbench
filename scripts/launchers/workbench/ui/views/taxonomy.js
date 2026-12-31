import { api } from '../api.js';
import { card, el, failure, resourceTable } from '../components.js';

const TREE_COLUMNS = ['Purpose', 'Default', 'Frameworks'];
const FRAMEWORK_COLUMNS = ['Framework', 'Active', 'Purposes', 'Tools'];
const TOOL_COLUMNS = ['Tool', 'Install', 'Reason'];

function textCell(value) {
  return el('span', { text: value === null || value === undefined || value === '' ? '-' : String(value) });
}

function frameworkSummary(child) {
  return child.frameworks.map((row) => `${row.id} (${row.state})`).join(', ');
}

function section(title, child) {
  const holder = el('div');
  holder.append(el('h3', { text: title }), child);
  return holder;
}

export async function render(container) {
  const holder = el('div');
  const message = el('p', { class: 'muted', text: '' });

  const load = async () => {
    try {
      const payload = await api.taxonomy();
      const tree = el('div');
      payload.tree.forEach((parent) => {
        const rows = parent.children.map((child) => [
          textCell(child.title),
          textCell(child.default || 'none'),
          textCell(frameworkSummary(child)),
        ]);
        tree.append(section(parent.title, resourceTable(rows, { columns: TREE_COLUMNS })));
      });
      const frameworks = payload.frameworks.map((row) => [
        textCell(row.id),
        textCell(row.active ? 'yes' : 'no'),
        textCell(row.purposes.join(', ')),
        textCell(row.tools.join(', ')),
      ]);
      const harnesses = payload.harnesses.map((row) => [textCell(row.id), textCell(row.tool), textCell(row.active ? 'yes' : 'no')]);
      const groups = el('div');
      payload.groups.forEach((group) => {
        const label = group.parent ? `${group.parent} / ${group.title}` : group.title;
        const rows = group.tools.map((tool) => [
          textCell(tool.name),
          textCell(tool.in_use ? 'yes' : 'no'),
          textCell(tool.reason),
        ]);
        groups.append(section(label, resourceTable(rows, { columns: TOOL_COLUMNS })));
      });
      const skipped = payload.skipped.map((row) => [textCell(row.name), textCell(row.reason)]);
      holder.replaceChildren(
        el('p', { class: 'muted', text: `Platform: ${payload.target}` }),
        section('Purpose tree', tree),
        section('Frameworks', resourceTable(frameworks, { columns: FRAMEWORK_COLUMNS })),
        section('Harnesses', resourceTable(harnesses, { columns: ['Harness', 'Tool', 'Active'] })),
        section('Tool groups', groups),
        section('Skipped tools', resourceTable(skipped, { columns: ['Tool', 'Reason'] })),
      );
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Taxonomy', holder, message));
  await load();
}
