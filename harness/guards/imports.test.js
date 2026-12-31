/** Deterministic import check: every relative import under harness resolves before a guard loads. */

import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import { harnessImportIssues, harnessLoadRefusal } from './freehand_guard.mjs';

const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');

test('every relative import under harness resolves', () => {
  assert.deepEqual(harnessImportIssues(WORKSPACE), []);
});

test('a missing harness import names the source and target and leaves only harness repairs open', () => {
  const root = mkdtempSync(join(tmpdir(), 'harness-imports-'));
  try {
    mkdirSync(join(root, 'harness', 'policies'), { recursive: true });
    writeFileSync(join(root, 'harness', 'policies', 'broken.js'), "import { x } from './missing.js';\n");
    assert.deepEqual(harnessImportIssues(root), [{ source: 'harness/policies/broken.js', target: './missing.js' }]);
    const refused = harnessLoadRefusal('git status', 'Cannot find module', root);
    assert.match(refused, /Harness policy import failed/);
    assert.match(refused, /broken\.js -> \.\/missing\.js/);
    const repair = 'repair harness/policies/broken.js';
    assert.equal(harnessLoadRefusal(repair, 'Cannot find module', root), '');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
