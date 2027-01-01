/** Checks that raw deletion refusals name every matched rule and target. */

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { deleteGuardRefusal } from '../delete_guard.js';
import { POWERSHELL_TOOL } from '../../windows/tool_names.js';

test('raw deletion is refused with trash and temp alternatives', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  for (const command of [
    'Remove-Item docs/old.md',
    'rm -rf runs/temp/scratch/old',
    'cmd /c del C:\\AI\\notes\\old.md',
    ['power', 'shell -Command "Remove-Item docs/old.md"'].join(''),
    'Get-ChildItem x | Remove-Item',
    'python -c "import os; os.remove(\'x\')"',
    'python -c "import shutil; shutil.rmtree(\'x\')"',
    "node -e \"require('fs').rmSync('x')\"",
    "[System.IO.File]::Delete('x')",
    'git rm docs/old.md',
    'find . -name x -delete',
    'robocopy source target /MIR',
  ]) {
    const refusal = deleteGuardRefusal(shell(command));
    assert.match(refusal, /File deletion refused/);
    assert.match(refusal, /trash\/YYYY-MM-DD/);
    assert.match(refusal, /runs\/temp\/scratch/);
    assert.match(refusal, /state_cleanup/);
  }
  assert.match(
    deleteGuardRefusal({ tool: 'apply_patch', input: { content: '*** Delete File: docs/old.md\n' } }),
    /File deletion refused/,
  );
  for (const call of [
    shell('Move-Item docs/old.md trash/2026-12-25/old.md'),
    shell('New-Item runs/temp/scratch/tmp.json'),
    shell('python -m src.tools.maintenance.state_cleanup --temp'),
    shell('echo "rm docs/old.md"'),
    shell('git commit -m "remove old file"'),
    shell('git rm --cached docs/old.md'),
    { tool: 'write', input: { path: 'docs/TODO.md', content: 'rm something\n' } },
    { tool: 'read', input: { path: 'docs/TODO.md' } },
  ]) {
    assert.equal(deleteGuardRefusal(call), '', JSON.stringify(call));
  }
});

test('a delete refusal names every matched rule and excerpt', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  const single = deleteGuardRefusal(shell('Remove' + '-Item docs/old.md'));
  assert.match(single, /File deletion refused/);
  assert.match(single, /SHELL_DELETE/);
  assert.match(single, /Remove-Item docs\/old\.md/);
  const removeWord = 'r' + 'm';
  const delWord = 'de' + 'l';
  const multiple = deleteGuardRefusal(shell([`${removeWord} docs/a.md`, `${delWord} docs/b.md`].join('; ')));
  assert.match(multiple, /SHELL_DELETE/);
  assert.match(multiple, /docs\/a\.md/);
  assert.match(multiple, /docs\/b\.md/);
  const rdAssignment = 'r' + 'd';
  assert.equal(deleteGuardRefusal(shell(`${rdAssignment} = '/tmp/x'`)), '');
  const direct = deleteGuardRefusal({ tool: 'delete_file', input: { path: 'docs/old.md' } });
  assert.match(direct, /delete_file/);
  assert.match(direct, /docs\/old\.md/);
  const patch = deleteGuardRefusal({
    tool: 'apply_patch',
    input: { content: ['*** Delete File: docs/a.md', '*** Delete File: docs/b.md'].join('\n') },
  });
  assert.match(patch, /docs\/a\.md/);
  assert.match(patch, /docs\/b\.md/);
});
