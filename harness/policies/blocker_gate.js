/** Per-turn blocker latch: repeated blocks only the user can clear stop the tool loop until they answer. */

const DEFAULT_THRESHOLD = 3;
const MAX_SIGNATURES = 20;
const LATCH_TTL_MS = 10 * 60 * 1000;

const BLOCKER_PATTERNS = [
  {
    label: 'access denied',
    pattern:
      /\baccess is denied\b|\bpermission denied\b|\brequires elevation\b|\brun as administrator\b|\boperation not permitted\b/i,
  },
  {
    label: 'authentication missing',
    pattern:
      /\bapi key missing\b|\binvalid api key\b|\bauthentication failed\b|\bnot authenticated\b|\b401 unauthorized\b/i,
  },
  {
    label: 'resource occupied',
    pattern:
      /\baddress already in use\b|\bport .* is already in use\b|\bbeing used by another process\b|\bfile is locked\b/i,
  },
];

const LOOPBACK_STOP =
  'Blocker gate latched. Stop calling tools. Reply now and ask the user to fix the blocker; do not retry or work around it until the user answers.';

function clip(text) {
  const line = String(text ?? '')
    .replace(/\s+/g, ' ')
    .trim();
  return line.length > 120 ? `${line.slice(0, 117)}...` : line || 'blocker';
}

function commandText(input) {
  if (!input || typeof input !== 'object') return '';
  for (const key of ['command', 'cmd', 'file_path', 'path', 'url']) {
    if (typeof input[key] === 'string' && input[key]) return input[key];
  }
  return '';
}

function contentText(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) return content.map((item) => contentText(item)).join('\n');
  if (!content || typeof content !== 'object') return '';
  if (typeof content.text === 'string') return content.text;
  if (content.content !== undefined) return contentText(content.content);
  if (content.output !== undefined) return contentText(content.output);
  try {
    return JSON.stringify(content);
  } catch {
    return String(content);
  }
}

/** One session's blocker latch. `arm` runs on each fresh user prompt and clears the latch. */
export class BlockerGate {
  constructor({ threshold = DEFAULT_THRESHOLD, ttlMs = LATCH_TTL_MS } = {}) {
    if (!Number.isInteger(threshold) || threshold < 1) throw new RangeError('invalid blocker threshold');
    this.threshold = threshold;
    this.ttlMs = ttlMs;
    this.streak = 0;
    this.failures = new Map();
    this.latched = '';
    this.latchedAt = 0;
  }

  reset() {
    this.streak = 0;
    this.failures.clear();
    this.latched = '';
    this.latchedAt = 0;
  }

  latch(message) {
    this.latched = message;
    this.latchedAt = Date.now();
  }

  arm(userText) {
    if (String(userText ?? '').length > 0) this.reset();
  }

  observe(call, { isError = false, content = [] } = {}) {
    if (this.latched) return this.latched;
    const command = commandText(call?.input);
    const text = contentText(content);
    if (!text.trim()) return '';
    if (isError) {
      const matched = BLOCKER_PATTERNS.filter((item) => item.pattern.test(text)).map((item) => item.label);
      if (matched.length) {
        this.streak += 1;
        if (this.streak >= this.threshold) this.latch(`${matched.join('; ')} (${clip(command || text)})`);
        return this.latched;
      }
    } else {
      this.streak = 0;
      return '';
    }
    const signature = `${call?.tool ?? 'tool'}:${command}|${text.replace(/\s+/g, ' ').trim()}`;
    const count = (this.failures.get(signature) ?? 0) + 1;
    this.failures.set(signature, count);
    if (this.failures.size > MAX_SIGNATURES) {
      const oldest = this.failures.keys().next().value;
      this.failures.delete(oldest);
    }
    if (count >= this.threshold) this.latch(`same failure repeated (${clip(command || call?.tool || 'tool')})`);
    return this.latched;
  }

  refusal() {
    if (!this.latched) return '';
    if (this.ttlMs > 0 && Date.now() - this.latchedAt > this.ttlMs) this.reset();
    if (!this.latched) return '';
    return `${LOOPBACK_STOP} Blocker: ${this.latched}.`;
  }

  snapshot() {
    return {
      streak: this.streak,
      failures: [...this.failures],
      latched: this.latched,
      latchedAt: this.latchedAt,
    };
  }

  restore(state) {
    if (!state || typeof state !== 'object') return;
    if (Number.isInteger(state.streak) && state.streak >= 0) this.streak = state.streak;
    if (Array.isArray(state.failures)) {
      this.failures = new Map(state.failures.filter((item) => Array.isArray(item) && item.length === 2));
    }
    if (typeof state.latched === 'string') this.latched = state.latched;
    if (Number.isFinite(state.latchedAt)) this.latchedAt = state.latchedAt;
  }
}
