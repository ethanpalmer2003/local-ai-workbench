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

export function resourceRows(holder, entries, columns) {
  const rows = entries.filter((entry) => entry.active).map((entry) => entry.cells);
  const inactive = entries.filter((entry) => !entry.active).map((entry) => entry.cells);
  holder.replaceChildren(resourceTable(rows, columns ? { columns } : undefined));
  if (inactive.length) holder.append(inactiveFolder(inactive, columns));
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

export function clipCell(text, className = '') {
  const value = String(text || '-');
  const span = el('span', { class: `data-clip ${className}`.trim(), title: value, text: value });
  span.addEventListener('click', () => {
    span.classList.toggle('open');
    span.setAttribute('aria-expanded', String(span.classList.contains('open')));
  });
  span.setAttribute('role', 'button');
  span.setAttribute('tabindex', '0');
  span.setAttribute('aria-expanded', 'false');
  span.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      span.click();
    }
  });
  return span;
}

/** @typedef {{ column: number | null, direction: 'asc' | 'desc' }} SortState */
/** @typedef {{ content: unknown, value: unknown }} SortCell */

export function sortCell(content, value) {
  return { content, value };
}

let notesPopover = null;
let notesButton = null;

function closeNotesPopover() {
  if (!notesPopover) return;
  notesPopover.cleanup?.();
  notesPopover.remove();
  notesButton?.setAttribute('aria-expanded', 'false');
  notesPopover = null;
  notesButton = null;
}

function toggleTextPopover(text, button, label = 'Note') {
  if (notesPopover && notesButton === button) {
    closeNotesPopover();
    return;
  }
  closeNotesPopover();
  const popover = el('div', { class: 'notes-popover', role: 'dialog', 'aria-label': label }, el('div', { text }));
  document.body.append(popover);
  const width = Math.min(360, window.innerWidth - 16);
  popover.style.width = `${width}px`;
  const rect = button.getBoundingClientRect();
  const height = popover.getBoundingClientRect().height;
  const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8));
  const top = rect.bottom + height + 8 > window.innerHeight ? Math.max(8, rect.top - height - 6) : rect.bottom + 6;
  popover.style.left = `${left}px`;
  popover.style.top = `${top}px`;
  const onDocumentClick = (event) => {
    if (!popover.contains(event.target) && event.target !== button) closeNotesPopover();
  };
  const onKeyDown = (event) => {
    if (event.key === 'Escape') closeNotesPopover();
  };
  popover.cleanup = () => {
    document.removeEventListener('click', onDocumentClick);
    document.removeEventListener('keydown', onKeyDown);
  };
  document.addEventListener('click', onDocumentClick);
  document.addEventListener('keydown', onKeyDown);
  notesPopover = popover;
  notesButton = button;
  button.setAttribute('aria-expanded', 'true');
}

function toggleNotesPopover(text, button) {
  toggleTextPopover(text, button, 'Note');
}

export function pathLink(path, onclick = null, className = '') {
  const title = String(path || '').trim();
  if (!title || title === '-') return el('span', { class: 'muted', text: '-' });
  const classes = ['link-button', 'path-link', className].filter(Boolean).join(' ');
  if (typeof onclick === 'function') {
    return el('button', { type: 'button', class: classes, title, text: 'path', onclick });
  }
  const button = el('button', { type: 'button', class: classes, title, text: 'path' });
  button.addEventListener('click', (event) => {
    event.stopPropagation();
    toggleTextPopover(title, button, 'Path');
  });
  return button;
}

export function notesCell(notes) {
  const text = String(notes || '').trim();
  if (!text) return '';
  const button = el('button', {
    type: 'button',
    class: 'notes-button',
    text: 'Notes',
    'aria-label': 'Show note',
    'aria-expanded': 'false',
    onclick: (event) => {
      event.stopPropagation();
      toggleNotesPopover(text, button);
    },
  });
  return sortCell(button, text);
}

function sortCellContent(cell) {
  if (cell !== null && typeof cell === 'object' && !(cell instanceof Node) && 'content' in cell && 'value' in cell) {
    return cell.content;
  }
  return cell;
}

