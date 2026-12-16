/** Small DOM helpers shared by the workbench views. */

export function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === null || value === undefined) continue;
    if (name === 'class') node.className = value;
    else if (name === 'text') node.textContent = value;
    else if (name.startsWith('on') && typeof value === 'function') node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function card(title, ...children) {
  return el('section', { class: 'card' }, title ? el('h2', { text: title }) : null, ...children);
}

export function stat(label, value, note = '') {
  return el(
    'div',
    { class: 'card stat' },
    el('span', { class: 'muted', text: label }),
    el('strong', { text: value }),
    note ? el('span', { class: 'muted', text: note }) : null,
  );
}

export function badge(text, tone = 'neutral') {
  return el('span', { class: 'badge', 'data-tone': tone, text });
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

/** @typedef {{ column: number | null, direction: 'asc' | 'desc' }} SortState */
/** @typedef {{ content: unknown, value: unknown }} SortCell */

export function sortCell(content, value) {
  return { content, value };
}

function sortCellContent(cell) {
  if (cell !== null && typeof cell === 'object' && !(cell instanceof Node) && 'content' in cell && 'value' in cell) {
    return cell.content;
  }
  return cell;
}

function cellSortValue(cell) {
  if (cell !== null && typeof cell === 'object' && !(cell instanceof Node) && 'content' in cell && 'value' in cell) {
    return cell.value;
  }
  if (cell === null || cell === undefined) return null;
  if (typeof cell === 'number' || typeof cell === 'boolean') return cell;
  const text = cell instanceof Node ? (cell.textContent ?? '') : String(cell);
  return text.trim();
}

function isBlank(value) {
  return value === null || value === undefined || value === '' || value === '-';
}

function compareSortValues(left, right) {
  const leftBlank = isBlank(left);
  const rightBlank = isBlank(right);
  if (leftBlank || rightBlank) return leftBlank === rightBlank ? 0 : leftBlank ? 1 : -1;
  if (typeof left === 'number' && typeof right === 'number') return left - right;
  if (typeof left === 'boolean' && typeof right === 'boolean') return Number(left) - Number(right);
  return collator.compare(String(left), String(right));
}

/**
 * @param {string[]} columns
 * @param {unknown[][]} rows
 * @param {{ sort?: SortState }} [options]
 */
export function table(columns, rows, options = {}) {
  /** @type {SortState} */
  const sort = options.sort ?? { column: null, direction: 'asc' };
  const entries = rows.map((row) => ({
    row,
    tr: el('tr', {}, ...row.map((cell) => el('td', {}, sortCellContent(cell)))),
  }));
  const buttons = columns.map((column, index) => {
    const indicator = el('span', { class: 'sort-indicator', 'aria-hidden': 'true' });
    return el(
      'button',
      {
        type: 'button',
        class: 'sort-button',
        title: `Sort by ${column || 'column'}`,
        onclick: () => {
          if (sort.column === index) sort.direction = sort.direction === 'asc' ? 'desc' : 'asc';
          else {
            sort.column = index;
            sort.direction = 'asc';
          }
          draw();
        },
      },
      column || '',
      indicator,
    );
  });
  const headers = columns.map((_, index) => el('th', { scope: 'col', 'aria-sort': 'none' }, buttons[index]));
  const body = el('tbody');
  const status = el('span', { class: 'muted table-sort-status', text: 'Default order' });
  const reset = el('button', {
    type: 'button',
    class: 'table-reset',
    text: 'Reset sorting',
    disabled: '',
    onclick: () => {
      sort.column = null;
      sort.direction = 'asc';
      draw();
    },
  });

  function draw() {
    const ordered = [...entries];
    if (sort.column !== null) {
      const column = sort.column;
      const descending = sort.direction === 'desc';
      ordered.sort((left, right) => {
        const a = cellSortValue(left.row[column]);
        const b = cellSortValue(right.row[column]);
        const result = compareSortValues(a, b);
        if (result === 0 || isBlank(a) || isBlank(b)) return result;
        return descending ? -result : result;
      });
    }
    body.replaceChildren(...ordered.map((entry) => entry.tr));
    headers.forEach((header, index) => {
      const active = sort.column === index;
      header.setAttribute('aria-sort', active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none');
      const button = buttons[index];
      button.dataset.direction = active ? sort.direction : '';
      const name = columns[index] || 'column';
      button.setAttribute(
        'aria-label',
        active ? `Sort by ${name}, ${sort.direction === 'asc' ? 'ascending' : 'descending'}` : `Sort by ${name}`,
      );
    });
    reset.disabled = sort.column === null;
    status.textContent =
      sort.column === null
        ? 'Default order'
        : `Sorted by ${columns[sort.column] || 'column'} (${sort.direction === 'asc' ? 'ascending' : 'descending'})`;
  }

  const wrap = el(
    'div',
    { class: 'table-box' },
    el('div', { class: 'table-toolbar' }, status, reset),
    el(
      'div',
      { class: 'table-wrap' },
      el('table', {}, el('thead', {}, el('tr', {}, ...headers)), body),
    ),
  );
  draw();
  return wrap;
}

export function flag(value) {
  return badge(value ? 'true' : 'false', value ? 'success' : 'neutral');
}

export const SERVICE_COLUMNS = ['id', 'label', 'role', 'port', 'internal_port', 'ready', 'listening', 'pid', 'launch'];

export function serviceCells(service) {
  return [
    service.id,
    service.label,
    service.role,
    sortCell(String(service.port), service.port),
    sortCell(service.internal_port === null ? '-' : String(service.internal_port), service.internal_port),
    sortCell(flag(service.ready), service.ready),
    sortCell(flag(service.listening), service.listening),
    sortCell(service.pid ? String(service.pid) : '-', service.pid ?? null),
    service.launch || '-',
  ];
}

export function serviceTable(services) {
  return table(SERVICE_COLUMNS, services.map(serviceCells));
}

export function commandServiceTable(commands, services) {
  const rows = commands.map((command) => {
    const service = services.find((item) => item.launch === command);
    if (service) return serviceCells(service);
    return SERVICE_COLUMNS.map((column) => (column === 'launch' ? command : '-'));
  });
  return table(SERVICE_COLUMNS, rows);
}

export const RUN_COLUMNS = ['area', 'case', 'run_id', 'name', 'status', 'outcome', 'modified', 'report', 'views'];

export function runCells(run) {
  return [
    run.area,
    run.case,
    sortCell(el('span', { class: 'mono', text: run.run_id }), run.run_id),
    sortCell(el('span', { class: 'mono', text: run.name }), run.name),
    badge(run.status, run.status === 'completed' ? 'success' : 'neutral'),
    run.outcome,
    sortCell(timeAgo(run.modified), run.modified),
    run.report ? el('span', { class: 'mono', text: run.report }) : '-',
    run.views?.length ? run.views.join(', ') : '-',
  ];
}

export function runTable(runs) {
  return table(RUN_COLUMNS, runs.map(runCells));
}

export function empty(text) {
  return el('div', { class: 'empty', text });
}

export function failure(error) {
  return el('div', { class: 'error', text: error instanceof Error ? error.message : String(error) });
}

export function bytes(value) {
  if (value === null || value === undefined) return '-';
  const gib = value / 1024 ** 3;
  return `${gib >= 1 ? gib.toFixed(2) : (value / 1024 ** 2).toFixed(0)} ${gib >= 1 ? 'GiB' : 'MiB'}`;
}

export function timeAgo(seconds) {
  const elapsed = Math.max(0, Date.now() / 1000 - seconds);
  if (elapsed < 60) return `${Math.round(elapsed)}s ago`;
  if (elapsed < 3600) return `${Math.round(elapsed / 60)}m ago`;
  if (elapsed < 86400) return `${Math.round(elapsed / 3600)}h ago`;
  return `${Math.round(elapsed / 86400)}d ago`;
}

export function serviceTone(service) {
  if (service.ready) return 'success';
  if (service.listening) return 'warning';
  return 'neutral';
}

export function modelText(name, framework) {
  return name ? `${name} (${framework})` : framework;
}

export function commandList(commands) {
  return el(
    'div',
    { class: 'grid' },
    ...commands.map((command) => el('code', { class: 'command', text: command })),
  );
}
