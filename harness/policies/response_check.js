/** Harness-agnostic policy: every turn gets one self-check reminder before the reply is written. */

export const REMINDER_TEXT =
  'Response self-check, before you reply: re-read your draft and cut everything not asked for; ' +
  'a table only when comparing. Fix any caveat you can yourself, including pre-existing or adjacent failures ' +
  'you encounter, instead of reporting it. Caveats stay only for what is blocked on user input. If a step is ' +
  'blocked by something ' +
  'only the user can change (permissions, elevation, login, API key, an occupied port), stop and ask ' +
  'them in this reply; do not retry or work around it. Check every load-bearing claim ' +
  'against evidence you actually ran or read this turn. When an existing deterministic check, ' +
  'guard or instruction fails or misses a repeat problem, record it in ' +
  '`FAILURES.md` in the private local overlay.';

/** One reminder per user turn: armed by a fresh prompt, delivered once, then silent until re-armed. */
export class ResponseCheck {
  constructor() {
    this.armed = false;
    this.delivered = false;
  }

  /** Arm the reminder for a fresh user prompt; an empty prompt changes nothing. */
  arm(userText) {
    if (String(userText ?? '').length > 0) {
      this.armed = true;
      this.delivered = false;
    }
  }

  /** The reminder text the first time it is asked for this turn, then ''. */
  reminder() {
    if (!this.armed || this.delivered) return '';
    this.delivered = true;
    return REMINDER_TEXT;
  }
}

/** A per-key reminder table; sessions stay independent, like the retrieval gates. */
export class ResponseChecks {
  constructor() {
    this.checks = new Map();
  }

  for(key) {
    let check = this.checks.get(key);
    if (!check) {
      check = new ResponseCheck();
      this.checks.set(key, check);
    }
    return check;
  }

  drop(key) {
    this.checks.delete(key);
  }
}
