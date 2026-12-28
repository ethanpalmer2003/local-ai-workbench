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
 * @param {{ sort?: SortState, defaultSort?: SortState }} [options]
 */
export function table(columns, rows, options = {}) {
  /** @type {SortState} */
  const defaultSort = options.defaultSort ?? { column: 0, direction: 'asc' };
  /** @type {SortState} */
  const sort = options.sort ?? { ...defaultSort };
  if (sort.column === null) {
    sort.column = defaultSort.column;
    sort.direction = defaultSort.direction;
  }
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
  const defaultName = columns[defaultSort.column] || 'column';
  const defaultDirection = defaultSort.direction === 'asc' ? 'ascending' : 'descending';
  const defaultLabel = `${defaultName} (${defaultDirection})`;
  const status = el('span', { class: 'muted table-sort-status', text: `Default order: ${defaultLabel}` });
  const reset = el('button', {
    type: 'button',
    class: 'table-reset',
    text: 'Reset sorting',
    title: `Reset to default order: ${defaultLabel}`,
    disabled: '',
    onclick: () => {
      sort.column = defaultSort.column;
      sort.direction = defaultSort.direction;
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
    const atDefault = sort.column === defaultSort.column && sort.direction === defaultSort.direction;
    reset.disabled = atDefault;
    const name = columns[sort.column] || 'column';
    const direction = sort.direction === 'asc' ? 'ascending' : 'descending';
    status.textContent = atDefault
      ? `Default order: ${defaultLabel}`
      : `Sorted by ${name} (${direction}); default: ${defaultLabel}`;
  }

  const wrap = el(
    'div',
    { class: 'table-box' },
    el('div', { class: 'table-toolbar' }, status, reset),
    el('div', { class: 'table-wrap' }, el('table', {}, el('thead', {}, el('tr', {}, ...headers)), body)),
  );
  draw();
  return wrap;
}

export function flag(value) {
  return badge(value ? 'true' : 'false', value ? 'success' : 'neutral');
}

export const SERVICE_COLUMNS = ['id', 'category', 'port', 'internal_port', 'ready', 'listening', 'pid', 'launch'];

export function serviceCells(service) {
  return [
    service.id,
    Array.isArray(service.category) ? service.category.join(', ') : service.category || '-',
    sortCell(String(service.port), service.port),
    sortCell(service.internal_port === null ? '-' : String(service.internal_port), service.internal_port),
    sortCell(flag(service.ready), service.ready),
    sortCell(flag(service.listening), service.listening),
    sortCell(service.pid ? String(service.pid) : '-', service.pid ?? null),
    service.launch || '-',
  ];
}

export const RUN_COLUMNS = ['area', 'run_id', 'name', 'status', 'outcome', 'modified', 'report'];

export function runCells(run) {
  return [
    run.area,
    sortCell(el('span', { class: 'mono', text: run.run_id }), run.run_id),
    sortCell(el('span', { class: 'mono', text: run.name }), run.name),
    badge(run.status, run.status === 'completed' ? 'success' : 'neutral'),
    run.outcome,
    sortCell(timeAgo(run.modified), run.modified),
    run.report ? el('span', { class: 'mono', text: run.report }) : '-',
  ];
}

export function runTable(runs, options = {}) {
  return table(RUN_COLUMNS, runs.map(runCells), {
    defaultSort: { column: RUN_COLUMNS.indexOf('modified'), direction: 'desc' },
    ...options,
  });
}

export function empty(text) {
  return el('div', { class: 'empty', text });
}

export function failure(error) {
  return el('div', { class: 'error', text: error instanceof Error ? error.message : String(error) });
}

let memoryUnit = 'GiB';

export function setMemoryUnit(unit) {
  memoryUnit = unit === 'GB' ? 'GB' : 'GiB';
}

export function bytes(value) {
  if (value === null || value === undefined) return '-';
  const decimal = memoryUnit === 'GB';
  const large = decimal ? 1e9 : 1024 ** 3;
  const largeUnit = decimal ? 'GB' : 'GiB';
  const small = decimal ? 1e6 : 1024 ** 2;
  const smallUnit = decimal ? 'MB' : 'MiB';
  const scaled = value / large;
  return scaled >= 1 ? `${scaled.toFixed(2)} ${largeUnit}` : `${(value / small).toFixed(0)} ${smallUnit}`;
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
  return el('div', { class: 'grid' }, ...commands.map((command) => el('code', { class: 'command', text: command })));
}
