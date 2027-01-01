const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ESCAPES[character]);
}

function commentIndex(line) {
  let quote = '';
  for (let index = 0; index < line.length; index += 1) {
    const character = line[index];
    if (quote) {
      if (character === quote && line[index - 1] !== '\\') quote = '';
      continue;
    }
    if (character === '"' || character === "'") {
      quote = character;
      continue;
    }
    if (character === '#' && (index === 0 || /\s/.test(line[index - 1]))) return index;
  }
  return -1;
}

function renderLine(line) {
  const marker = commentIndex(line);
  const code = marker < 0 ? line : line.slice(0, marker);
  const comment = marker < 0 ? '' : line.slice(marker);
  const key = code.match(/^(\s*(?:-\s+)?)([^:#][^:]*?)(:)(\s.*|)$/);
  let html = '';
  if (key) {
    html = `${escapeHtml(key[1])}<span class="yaml-key">${escapeHtml(key[2])}</span>:${escapeHtml(key[3])}`;
  } else {
    const dash = code.match(/^(\s*)(-\s+)(.*)$/);
    html = dash
      ? `${escapeHtml(dash[1])}<span class="yaml-dash">${escapeHtml(dash[2])}</span>${escapeHtml(dash[3])}`
      : escapeHtml(code);
  }
  if (comment) html += `<span class="yaml-comment">${escapeHtml(comment)}</span>`;
  return html;
}

export function renderYaml(text) {
  const lines = String(text || '').split(/\r?\n/);
  return `<pre class="yaml-code">${lines.map(renderLine).join('\n')}</pre>`;
}
