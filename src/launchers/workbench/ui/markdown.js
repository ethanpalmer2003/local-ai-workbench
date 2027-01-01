const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const SPECIAL = new Set(['`', '[', '!', '*']);
const LIST_LINE = /^(\s*)([-*+]|\d+\.)\s+(.*)$/;
const BLOCK_START = /^(?:\s*```|\s*#{1,6}\s|\s*>|\s*(?:[-*+]|\d+\.)\s+)|^\s*(?:[-*_]\s*){3,}$/;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ESCAPES[character]);
}

function renderInline(text, linkFor) {
  let out = '';
  let index = 0;
  while (index < text.length) {
    const rest = text.slice(index);
    const character = text[index];
    if (character === '`') {
      const end = text.indexOf('`', index + 1);
      if (end > index + 1) {
        out += `<code>${escapeHtml(text.slice(index + 1, end))}</code>`;
        index = end + 1;
        continue;
      }
    }
    if (character === '!' && text[index + 1] === '[') {
      const image = rest.match(/^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/);
      if (image) {
        out += `<span class="md-image" title="${escapeHtml(image[2])}">${escapeHtml(image[1] || image[2])}</span>`;
        index += image[0].length;
        continue;
      }
    }
    if (character === '[') {
      const link = rest.match(/^\[([^\]]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/);
      if (link) {
        const label = renderInline(link[1], linkFor);
        const target = linkFor ? linkFor(link[2]) : {};
        if (target.href) {
          out += `<a href="${escapeHtml(target.href)}" target="_blank" rel="noopener">${label}</a>`;
        } else if (target.doc) {
          out += `<a href="#" data-doc="${escapeHtml(target.doc)}">${label}</a>`;
        } else {
          out += `<span class="md-link" title="${escapeHtml(link[2])}">${label}</span>`;
        }
        index += link[0].length;
        continue;
      }
    }
    if (character === '*' && text[index + 1] === '*') {
      const end = text.indexOf('**', index + 2);
      if (end > index + 2) {
        out += `<strong>${renderInline(text.slice(index + 2, end), linkFor)}</strong>`;
        index = end + 2;
        continue;
      }
    }
    if (character === '*') {
      const end = text.indexOf('*', index + 1);
      if (end > index + 1) {
        out += `<em>${renderInline(text.slice(index + 1, end), linkFor)}</em>`;
        index = end + 1;
        continue;
      }
    }
    let next = index + 1;
    while (next < text.length && !SPECIAL.has(text[next])) next += 1;
    out += escapeHtml(text.slice(index, next));
    index = next;
  }
  return out;
}

function isTableSeparator(line) {
  const trimmed = line.trim();
  if (!trimmed.includes('-') || !trimmed.includes('|')) return false;
  return /^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$/.test(trimmed);
}

function splitRow(line) {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function renderList(lines, start, linkFor) {
  const stack = [];
  let html = '';
  let index = start;
  while (index < lines.length) {
    const match = lines[index].match(LIST_LINE);
    if (!match) break;
    const indent = match[1].replace(/\t/g, '    ').length;
    const tag = /^\d+\.$/.test(match[2]) ? 'ol' : 'ul';
    while (stack.length && indent < stack[stack.length - 1].indent) {
      const closed = stack.pop();
      if (closed.itemOpen) html += '</li>';
      html += `</${closed.tag}>`;
    }
    if (!stack.length || indent > stack[stack.length - 1].indent) {
      html += `<${tag}>`;
      stack.push({ indent, tag, itemOpen: false });
    } else if (tag !== stack[stack.length - 1].tag) {
      const closed = stack.pop();
      if (closed.itemOpen) html += '</li>';
      html += `</${closed.tag}><${tag}>`;
      stack.push({ indent, tag, itemOpen: false });
    }
    const current = stack[stack.length - 1];
    if (current.itemOpen) html += '</li>';
    const content = match[3].replace(/^\[([ xX])\]\s*/, (_, mark) => (mark.trim() ? '&#9745; ' : '&#9744; '));
    html += `<li>${renderInline(content, linkFor)}`;
    current.itemOpen = true;
    index += 1;
  }
  while (stack.length) {
    const closed = stack.pop();
    if (closed.itemOpen) html += '</li>';
    html += `</${closed.tag}>`;
  }
  return { html, next: index };
}

function renderBlocks(lines, linkFor) {
  let html = '';
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }
    const fence = line.match(/^\s*```(\w*)/);
    if (fence) {
      const code = [];
      index += 1;
      while (index < lines.length && !/^\s*```/.test(lines[index])) code.push(lines[index++]);
      if (index < lines.length) index += 1;
      html += `<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`;
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      html += `<h${level}>${renderInline(heading[2], linkFor)}</h${level}>`;
      index += 1;
      continue;
    }
    if (/^\s*(?:[-*_]\s*){3,}$/.test(line)) {
      html += '<hr>';
      index += 1;
      continue;
    }
    if (/^\s*>/.test(line)) {
      const quoted = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quoted.push(lines[index].replace(/^\s*>\s?/, ''));
        index += 1;
      }
      html += `<blockquote>${renderBlocks(quoted, linkFor)}</blockquote>`;
      continue;
    }
    if (line.includes('|') && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
      const header = splitRow(line);
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].trim().startsWith('|')) rows.push(splitRow(lines[index++]));
      const head = header.map((cell) => `<th>${renderInline(cell, linkFor)}</th>`).join('');
      const body = rows
        .map((row) => `<tr>${row.map((cell) => `<td>${renderInline(cell, linkFor)}</td>`).join('')}</tr>`)
        .join('');
      html += `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
      continue;
    }
    if (LIST_LINE.test(line)) {
      const list = renderList(lines, index, linkFor);
      html += list.html;
      index = list.next;
      continue;
    }
    const paragraph = [line.trim()];
    index += 1;
    while (index < lines.length && lines[index].trim() && !BLOCK_START.test(lines[index])) {
      if (lines[index].includes('|') && index + 1 < lines.length && isTableSeparator(lines[index + 1])) break;
      paragraph.push(lines[index].trim());
      index += 1;
    }
    html += `<p>${renderInline(paragraph.join(' '), linkFor)}</p>`;
  }
  return html;
}

export function renderMarkdown(text, linkFor) {
  return renderBlocks(String(text || '').split(/\r?\n/), linkFor);
}
