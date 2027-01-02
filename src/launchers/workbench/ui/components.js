/** Small DOM helpers shared by the workbench views. */

import { table } from './table.js';

export {
  bytes,
  columnLabel,
  memoryUnitLabel,
  memoryValue,
  pageQuery,
  registerPageFilter,
  refreshTable,
  setPageQuery,
  setMemoryUnit,
  table,
} from './table.js';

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
  const options = columns ? { columns } : undefined;
  if (!entries.some((entry) => entry.running)) {
    holder.replaceChildren(
      resourceTable(
        entries.map((entry) => entry.cells),
        options,
      ),
    );
    return;
  }
  const rows = entries.filter((entry) => entry.active).map((entry) => entry.cells);
  const inactive = entries.filter((entry) => !entry.active).map((entry) => entry.cells);
  holder.replaceChildren(resourceTable(rows, options));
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

export function linkListCell(urls) {
  if (!Array.isArray(urls) || !urls.length) return '-';
  const wrapper = el('span', {});
  urls.forEach((url, index) => {
    if (index) wrapper.append(document.createTextNode(' · '));
    const href = String(url);
    wrapper.append(el('a', { href, title: href, target: '_blank', rel: 'noopener', text: 'link' }));
  });
  return sortCell(wrapper, urls.join(' '));
}

export async function engineGroupedView(container, load, columns, cellsFor) {
  try {
    const payload = await load();
    const groups = Array.isArray(payload.groups) ? payload.groups : [];
    const rows = Array.isArray(payload.engines) ? payload.engines : [];
    const sections = groups.map((group) => {
      const cells = rows.filter((row) => row.group === group.id).map(cellsFor);
      return card(
        `${group.title} (${cells.length})`,
        cells.length ? table(columns, cells) : el('p', { class: 'muted', text: 'No engines' }),
      );
    });
    container.replaceChildren(...sections);
  } catch (error) {
    container.replaceChildren(failure(error));
  }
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
