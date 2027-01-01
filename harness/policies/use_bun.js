/** Harness-agnostic policy: use Bun for JavaScript and package commands instead of Node. */

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';

const NODE_BINARIES = new Set(['node', 'nodejs', 'npm', 'npx']);
const CONFIRMED = /\bBUN_FALLBACK_CONFIRMED=1\b/;

export const BUN_REASON =
  'Use Bun instead of Node for this command (`bun` or `bunx`). If you already tried Bun and it failed, ' +
  'prefix the command with BUN_FALLBACK_CONFIRMED=1 and explain what Bun could not do.';

/** Remove heredoc bodies and shell comment lines so data text is not mistaken for a command. */
function commandLines(command) {
  const lines = [];
  let delimiter = null;
  for (const line of command.split(/\r?\n/)) {
    if (delimiter !== null) {
      if (line.trim() === delimiter) delimiter = null;
      continue;
    }
    const heredoc = /<<-?\s*['"]?([A-Za-z_][A-Za-z0-9_]*)['"]?/.exec(line);
    if (heredoc) delimiter = heredoc[1];
    if (!line.trimStart().startsWith('#')) lines.push(line);
  }
  return lines.join('\n');
}

/** The first executable word of one shell segment after env assignments and simple wrappers. */
function executableWord(segment) {
  let rest = segment.trim();
  for (let index = 0; index < 8; index += 1) {
    const assignment = /^(?:[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|\S+))\s+/.exec(rest);
    if (assignment) {
      rest = rest.slice(assignment[0].length);
      continue;
    }
    const wrapper =
      /^(?:(?:env|command|call|exec)\s+|cmd(?:\.exe)?\s+\/c\s+|(?:bash|sh|zsh)\s+(?:-[a-z]*c[a-z]*\s+))/i.exec(rest);
    if (wrapper) {
      rest = rest.slice(wrapper[0].length);
      continue;
    }
    break;
  }
  const match = /^"([^"]+)"|^'([^']+)'|^(\S+)/.exec(rest.trim());
  let word = match ? match[1] || match[2] || match[3] || '' : '';
  word = word.replace(/^["']|["']$/g, '');
  if (/\s/.test(word) && !/[\\/]/.test(word)) word = word.split(/\s+/)[0];
  return word
    .replace(/^.*[\\/]/, '')
    .toLowerCase()
    .replace(/\.(?:cmd|exe|bat)$/i, '');
}

/** Split shell text on command separators outside quotes and escaped characters. */
function commandSegments(command) {
  const text = commandLines(command);
  const segments = [];
  let current = '';
  let quote = '';
  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (quote) {
      current += character;
      if (character === '\\' && quote === '"' && index + 1 < text.length) {
        index += 1;
        current += text[index];
      } else if (character === quote) {
        quote = '';
      }
      continue;
    }
    if (character === '"' || character === "'") {
      quote = character;
      current += character;
      continue;
    }
    if (character === '\\' && index + 1 < text.length) {
      index += 1;
      current += '\\' + text[index];
      continue;
    }
    if (';|&\n()'.includes(character)) {
      if (current.trim()) segments.push(current);
      current = '';
      continue;
    }
    current += character;
  }
  if (current.trim()) segments.push(current);
  return segments;
}

/** Why a shell call tries to run Node or its package tools, or '' when Bun is used or confirmed. */
export function useBunRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  if (!command || CONFIRMED.test(command)) return '';
  for (const segment of commandSegments(command)) {
    if (segment.trim() && NODE_BINARIES.has(executableWord(segment))) return withMatch(BUN_REASON, segment.trim());
  }
  return '';
}