function cellSortValue(cell) {
  if (cell !== null && typeof cell === 'object' && !(cell instanceof Node) && 'content' in cell && 'value' in cell) {
    return typeof cell.value === 'function' ? cell.value() : cell.value;
  }
  if (cell === null || cell === undefined) return null;
  if (typeof cell === 'number' || typeof cell === 'boolean') return cell;
  const text = cell instanceof Node ? (cell.textContent ?? '') : String(cell);
  return text.trim();
}

function cellSearchText(cell) {
  const value = cellSortValue(cell);
  return value === null || value === undefined ? '' : String(value);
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

const COLUMN_ABBREVIATIONS = new Map(
  [
    ['category', 'cat'],
    ['title', 'ttl'],
    ['engine', 'eng'],
    ['installed', 'inst'],
    ['focus', 'focus'],
    ['moe', 'moe'],
    ['targets', 'tgt'],
    ['builds', 'bld'],
    ['evidence', 'ev'],
    ['date', 'date'],
    ['estimated_vram', 'est'],
    ['real_vram', 'vram'],
    ['text_encoder', 'te'],
    ['diffusion', 'dif'],
    ['notes', 'note'],
    ['framework', 'fw'],
    ['platform', 'os'],
    ['build', 'bld'],
    ['profile', 'prof'],
    ['context', 'ctx'],
    ['decode', 'dec'],
    ['prefill', 'pre'],
    ['prompt', 'tok'],
    ['date', 'date'],
    ['version', 'ver'],
    ['process_peak', 'proc'],
    ['load_peak', 'load'],
    ['request_peak', 'req'],
    ['adapter_peak', 'adp'],
    ['samples', 'n'],
    ['source', 'src'],
    ['document', 'doc'],
    ['document a', 'doc a'],
    ['document b', 'doc b'],
    ['links', 'lnk'],
    ['lines', 'ln'],
    ['words', 'wd'],
    ['shared lines', 'shared'],
    ['similarity', 'sim'],
    ['reason', 'why'],
    ['file type', 'type'],
    ['classes', 'cls'],
    ['functions', 'fn'],
    ['section', 'sec'],
    ['folders', 'dirs'],
    ['markdown files', 'md'],
    ['python modules', 'py'],
    ['provider', 'prov'],
    ['usage', 'use'],
    ['windows', 'win'],
    ['status', 'st'],
    ['detail', 'det'],
    ['process', 'proc'],
    ['resource', 'res'],
    ['proxy', 'prx'],
    ['direct', 'dir'],
    ['purpose', 'goal'],
    ['listener', 'list'],
    ['address', 'addr'],
    ['controls', 'ctl'],
  ].map(([column, short]) => [column, short]),
);

export function columnLabel(column) {
  const key = String(column || '').trim().toLowerCase();
  return COLUMN_ABBREVIATIONS.get(key) || column || '';
}

const TABLE_SCHEMAS = new Map();
const TABLE_REFRESH = new WeakMap();
const PAGE_FILTERS = new Set();
let TABLE_FILTER_ID = 0;
let PAGE_QUERY = '';

export function pageQuery() {
  return PAGE_QUERY;
}

export function setPageQuery(value) {
  PAGE_QUERY = String(value || '').trim().toLowerCase();
  for (const listener of [...PAGE_FILTERS]) {
    if (listener.node.isConnected) listener.draw();
    else PAGE_FILTERS.delete(listener);
  }
}

export function registerPageFilter(node, draw) {
  const listener = { node, draw };
  PAGE_FILTERS.add(listener);
  return () => PAGE_FILTERS.delete(listener);
}

export function refreshTable(node) {
  const refresh = TABLE_REFRESH.get(node);
  if (refresh) refresh();
}

function schemaFor(columns, defaultSort) {
  const key = `${columns.join('\u001f')}|${defaultSort.column}:${defaultSort.direction}`;
  const existing = TABLE_SCHEMAS.get(key);
  if (existing) return existing;
  const schema = {
    columns,
    defaultSort: { ...defaultSort },
    sort: { ...defaultSort },
    filters: {},
    listeners: new Set(),
  };
  TABLE_SCHEMAS.set(key, schema);
  return schema;
}

function redrawSchema(schema) {
  for (const listener of [...schema.listeners]) {
    if (listener.node.isConnected) listener.draw();
    else schema.listeners.delete(listener);
  }
}

function cellDisplayText(cell) {
  const content = sortCellContent(cell);
  if (content === null || content === undefined) return '';
  if (content instanceof Node) return (content.textContent ?? '').trim();
  return String(content).trim();
}

function columnFilterValues(entries, column) {
  const values = new Set();
  for (const entry of entries) values.add(cellDisplayText(entry.row[column]));
  return [...values].sort((left, right) => collator.compare(left, right));
}

const NUMBER_UNITS = {
  b: 1,
  kb: 1000,
  mb: 1000 ** 2,
  gb: 1000 ** 3,
  tb: 1000 ** 4,
  kib: 1024,
  mib: 1024 ** 2,
  gib: 1024 ** 3,
  tib: 1024 ** 4,
};
const NUMBER_PATTERN = /^([+-]?(?:\d[\d,]*\.?\d*|\.\d+))\s*(%|[kKmMgGtTpP]i?[bB]|[bB])?$/;

function parseNumericText(text) {
  const match = NUMBER_PATTERN.exec(String(text || '').trim());
  if (!match) return null;
  const value = Number(match[1].replace(/,/g, ''));
  if (!Number.isFinite(value)) return null;
  const unit = (match[2] || '').toLowerCase();
  if (unit && unit !== '%' && !(unit in NUMBER_UNITS)) return null;
  return { value, unit };
}

function numericColumnInfo(entries, column) {
  const values = [];
  let hasMemory = false;
  let hasPercent = false;
  let hasPlain = false;
  let largest = 0;
  let largestUnit = '';
  for (const entry of entries) {
    const text = cellDisplayText(entry.row[column]);
    if (isBlank(text)) continue;
    const parsed = parseNumericText(text);
    if (!parsed) return null;
    if (parsed.unit === '%') {
      hasPercent = true;
      values.push(parsed.value);
    } else if (parsed.unit && parsed.unit in NUMBER_UNITS) {
      hasMemory = true;
      const size = parsed.value * NUMBER_UNITS[parsed.unit];
      values.push(size);
      if (size >= largest) {
        largest = size;
        largestUnit = parsed.unit;
      }
    } else if (parsed.unit) {
      return null;
    } else {
      hasPlain = true;
      values.push(parsed.value);
    }
  }
  if (!values.length) return null;
  if (hasMemory && (hasPercent || hasPlain)) return null;
  if (hasPercent && hasPlain) return null;
  const kind = hasMemory ? 'bytes' : hasPercent ? 'percent' : 'number';
  const large = memoryUnit === 'GB' ? 'gb' : 'gib';
  const small = memoryUnit === 'GB' ? 'mb' : 'mib';
  const unit = kind === 'bytes' ? (largest >= NUMBER_UNITS[large] ? large : small) : '';
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low;
  const step =
    kind === 'number' && Number.isInteger(low) && Number.isInteger(high)
      ? Math.max(1, Math.round(span / 100))
      : Math.max(span / 100, 0.1);
  return { kind, unit, min: low, max: high, step };
}

function rangeValueText(info, value) {
  if (info.kind === 'bytes') return bytes(value);
  if (info.kind === 'percent') return `${Number(value.toFixed(1))}%`;
  return String(Number(value.toFixed(2)));
}

function filterNumber(cell, info) {
  if (!info) return null;
  const text = cellDisplayText(cell);
  if (isBlank(text)) return null;
  const parsed = parseNumericText(text);
  if (!parsed) return null;
  if (info.kind === 'bytes') {
    const unit = parsed.unit && parsed.unit !== '%' ? parsed.unit : info.unit;
    return parsed.value * (NUMBER_UNITS[unit] || 0);
  }
  return parsed.value;
}

function emptyRange() {
  return { min: null, max: null };
}

function filterActive(filter) {
  if (!filter) return false;
  if (filter instanceof Set) return filter.size > 0;
  return filter.min !== null || filter.max !== null;
}

function filterCount(filter) {
  if (!filter) return 0;
  if (filter instanceof Set) return filter.size;
  return Number(filter.min !== null) + Number(filter.max !== null);
}

function hasSelectControl(cell) {
  const content = sortCellContent(cell);
  if (!(content instanceof Element)) return false;
  if (content.matches('select, input, textarea')) return true;
  return Boolean(content.querySelector('select, input, textarea'));
}

function filterableColumns(entries, count) {
  return Array.from({ length: count }, (_, column) => !entries.some((entry) => hasSelectControl(entry.row[column])));
}

/**
 * @param {string[]} columns
 * @param {unknown[][]} rows
 * @param {{ defaultSort?: SortState }} [options]
 */
export function table(columns, rows, options = {}) {
  const defaultSort = options.defaultSort ?? { column: 0, direction: 'asc' };
  const schema = schemaFor(columns, defaultSort);
  const labels = schema.columns;
  const schemaDefault = schema.defaultSort;
  const sort = schema.sort;
  const entries = rows.map((row) => ({
    row,
    tr: el('tr', {}, ...row.map((cell) => el('td', {}, sortCellContent(cell)))),
    searchText: '',
    filterValues: [],
    filterNumbers: [],
  }));
  const filterButtons = [];
  const filterable = filterableColumns(entries, labels.length);
  const numericInfo = filterable.map((ok, index) => (ok ? numericColumnInfo(entries, index) : null));
  const buttons = labels.map((column, index) => {
    const indicator = el('span', { class: 'sort-indicator', 'aria-hidden': 'true' });
    const label = columnLabel(column);
    const fullName = column || 'column';
    return el(
      'button',
      {
        type: 'button',
        class: 'sort-button',
        title: fullName,
        'aria-label': `Sort by ${fullName}`,
        onclick: () => {
          if (sort.column === index) sort.direction = sort.direction === 'asc' ? 'desc' : 'asc';
          else {
            sort.column = index;
            sort.direction = 'asc';
          }
          redrawSchema(schema);
        },
      },
      label,
      indicator,
    );
  });
  const headers = labels.map((column, index) => {
    if (!filterable[index]) {
      filterButtons[index] = null;
      return el('th', { scope: 'col', 'aria-sort': 'none' }, el('div', { class: 'th-head' }, buttons[index]));
    }
    const filterButton = el(
      'button',
      {
        type: 'button',
        class: 'column-filter-button',
        title: `Filter ${column || 'column'}`,
        'aria-label': `Filter ${column || 'column'}`,
      },
      el('span', { class: 'filter-icon', 'aria-hidden': 'true' }),
      el('span', { class: 'filter-count', 'aria-hidden': 'true' }),
    );
    filterButtons[index] = filterButton;
    filterButton.addEventListener('click', (event) => {
      event.stopPropagation();
      openFilterMenu(index, filterButton);
    });
    return el(
      'th',
      { scope: 'col', 'aria-sort': 'none' },
      el('div', { class: 'th-head' }, buttons[index], filterButton),
    );
  });
  const body = el('tbody');
  const defaultName = labels[schemaDefault.column] || 'column';
  const defaultDirection = schemaDefault.direction === 'asc' ? 'ascending' : 'descending';
  const defaultLabel = `${defaultName} (${defaultDirection})`;
  const defaultStatus = el('span', { class: 'muted table-sort-status', text: `Default order: ${defaultLabel}` });
  const currentStatus = el('span', { class: 'muted table-sort-status', text: `Current order: ${defaultLabel}` });
  const reset = el('button', {
    type: 'button',
    class: 'table-reset',
    text: 'Reset sorting',
    title: `Reset to default order: ${defaultLabel}`,
    disabled: '',
    onclick: () => {
      sort.column = schemaDefault.column;
      sort.direction = schemaDefault.direction;
      redrawSchema(schema);
    },
  });
  const clearFilters = el('button', {
    type: 'button',
    class: 'table-reset',
    text: 'Clear filters',
    title: 'Clear column filters',
    disabled: '',
    onclick: () => {
      schema.filters = {};
      closeMenu();
      draw();
    },
  });
  let menu = null;
  let menuButton = null;
  const onOutside = (event) => {
    if (menu && !menu.contains(event.target) && !menuButton?.contains(event.target)) closeMenu();
  };
  const onKey = (event) => {
    if (event.key === 'Escape') closeMenu();
  };
  function closeMenu() {
    if (menu) menu.remove();
    menu = null;
    menuButton = null;
    document.removeEventListener('click', onOutside);
    document.removeEventListener('keydown', onKey);
  }
  function openFilterMenu(column, button) {
    if (menu && menuButton === button) {
      closeMenu();
      return;
    }
    closeMenu();
    const info = numericInfo[column];
    let filter = schema.filters[column];
    if (info) {
      if (filter instanceof Set || !filter || typeof filter !== 'object') filter = emptyRange();
      schema.filters[column] = filter;
    } else if (filter && !(filter instanceof Set)) {
      filter = new Set();
      schema.filters[column] = filter;
    } else if (!filter) {
      filter = new Set();
      schema.filters[column] = filter;
    }
    const clear = el('button', {
      type: 'button',
      class: 'column-filter-clear',
      text: 'Clear',
      onclick: () => {
        schema.filters[column] = info ? emptyRange() : new Set();
        closeMenu();
        draw();
      },
    });
    let body;
    if (info) {
      const range = filter;
      const startMin = range.min === null || range.min === undefined ? info.min : range.min;
      const startMax = range.max === null || range.max === undefined ? info.max : range.max;
      const minOutput = el('output', { class: 'column-filter-range-output' });
      const maxOutput = el('output', { class: 'column-filter-range-output' });
      const slider = (label, value) =>
        el('input', {
          type: 'range',
          class: 'column-filter-range-slider',
          min: String(info.min),
          max: String(info.max),
          step: String(info.step),
          value: String(value),
          'aria-label': `${label} ${labels[column] || 'column'}`,
        });
      const minInput = slider('Min', startMin);
      const maxInput = slider('Max', startMax);
      const minField = el(
        'div',
        { class: 'column-filter-range-field' },
        el('div', { class: 'column-filter-range-head' }, el('span', { text: 'Min' }), minOutput),
        minInput,
      );
      const maxField = el(
        'div',
        { class: 'column-filter-range-field' },
        el('div', { class: 'column-filter-range-head' }, el('span', { text: 'Max' }), maxOutput),
        maxInput,
      );
      minOutput.textContent = rangeValueText(info, startMin);
      maxOutput.textContent = rangeValueText(info, startMax);
      const sync = (changed) => {
        let low = Number(minInput.value);
        let high = Number(maxInput.value);
        if (low > high) {
          if (changed === 'min') {
            high = low;
            maxInput.value = String(high);
          } else {
            low = high;
            minInput.value = String(low);
          }
        }
        range.min = low <= info.min ? null : low;
        range.max = high >= info.max ? null : high;
        minOutput.textContent = rangeValueText(info, low);
        maxOutput.textContent = rangeValueText(info, high);
        draw();
      };
      minInput.addEventListener('input', () => sync('min'));
      maxInput.addEventListener('input', () => sync('max'));
      body = el('div', { class: 'column-filter-range' }, minField, maxField);
    } else {
      const selected = filter;
      const options = el('div', { class: 'column-filter-options' });
      for (const value of columnFilterValues(entries, column)) {
        const id = `table-filter-${++TABLE_FILTER_ID}`;
        const checkbox = el('input', { type: 'checkbox', id });
        checkbox.checked = selected.has(value);
        checkbox.addEventListener('change', () => {
          if (checkbox.checked) selected.add(value);
          else selected.delete(value);
          draw();
        });
        options.append(
          el(
            'label',
            { class: 'column-filter-option', for: id, title: value || '(blank)' },
            checkbox,
            el('span', { text: value || '(blank)' }),
          ),
        );
      }
      body = options;
    }
    menu = el(
      'div',
      { class: 'column-filter-menu', role: 'group', 'aria-label': `Filter ${labels[column] || 'column'}` },
      el(
        'div',
        { class: 'column-filter-title' },
        el('span', { text: (labels[column] || 'Column').toUpperCase() }),
        clear,
      ),
      body,
    );
    document.body.append(menu);
    const rect = button.getBoundingClientRect();
    const width = Math.min(240, window.innerWidth - 16);
    menu.style.width = `${width}px`;
    menu.style.left = `${Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8))}px`;
    const menuHeight = Math.min(menu.scrollHeight, 264, window.innerHeight - 16);
    menu.style.top = `${Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - menuHeight - 8))}px`;
    menuButton = button;
    document.addEventListener('click', onOutside);
    document.addEventListener('keydown', onKey);
  }

  let filterSyncScheduled = false;

  function syncFilterButtons() {
    if (!wrap.isConnected) return;
    headers.forEach((header, index) => {
      if (!filterButtons[index]) return;
      header.classList.remove('filter-inline');
      const compactWidth = header.getBoundingClientRect().width;
      header.classList.add('filter-inline');
      const inlineWidth = header.getBoundingClientRect().width;
      if (inlineWidth > compactWidth + 1) header.classList.remove('filter-inline');
    });
  }

  function scheduleFilterSync() {
    if (filterSyncScheduled) return;
    filterSyncScheduled = true;
    requestAnimationFrame(() => {
      filterSyncScheduled = false;
      syncFilterButtons();
    });
  }

  function draw() {
    for (const entry of entries) {
      entry.searchText = entry.row.map(cellSearchText).join(' ').toLowerCase();
      entry.filterValues = entry.row.map((cell) => cellDisplayText(cell));
      entry.filterNumbers = entry.row.map((cell, index) => filterNumber(cell, numericInfo[index]));
    }
    const query = PAGE_QUERY;
    const activeFilters = Object.entries(schema.filters).filter(([, filter]) => filterActive(filter));
    const matching = entries.filter((entry) => {
      if (query && !entry.searchText.includes(query)) return false;
      return activeFilters.every(([column, filter]) => {
        const index = Number(column);
        if (filter instanceof Set) return filter.has(entry.filterValues[index]);
        const value = entry.filterNumbers[index];
        if (value === null) return false;
        return (filter.min === null || value >= filter.min) && (filter.max === null || value <= filter.max);
      });
    });
    const ordered = [...matching];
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
    const rendered = ordered.map((entry) => entry.tr);
    if (!ordered.length) {
      rendered.push(
        el('tr', {}, el('td', { class: 'muted', colspan: String(labels.length), text: 'No matching rows' })),
      );
    }
    const current = [...body.children];
    if (rendered.length !== current.length || rendered.some((node, index) => current[index] !== node)) {
      body.replaceChildren(...rendered);
    }
    headers.forEach((header, index) => {
      const active = sort.column === index;
      header.setAttribute('aria-sort', active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none');
      const button = buttons[index];
      button.dataset.direction = active ? sort.direction : '';
      const name = labels[index] || 'column';
      button.setAttribute(
        'aria-label',
        active ? `Sort by ${name}, ${sort.direction === 'asc' ? 'ascending' : 'descending'}` : `Sort by ${name}`,
      );
      const filterButton = filterButtons[index];
      if (!filterButton) return;
      const filter = schema.filters[index];
      const count = filterCount(filter);
      const badge = filterButton.querySelector('.filter-count');
      if (badge) badge.textContent = count ? String(count) : '';
      filterButton.classList.toggle('active', count > 0);
      const detail = count ? (numericInfo[index] ? 'range' : `${count} selected`) : '';
      const title = detail ? `Filter ${name} (${detail})` : `Filter ${name}`;
      filterButton.title = title;
      filterButton.setAttribute('aria-label', title);
    });
    const atDefault = sort.column === schemaDefault.column && sort.direction === schemaDefault.direction;
    reset.disabled = atDefault;
    clearFilters.disabled = !activeFilters.length;
    const name = labels[sort.column] || 'column';
    const direction = sort.direction === 'asc' ? 'ascending' : 'descending';
    defaultStatus.textContent = `Default order: ${defaultLabel}`;
    currentStatus.textContent = `Current order: ${name} (${direction})`;
    scheduleFilterSync();
  }

  const wrap = el(
    'div',
    { class: 'table-box' },
    el('div', { class: 'table-toolbar' }, clearFilters, reset),
    el('div', { class: 'table-status' }, defaultStatus, currentStatus),
    el('div', { class: 'table-wrap' }, el('table', {}, el('thead', {}, el('tr', {}, ...headers)), body)),
  );
  const listener = { draw, node: wrap };
  schema.listeners.add(listener);
  PAGE_FILTERS.add(listener);
  TABLE_REFRESH.set(wrap, draw);
  draw();
  return wrap;
}

export function flag(value) {
  return badge(value ? 'true' : 'false', value ? 'success' : 'neutral');
}

export const RESOURCE_COLUMNS = ['Resource', 'Detail', 'Address', 'Status', 'Controls'];

export function resourceTable(rows, { columns = RESOURCE_COLUMNS, ...options } = {}) {
  return table(columns, rows, {
    defaultSort: { column: 0, direction: 'asc' },
    ...options,
  });
}

export function actionButtons(buttons) {
  const items = buttons.filter(Boolean);
  if (!items.length) return el('span', { class: 'muted', text: '-' });
  return el(
    'div',
    { class: 'actions' },
    ...items.map((button) =>
      el('button', {
        type: 'button',
        text: button.label,
        'data-action': button.action,
        disabled: button.disabled ? '' : null,
        onclick: button.onclick,
      }),
    ),
  );
}

export function toggleButton(label, active, title, onclick) {
  return el('button', {
    type: 'button',
    class: 'runtime-toggle',
    'data-state': active ? 'loaded' : 'inactive',
    title,
    text: label,
    onclick,
  });
}

export function frameworkStatus(service, state) {
  const inactive = { text: 'inactive', active: false, rank: 0 };
  const active = { text: 'active', active: true, rank: 2 };
  if (!service) return inactive;
  if (state && typeof state.framework_loaded === 'boolean') {
    return state.framework_loaded ? { text: 'active', active: true, rank: 3 } : inactive;
  }
  return service.ready || service.listening ? active : inactive;
}

export function empty(text) {
  return el('div', { class: 'empty', text });
}

export function inactiveFolder(rows, columns) {
  const folder = el('details', { class: 'inactive-folder' });
  folder.append(el('summary', { text: 'Inactive' }));
  folder.append(columns ? resourceTable(rows, { columns }) : resourceTable(rows));
  return folder;
}

export function failure(error) {
  return el('div', { class: 'error', text: error instanceof Error ? error.message : String(error) });
}

const ERROR_LINES = new Set();

export function reportError(error, context = '') {
  const message = error instanceof Error ? error.message : String(error);
  const line = context ? `${context}: ${message}` : message;
  if (!line || ERROR_LINES.has(line)) return;
  ERROR_LINES.add(line);
  const bar = document.getElementById('error-bar');
  if (!bar) return;
  bar.hidden = false;
  bar.textContent = [...ERROR_LINES].join('\n');
}

export function clearErrors() {
  ERROR_LINES.clear();
  const bar = document.getElementById('error-bar');
  if (!bar) return;
  bar.hidden = true;
  bar.textContent = '';
}

let memoryUnit = 'GiB';

export function setMemoryUnit(unit) {
  memoryUnit = unit === 'GB' ? 'GB' : 'GiB';
}

export function memoryValue(value) {
  if (value === null || value === undefined) return '-';
  const divisor = memoryUnit === 'GB' ? 1e9 : 1024 ** 3;
  return (value / divisor).toFixed(2);
}

export function bytes(value) {
  const text = memoryValue(value);
  return text === '-' ? '-' : `${text} ${memoryUnit}`;
}

const pad2 = (value) => String(value).padStart(2, '0');

export function dateText(value) {
  if (value === null || value === undefined || value === '') return '-';
  if (typeof value === 'number' && Number.isFinite(value)) {
    const date = new Date(value < 1e12 ? value * 1000 : value);
    if (Number.isNaN(date.getTime())) return '-';
    return `${pad2(date.getDate())}/${pad2(date.getMonth() + 1)}/${String(date.getFullYear()).slice(-2)}`;
  }
  const text = String(value).trim();
  if (!text) return '-';
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(text);
  if (iso) return `${iso[3]}/${iso[2]}/${iso[1].slice(-2)}`;
  const parsed = new Date(text);
  if (Number.isNaN(parsed.getTime())) return text;
  return `${pad2(parsed.getDate())}/${pad2(parsed.getMonth() + 1)}/${String(parsed.getFullYear()).slice(-2)}`;
}

export function modelText(name, framework) {
  return name ? `${name} (${framework})` : framework;
}

export function commandList(commands) {
  return el('div', { class: 'grid' }, ...commands.map((command) => el('code', { class: 'command', text: command })));
}
