/** Harness-agnostic policy: workbench and harness restarts use their owners, not process or cgroup workarounds. */

import { readFileSync } from 'node:fs';

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';

const TARGET =
  /(?:\bai-workbench(?:\.service)?\b|\bAI Workbench\b|\bworkbench\b|src\.launchers\.workbench|launch_runner|launch_workbench|workbench-open\.sh|freehand-web\.sh|\bfreehand\b|\bpi-web\b|\boppi\b|\bcodex\b|\bharness\b)/i;
const PORT = /\b(?:5099|5100|35533)\b/;
const SYS_ACTION =
  /\bsystemctl\b[^;&|]*\b(stop|kill|restart|reload|reload-or-restart|try-restart|start|disable|mask|unmask|reset-failed|enable)\b/i;
const ALLOWED_SYS = /\bsystemctl\b[^;&|]*\b(?:start|restart|reload-or-restart)\b[^;&|]*\bai-workbench\.service\b/i;
const OTHER_SYS_ACTION = /\b(?:stop|kill|disable|mask|unmask|reset-failed|enable|reload|try-restart)\b/i;
const CGROUP = /(?:cgroup.procs|\/sys\/fs\/cgroup)/i;
const TASK_KILL = ['task', 'kill'].join('');
const BROAD_KILL = new RegExp(
  String.raw`^(?:pkill|killall|${TASK_KILL}|Stop-Process|Restart-Service|Stop-Service)\b`,
  'i',
);
const KILL = new RegExp(String.raw`^(?:pkill|killall|kill|fuser|${TASK_KILL}|Stop-Process)\b`, 'i');
const KILL_EXISTS = /\bkill\s+(?:-0|-s\s+0|--signal(?:=|\s+)0)\s+\d+\b/i;
const FUSER_QUERY = /\bfuser\b(?![^;&|]*\s-k\b)/i;
const MANUAL_START =
  /(?:\bpython[0-9.]*\s+-m\s+src\.launchers\.workbench\b|\bpython[0-9.]*\s+-m\s+src\.shared\.launch_runner\b[^;&|]*--identity\s+["']?AI Workbench\b|(?:^|[\\/])launch_workbench\.(?:sh|bat)\b|\bfreehand\s+web\s+--(?:background|daemon)\b)/i;
const SUSPICIOUS = /\b(?:stop|kill|terminate|restart|reload|move|cgroup|systemd)\w*/i;
const PREFIX =
  /^(?:(?:sudo|doas|env|exec|command|nohup|setsid|time|nice|stdbuf|xargs)(?:\s+-[^\s]+)*\s+|[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+/i;

export const REASON =
  'Workbench/harness restart workaround refused: use the owning restart path instead. ' +
  'Restart the workbench with `systemctl --user restart ai-workbench.service` (or `systemctl --user reload-or-restart ai-workbench.service`). ' +
  'Restart a harness from Workbench with `POST /api/harness {"harness":"<id>","action":"restart"}`. ' +
  'For Workbench UI or metadata-only changes, use the Workbench Refresh button or reload the browser page; no service restart is needed. ' +
  'Do not stop or kill workbench/harness processes, create systemd-run units, edit cgroup.procs, or start the workbench/freehand server manually.';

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

function defaultReadProc(pid) {
  try {
    return readFileSync(`/proc/${pid}/cmdline`, 'utf8').replaceAll('\0', ' ').trim();
  } catch {
    return '';
  }
}

function mentionsTarget(text) {
  return TARGET.test(text) || PORT.test(text);
}

function systemctlAllowed(segment) {
  if (!ALLOWED_SYS.test(segment)) return false;
  const rest = segment
    .replace(/\b(?:start|restart|reload-or-restart)\b/i, '')
    .replace(/\bai-workbench\.service\b/gi, ' ')
    .replace(/\bai-workbench\b/gi, ' ')
    .replace(/\bAI Workbench\b/gi, ' ')
    .replace(/\bworkbench\b/gi, ' ');
  return !OTHER_SYS_ACTION.test(rest) && !mentionsTarget(rest);
}

function statTarget(segment) {
  const match = SYS_ACTION.exec(segment);
  return match ? match[0].trim() : '';
}

function pidTarget(segment, readProc) {
  if (!SUSPICIOUS.test(segment)) return '';
  for (const match of segment.matchAll(/\b(\d{2,})\b/g)) {
    const pid = Number(match[1]);
    if (pid >= 5099 && pid <= 5100) continue;
    const command = readProc(pid);
    if (command && TARGET.test(command)) return `${pid} (${command.slice(0, 120)})`;
  }
  return '';
}

function commandStage(segment) {
  let text = segment.trim();
  for (let index = 0; index < 8; index += 1) {
    const next = text.replace(PREFIX, '');
    if (next === text) break;
    text = next;
  }
  return text;
}

function innerShell(segment) {
  const text = commandStage(segment);
  const match = /^(?:bash|sh|zsh|dash)\s+(?:-[lc]+\s+)+(?:-c\s+)?(['"])([^]*)\1$/i.exec(text);
  return match ? match[2] : '';
}

function segmentRefusal(segment, readProc) {
  const inner = innerShell(segment);
  if (inner) return segmentRefusal(inner, readProc);
  const stage = commandStage(segment);
  if (!stage) return '';
  if (/^systemctl\b/i.test(stage)) {
    if (SYS_ACTION.test(stage) && !systemctlAllowed(stage) && mentionsTarget(stage)) {
      return statTarget(stage) || stage;
    }
    return '';
  }
  if (/^systemd-run\b/i.test(stage) && (mentionsTarget(stage) || CGROUP.test(stage))) return stage;
  if (CGROUP.test(stage)) return stage;
  if (MANUAL_START.test(stage)) return stage;
  if (BROAD_KILL.test(stage) && !KILL_EXISTS.test(stage)) return stage;
  if (KILL.test(stage) && !KILL_EXISTS.test(stage)) {
    if (FUSER_QUERY.test(stage)) return '';
    if (mentionsTarget(stage)) return stage;
    if (/`|\$\(/.test(stage)) return stage;
    return pidTarget(stage, readProc);
  }
  if (SUSPICIOUS.test(stage) && !KILL_EXISTS.test(stage)) return pidTarget(stage, readProc);
  return '';
}

/** Why a shell call attempts a workbench/harness restart workaround, or '' when allowed. */
export function restartGuardRefusal({ tool, input }, readProc = defaultReadProc) {
  const raw = commandText({ tool, input });
  if (!raw) return '';
  const command = commandLines(raw);
  if (!command) return '';
  for (const segment of command.split(/&&|\|\||[;|\n]/)) {
    const matched = segmentRefusal(segment.trim(), readProc);
    if (matched) return withMatch(REASON, matched);
  }
  return '';
}
