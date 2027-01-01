/** Harness-agnostic: manual review-gate runs belong to commit hooks, not agent shells. */

import { commandText } from './support/shell_command.js';

export const REVIEW_REFUSAL =
  'Manual review-gate run refused: src.review checks and the review gate are hook-only pre-commit work. ' +
  'Stage your paths and run `git commit`; the commit hook runs the scoped gate. The only allowed direct entry is ' +
  '`python -m src.review.audit.locate_files`. See .agents/rules/CHECKS.md.';

const REVIEW_MODULE = /-m\s+src\.review(?:\.[A-Za-z0-9_]+)*/gi;
const REVIEW_SCRIPT = /src[\\/]review[\\/](?:__main__\.py|checks[\\/])/i;

function isManualReview(command) {
  if (REVIEW_SCRIPT.test(command)) return true;
  for (const match of command.matchAll(REVIEW_MODULE)) {
    if (!match[0].toLowerCase().endsWith('.audit.locate_files')) return true;
  }
  return false;
}

export function reviewGateRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  return command && isManualReview(command) ? REVIEW_REFUSAL : '';
}
