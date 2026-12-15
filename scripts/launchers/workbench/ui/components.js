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

export function table(columns, rows) {
  const head = el('thead', {}, el('tr', {}, ...columns.map((column) => el('th', { text: column }))));
  const body = el(
    'tbody',
    {},
    ...rows.map((row) => el('tr', {}, ...row.map((cell) => el('td', {}, cell)))),
  );
  return el('div', { class: 'table-wrap' }, el('table', {}, head, body));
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
