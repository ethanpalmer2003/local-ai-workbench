/** Sortable, filterable table renderer shared by the workbench views. */

import { el } from './components.js';

/** @typedef {{ column: number | null, direction: 'asc' | 'desc' }} SortState */

let memoryUnit = 'GiB';

export function setMemoryUnit(unit) {
  memoryUnit = unit === 'GB' ? 'GB' : 'GiB';
}

export function memoryValue(value) {
  if (value === null || value === undefined) return '-';
  const divisor = memoryUnit === 'GB' ? 1e9 : 1024 ** 3;
  return (value / divisor).toFixed(2);
}

export function memoryUnitLabel() {
  return memoryUnit;
}

export function bytes(value) {
  const text = memoryValue(value);
  return text === '-' ? '-' : `${text} ${memoryUnit}`;
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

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
  const key = String(column || '')
    .trim()
    .toLowerCase();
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
  PAGE_QUERY = String(value || '')
    .trim()
    .toLowerCase();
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

const NUMBER_PATTERN = /^([+-]?(?:\d[\d,]*\.?\d*|\.\d+))\s*(%|[kKmMgGtTpP]i?[bB]|[bB])?$/;

function numericColumn(entries, column) {
  let seen = false;
  for (const entry of entries) {
    const text = cellDisplayText(entry.row[column]);
    if (isBlank(text)) continue;
    if (!NUMBER_PATTERN.test(text.trim())) return false;
    seen = true;
  }
  return seen;
}

function filterActive(filter) {
  return filter instanceof Set && filter.size > 0;
}

function filterCount(filter) {
  return filter instanceof Set ? filter.size : 0;
}

function hasSelectControl(cell) {
  const content = sortCellContent(cell);
  if (!(content instanceof Element)) return false;
  if (content.matches('select, input, textarea')) return true;
  return Boolean(content.querySelector('select, input, textarea'));
}

function filterableColumns(entries, count) {
  return Array.from(
    { length: count },
    (_, column) => !entries.some((entry) => hasSelectControl(entry.row[column])) && !numericColumn(entries, column),
  );
}

/**
 * @param {string[]} columns
 * @param {unknown[][]} rows
 * @param {{ defaultSort?: SortState }} [options]
 */
export function table(columns, rows, options = {}) {
  const starColumn = columns.indexOf('stars');
  const fallbackSort = starColumn >= 0 ? { column: starColumn, direction: 'desc' } : { column: 0, direction: 'asc' };
  const defaultSort = options.defaultSort ?? fallbackSort;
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
    let filter = schema.filters[column];
    if (!(filter instanceof Set)) {
      filter = new Set();
      schema.filters[column] = filter;
    }
    const selected = filter;
    const clear = el('button', {
      type: 'button',
      class: 'column-filter-clear',
      text: 'Clear',
      onclick: () => {
        schema.filters[column] = new Set();
        closeMenu();
        draw();
      },
    });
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
    menu = el(
      'div',
      { class: 'column-filter-menu', role: 'group', 'aria-label': `Filter ${labels[column] || 'column'}` },
      el(
        'div',
        { class: 'column-filter-title' },
        el('span', { text: (labels[column] || 'Column').toUpperCase() }),
        clear,
      ),
      options,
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

  function draw() {
    for (const entry of entries) {
      entry.searchText = entry.row.map(cellSearchText).join(' ').toLowerCase();
      entry.filterValues = entry.row.map((cell) => cellDisplayText(cell));
    }
    const query = PAGE_QUERY;
    const activeFilters = Object.entries(schema.filters).filter(([, filter]) => filterActive(filter));
    const matching = entries.filter((entry) => {
      if (query && !entry.searchText.includes(query)) return false;
      return activeFilters.every(([column, filter]) => filter.has(entry.filterValues[Number(column)]));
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
      const detail = count ? `${count} selected` : '';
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
