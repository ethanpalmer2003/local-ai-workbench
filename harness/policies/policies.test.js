/** Checks the shared guard policies without a harness, a model or a service. */

import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { heavyLists, scanRefusal, unboundedScan } from './deep_scan.js';
import { commitChainRefusal } from './commit_chain.js';
import { deleteGuardRefusal } from './delete_guard.js';
import { destructiveGitRefusal } from './destructive_git.js';
import { fullRunRefusal } from './full_runs.js';
import { harnessSmokeRefusal } from './harness_smoke.js';
import { inlinePythonRefusal, selfWrittenComputeRefusal } from './inline_python.js';
import { jobWaitRefusal } from './job_wait.js';
import { adhocRun, adhocScript, launcherRefusal } from './launcher_scripts.js';
import { modelOpsRefusal } from './model_ops.js';
import { outputPipeRefusal } from './output_pipes.js';
import { firstRefusal } from './support/refusal_chain.js';
import { BOUNDED_REASON, LONG_MS, LONG_REASON, outsideScript, probeRefusal } from './probe_scripts.js';
import { DENY_REASON, RetrievalGate, RetrievalGates, STEER_TEXT } from './retrieval_gate.js';
import { REMINDER_TEXT, ResponseCheck, ResponseChecks } from './response_check.js';
import { reviewGateRefusal } from './review_gate.js';
import { BUN_REASON, useBunRefusal } from './use_bun.js';
import { thirdPartyWriteRefusal } from './third_party_write.js';
import { POWERSHELL_TOOL } from '../windows/tool_names.js';

// - a workspace spelled the way a checkout is portable: the policy reads its root from the caller, so a
//   fixture must not depend on this machine's own path
const WORKSPACE = 'D:/work/repo';
const IGNORED = { roots: ['data', 'frameworks', 'trash', '.commandcode'], trees: [] };
const HEAVY = {
  scan: [
    'data/huggingface',
    'data/windows',
    'frameworks/llm/llamacpp',
    'frameworks/comfyui',
    'graphify-out/cache',
    'runs/framework-state/strata/desktop',
    'trash',
  ],
  ignored: IGNORED,
};

test('manual model catalog edits and weight moves are refused', () => {
  assert.match(
    modelOpsRefusal({ tool: 'write', input: { file_path: 'scripts/config/models/catalog.json' } }),
    /model_admin/,
  );
  assert.match(modelOpsRefusal({ tool: 'edit', input: { file_path: 'scripts/config/models/ids.py' } }), /model_admin/);
  assert.equal(
    modelOpsRefusal({ tool: POWERSHELL_TOOL, input: { command: 'Move-Item data/x.gguf data/y.gguf' } }).startsWith(
      'Manual model edit',
    ),
    true,
  );
  assert.equal(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: { command: 'Remove-Item data/huggingface/models/x.gguf' },
    }).startsWith('Manual model edit'),
    true,
  );
  assert.equal(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: { command: 'python -m scripts.tools.maintenance.model_admin remove x --delete-only --purge --apply' },
    }),
    '',
  );
  assert.equal(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: { command: 'python -m scripts.tools.maintenance.rename_path --move a=b --apply --yes' },
    }),
    '',
  );
});

test('manual review-gate runs are refused while commit and locate_files pass', () => {
  for (const command of [
    'python -m scripts.review.checks.docs',
    'uv run --no-sync python -m scripts.review.checks.layout',
    'python -m scripts.review --local',
    'python scripts/review/checks/layout.py',
  ]) {
    assert.match(reviewGateRefusal({ tool: POWERSHELL_TOOL, input: { command } }), /Manual review-gate run refused/);
  }
  assert.equal(reviewGateRefusal({ tool: POWERSHELL_TOOL, input: { command: 'git commit -m "x"' } }), '');
  assert.equal(
    reviewGateRefusal({
      tool: POWERSHELL_TOOL,
      input: { command: 'python -m scripts.review.audit.locate_files --suffix .gguf' },
    }),
    '',
  );
});

test('foreign model downloads are refused, repo download tool passes', () => {
  assert.match(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: { command: 'curl.exe -L -o model.gguf https://huggingface.co/o/r/resolve/main/model.gguf' },
    }),
    /cli_download/,
  );
  assert.match(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: {
        command:
          'Invoke-WebRequest https://huggingface.co/o/r/resolve/main/model.safetensors -OutFile model.safetensors',
      },
    }),
    /cli_download/,
  );
  assert.match(
    modelOpsRefusal({ tool: POWERSHELL_TOOL, input: { command: 'hf download o/r model.gguf --local-dir data/x' } }),
    /cli_download/,
  );
  assert.equal(
    modelOpsRefusal({
      tool: POWERSHELL_TOOL,
      input: {
        command:
          '.venv\\Scripts\\python.exe -m scripts.download.models.cli_download --repo o/r --file model.gguf --local-dir data/videogen/unet --yes',
      },
    }),
    '',
  );
  assert.equal(
    modelOpsRefusal({ tool: POWERSHELL_TOOL, input: { command: 'curl.exe -sI https://example.com/page.html' } }),
    '',
  );
});

test('a recursive shell scan of a heavy tree is refused', () => {
  assert.equal(
    unboundedScan('Get-ChildItem D:\\work\\repo\\frameworks\\llm\\llamacpp -Recurse -Filter *.gguf', WORKSPACE, HEAVY),
    'it names frameworks/llm/llamacpp, a heavy scan tree',
  );
  const refusal = scanRefusal(
    { tool: POWERSHELL_TOOL, input: { command: 'Get-ChildItem frameworks/llm/llamacpp -Recurse' } },
    WORKSPACE,
    HEAVY,
  );
  assert.equal(refusal.startsWith('Scan of a local heavy tree'), true);
  assert.match(refusal, /it names frameworks\/llm\/llamacpp/);
  assert.match(refusal, /it names frameworks\/llm\/llamacpp, a heavy scan tree/);
  assert.match(refusal, /locate_files/);
  assert.match(refusal, /--help/);
  assert.match(refusal, /git grep/);
  assert.match(refusal, /read it directly/);
});

test('a refusal names the matched scan tree or repeating folder', () => {
  assert.equal(
    unboundedScan('Get-ChildItem runs/framework-state/strata/desktop/temp/template_unzip -Recurse', WORKSPACE, HEAVY),
    'it names runs/framework-state/strata/desktop/temp/template_unzip, inside the heavy scan tree runs/framework-state/strata/desktop',
  );
  assert.equal(
    unboundedScan('Get-ChildItem scripts\\.venv -Recurse', WORKSPACE, HEAVY),
    'it names scripts/.venv, whose folder .venv matches the heavy name .venv',
  );
  assert.equal(
    unboundedScan('Get-ChildItem .venv-3d -Recurse', WORKSPACE, HEAVY),
    'it names .venv-3d, whose folder .venv-3d matches the heavy name .venv',
  );
  assert.equal(
    unboundedScan('Get-ChildItem child/node_modules -Recurse', WORKSPACE, HEAVY),
    'it names child/node_modules, whose folder node_modules matches the heavy name node_modules',
  );
});

test('a recursive scan rooted above the heavy trees is refused', () => {
  assert.equal(
    unboundedScan('Get-ChildItem frameworks -Recurse', WORKSPACE, HEAVY),
    'it names frameworks, which contains the heavy scan trees frameworks/llm/llamacpp, frameworks/comfyui',
  );
  assert.equal(
    unboundedScan('Get-ChildItem graphify-out -Recurse', WORKSPACE, HEAVY),
    'it names graphify-out, which contains the heavy scan tree graphify-out/cache',
  );
  assert.equal(
    unboundedScan('Get-ChildItem D:\\work\\repo -Recurse', WORKSPACE, HEAVY),
    `it names D:/work/repo, which contains the heavy scan trees ${HEAVY.scan.join(', ')}`,
  );
  assert.equal(unboundedScan('Get-ChildItem scripts -Recurse', WORKSPACE, HEAVY), '');
});

test('a recursive flag with no root starts at the workspace root', () => {
  const reason = `it names no folder, so it starts at the workspace root, which contains the heavy scan trees ${HEAVY.scan.join(', ')}`;
  assert.equal(unboundedScan('Get-ChildItem -Recurse', WORKSPACE, HEAVY), reason);
  assert.equal(unboundedScan('Get-ChildItem -Recurse -Filter *.gguf', WORKSPACE, HEAVY), reason);
});

test('a refusal above heavy trees recommends a listing that excludes them', () => {
  const refusal = scanRefusal(
    { tool: POWERSHELL_TOOL, input: { command: 'Get-ChildItem frameworks -Recurse' } },
    WORKSPACE,
    HEAVY,
  );
  assert.equal(
    refusal.includes("rg --files frameworks -g '!**/frameworks/llm/llamacpp/**' -g '!**/frameworks/comfyui/**'"),
    true,
  );
  const rootRefusal = scanRefusal(
    { tool: POWERSHELL_TOOL, input: { command: 'Get-ChildItem -Recurse' } },
    WORKSPACE,
    HEAVY,
  );
  const rootGlobs = HEAVY.scan.map((tree) => `-g '!**/${tree}/**'`).join(' ');
  assert.equal(rootRefusal.includes(`rg --files . ${rootGlobs}`), true);
  const inside = scanRefusal(
    { tool: POWERSHELL_TOOL, input: { command: 'Get-ChildItem frameworks/llm/llamacpp -Recurse' } },
    WORKSPACE,
    HEAVY,
  );
  assert.equal(inside.includes('rg --files'), false);
  const search = scanRefusal({ tool: 'glob', input: { path: 'data' } }, WORKSPACE, HEAVY);
  assert.equal(search.includes('rg --files'), false);
});

test('bounded sibling folders and source listings pass', () => {
  assert.equal(unboundedScan('Get-ChildItem frameworks\\llm\\avalon -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem data\\benchmarks -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem runs\\tests -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem graphify-out\\wiki -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem harness\\overlay -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem .commandcode -Recurse', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem data\\models -Filter *.gguf', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Select-String -Path docs.md -Pattern "-Recurse"', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('Get-ChildItem "D:\\work\\repo\\docs" -Recurse', WORKSPACE, HEAVY), '');
});

test('a grep-family recursive short flag is refused', () => {
  const root = `it names no folder, so it starts at the workspace root, which contains the heavy scan trees ${HEAVY.scan.join(', ')}`;
  assert.equal(
    unboundedScan('grep -rli qwen .', WORKSPACE, HEAVY),
    `it names ., which contains the heavy scan trees ${HEAVY.scan.join(', ')}`,
  );
  assert.equal(
    unboundedScan('grep -rIil --exclude-dir=.venv -e qwen notes data', WORKSPACE, HEAVY),
    'it names data, which contains the heavy scan trees data/huggingface, data/windows',
  );
  assert.equal(
    unboundedScan('grep -rn qwen frameworks/llm/llamacpp', WORKSPACE, HEAVY),
    'it names frameworks/llm/llamacpp, a heavy scan tree',
  );
  assert.equal(
    unboundedScan('grep -R qwen frameworks', WORKSPACE, HEAVY),
    'it names frameworks, which contains the heavy scan trees frameworks/llm/llamacpp, frameworks/comfyui',
  );
  assert.equal(
    unboundedScan('grep --dereference-recursive qwen data', WORKSPACE, HEAVY),
    'it names data, which contains the heavy scan trees data/huggingface, data/windows',
  );
  assert.equal(
    unboundedScan('findstr /s qwen data', WORKSPACE, HEAVY),
    'it names data, which contains the heavy scan trees data/huggingface, data/windows',
  );
  assert.equal(unboundedScan('grep -r qwen', WORKSPACE, HEAVY), root);
  assert.equal(unboundedScan('findstr /s qwen', WORKSPACE, HEAVY), root);
});

test('a grep-family recursion with a bounded root passes', () => {
  assert.equal(unboundedScan('grep -r qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('grep -rli qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('grep -r -e qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('grep -e qwen -rn notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('grep -n qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('findstr /s qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('echo "grep -rli qwen ."', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('cd D:/work/repo && grep -rn qwen scripts', WORKSPACE, HEAVY), '');
  assert.equal(unboundedScan('cd D:/work/repo; grep -rn qwen notes', WORKSPACE, HEAVY), '');
  assert.equal(
    unboundedScan('cd D:/work/repo && grep -rn qwen data', WORKSPACE, HEAVY),
    'it names data, which contains the heavy scan trees data/huggingface, data/windows',
  );
  assert.equal(
    unboundedScan('cd frameworks/llm/llamacpp && grep -rn qwen scripts', WORKSPACE, HEAVY),
    'it names frameworks/llm/llamacpp, a heavy scan tree',
  );
});

test('a search tool naming a heavy tree or its ancestor is refused', () => {
  assert.notEqual(scanRefusal({ tool: 'glob', input: { path: 'data' } }, WORKSPACE, HEAVY), '');
  assert.notEqual(
    scanRefusal({ tool: 'grep', input: { path: 'D:/work/repo/frameworks/llm/llamacpp' } }, WORKSPACE, HEAVY),
    '',
  );
  assert.notEqual(scanRefusal({ tool: 'glob', input: { path: 'frameworks/llm' } }, WORKSPACE, HEAVY), '');
  assert.equal(scanRefusal({ tool: 'glob', input: { path: 'scripts' } }, WORKSPACE, HEAVY), '');
  assert.equal(scanRefusal({ tool: 'glob', input: { path: 'data/benchmarks' } }, WORKSPACE, HEAVY), '');
  assert.equal(scanRefusal({ tool: 'read', input: { path: 'data' } }, WORKSPACE, HEAVY), '');
});

test('measured heavy scan trees and ignored write trees stay separate', () => {
  const workspace = fileURLToPath(new URL('../..', import.meta.url));
  const heavy = heavyLists(workspace);
  assert.equal(heavy.scan.includes('frameworks/llm/llamacpp'), true);
  assert.equal(heavy.scan.includes('data/huggingface'), true);
  assert.equal(heavy.scan.includes('.commandcode'), false);
  assert.equal(heavy.scan.includes('scripts/config/strata/.strata-mcp'), false);
  assert.equal(heavy.ignored.roots.includes('frameworks'), true);
  assert.equal(heavy.ignored.roots.includes('.commandcode'), true);
});

test('an ad-hoc stack script outside scripts/ is refused, one under scripts/ is allowed', () => {
  const body = 'from scripts.launchers.koboldcpp import launch_module';
  const scratch =
    'from scripts.launchers.runtime import gpu_selection\nsubprocess.Popen(cmd, env=gpu_selection.resolve_env({}))';
  assert.equal(adhocScript(WORKSPACE, 'D:/scratch/start.py', body), true);
  assert.equal(adhocScript(WORKSPACE, 'runs/temp/scratch/start.py', body), true);
  assert.equal(adhocScript(WORKSPACE, 'runs/temp/scratch/probe.py', scratch), true);
  assert.equal(adhocScript(WORKSPACE, 'D:/work/repo/scripts/tests/probe.py', body), false);
  assert.equal(adhocScript(WORKSPACE, 'D:/scratch/start.txt', body), false);
  assert.notEqual(
    launcherRefusal({ tool: 'write', input: { path: 'D:/scratch/start.py', content: body } }, WORKSPACE),
    '',
  );
  assert.notEqual(
    launcherRefusal({ tool: 'write', input: { path: 'runs/temp/scratch/probe.py', content: scratch } }, WORKSPACE),
    '',
  );
});

test('running such a file outside scripts/ is refused', () => {
  const readFile = (path) =>
    path.endsWith('start.py') || path.endsWith('probe.py') ? 'import gpu_selection.resolve_env' : '';
  assert.equal(adhocRun(WORKSPACE, 'python D:/scratch/start.py', readFile), 'D:/scratch/start.py');
  assert.equal(adhocRun(WORKSPACE, 'python runs/temp/scratch/probe.py', readFile), 'runs/temp/scratch/probe.py');
  assert.equal(adhocRun(WORKSPACE, 'python scripts/tests/probe.py', readFile), '');
  assert.equal(
    adhocRun(WORKSPACE, 'python D:/scratch/plain.py', () => 'print(1)'),
    '',
  );
});

test('full gate and suite commands are refused, single checks allowed', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.notEqual(fullRunRefusal(shell('python -m scripts.review --all')), '');
  assert.notEqual(fullRunRefusal(shell('python -m scripts.tests.run --all')), '');
  assert.notEqual(fullRunRefusal(shell('python -m scripts.tests.validate')), '');
  assert.notEqual(fullRunRefusal(shell('scripts/review/windows/check_repo.bat')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.checks.layout')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.checks.docs notes/TODO.md')), '');
  assert.notEqual(fullRunRefusal(shell('uv run --no-sync basedpyright --level error scripts/x.py')), '');
  assert.notEqual(fullRunRefusal(shell('basedpyright --level error')), '');
  assert.notEqual(fullRunRefusal(shell('python -m basedpyright scripts/x.py')), '');
  assert.equal(fullRunRefusal(shell('git grep basedpyright scripts')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.audit.package_markers')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.audit.package_audit')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.output_lines')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.registries.hardcoded_paths')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.checks.a_future_check')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.tools.one_way')), '');
  assert.equal(fullRunRefusal(shell('python -m scripts.review.registries.gate_times')), '');
  assert.match(fullRunRefusal(shell('python -m scripts.review --all')), /pre-commit/);
  assert.match(fullRunRefusal(shell('python -m scripts.review --all')), /push_schedule\.py/);
  assert.equal(fullRunRefusal(shell('python -m scripts.review.checks.docs --words')), '');
  assert.notEqual(fullRunRefusal(shell('python -m pytest scripts/tests/cases/review')), '');
  assert.notEqual(fullRunRefusal(shell('pytest -q')), '');
  assert.notEqual(
    fullRunRefusal(shell('pytest scripts/tests/cases/review/test_a.py scripts/tests/cases/review/test_b.py -q')),
    '',
  );
  assert.notEqual(fullRunRefusal(shell('python -m unittest discover -s scripts/tests')), '');
  assert.equal(fullRunRefusal(shell('pytest scripts/tests/cases/review/test_output_lines.py -q')), '');
  assert.equal(
    fullRunRefusal(shell('pytest scripts/tests/cases/review/test_output_lines.py::OutputLines::test_x -q')),
    '',
  );
  assert.equal(fullRunRefusal(shell('pytest scripts/tests/cases/review/test_output_lines.py -k untagged -q')), '');
  assert.equal(fullRunRefusal(shell('pytest --version')), '');
  assert.equal(
    fullRunRefusal(shell('python -m pytest scripts/tests/cases/review/test_output_lines.py -q 2>&1 | tail -8')),
    '',
  );
  assert.equal(
    fullRunRefusal(shell('pytest scripts/tests/cases/review/test_output_lines.py > runs/temp/out.txt 2>&1')),
    '',
  );
  assert.notEqual(
    fullRunRefusal(shell('pytest scripts/tests/cases/review/test_a.py > out.txt scripts/tests/cases/review/test_b.py')),
    '',
  );
  assert.equal(fullRunRefusal(shell('git add -A && git commit -m "raw pytest breadth, unittest discover"')), '');
  assert.equal(fullRunRefusal({ tool: 'read', input: { path: 'notes/TODO.md' } }), '');
  assert.notEqual(destructiveGitRefusal({ tool: 'shell_command', input: { command: 'git reset --hard HEAD' } }), '');
  assert.notEqual(
    outputPipeRefusal({ tool: 'shell_command', input: { command: 'pytest | Select-Object -Last 5' } }),
    '',
  );
});

test('a temp script importing a hook-only check is refused at write and at run', () => {
  const write = {
    tool: 'write',
    input: { path: 'runs/temp/scratch/verify_x.py', content: 'from scripts.review import commit_privacy\n' },
  };
  assert.notEqual(fullRunRefusal(write), '');
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  const read = () => 'from scripts.review import commit_privacy\n';
  assert.notEqual(fullRunRefusal(shell('python runs/temp/scratch/verify_x.py'), 'C:/AI', read), '');
  const repoWrite = {
    tool: 'write',
    input: { path: 'scripts/tests/cases/review/test_x.py', content: 'from scripts.review import commit_privacy\n' },
  };
  assert.equal(fullRunRefusal(repoWrite), '');
});

// - entry_points.ALL is the one census of runnable modules and its test keeps it complete
//   against source, so this ties the refusal pattern to it instead of restating its names
test('every census module can run by itself except the full gate', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  const census = readFileSync(new URL('../../scripts/review/registries/entry_points.py', import.meta.url), 'utf8');
  const entries = [...census.matchAll(/"(scripts\.review[^"]*)": "(\w+)"/g)];
  assert.notEqual(entries.length, 0);
  for (const [, module] of entries) {
    const refusal = fullRunRefusal(shell(`python -m ${module}`));
    if (module === 'scripts.review') assert.notEqual(refusal, '', module);
    else assert.equal(refusal, '', module);
  }
});

test('the shared chain returns the first refusal a call earns', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.match(firstRefusal(shell('git commit -m x; git push'), WORKSPACE, HEAVY), /commit chained/);
  assert.match(firstRefusal(shell('Remove-Item notes/TODO.md'), WORKSPACE, HEAVY), /File deletion refused/);
  assert.equal(firstRefusal(shell('git status'), WORKSPACE, HEAVY), '');
  assert.match(
    firstRefusal({ tool: 'write', input: { path: 'frameworks/llama/source/x.cpp' } }, WORKSPACE, HEAVY),
    /Ignored third-party tree write/,
  );
});

test('writes to ignored third-party trees are refused except owned local scratch and data overlay', () => {
  const owned = {
    roots: ['data', 'frameworks', 'trash', 'runs', '.venv', '.commandcode'],
    trees: [],
  };
  const write = (path) => ({ tool: 'write', input: { path } });
  for (const path of [
    'frameworks/llama/source/x.cpp',
    'D:/work/repo/frameworks/llama/source/x.cpp',
    'data/models/x.gguf',
    '.venv/Lib/site-packages/x.py',
    'scripts/__pycache__/x.pyc',
    '.commandcode/settings.local.json',
  ]) {
    assert.notEqual(thirdPartyWriteRefusal(write(path), WORKSPACE, owned), '', path);
    assert.notEqual(thirdPartyWriteRefusal({ tool: 'edit', input: { file_path: path } }, WORKSPACE, owned), '', path);
  }
  for (const path of [
    'scripts/launchers/shared/launch_util.py',
    'scripts/download/frameworks/catalog.py',
    'runs/temp/scratch/probe.py',
    'D:/work/repo/runs/temp/scratch/probe.py',
    'data/local_overlay/settings.yaml',
  ]) {
    assert.equal(thirdPartyWriteRefusal(write(path), WORKSPACE, owned), '', path);
  }
  assert.equal(thirdPartyWriteRefusal({ tool: 'read', input: { path: 'frameworks/x' } }, WORKSPACE, owned), '');
});

test('inline Python carrying a newline is refused, a short one-liner is not', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.notEqual(inlinePythonRefusal(shell('python -c "\nimport ast\nprint(1)\n"')), '');
  assert.notEqual(inlinePythonRefusal(shell("python -c 'for row in rows:\n    print(row)'")), '');
  assert.equal(inlinePythonRefusal(shell('python -c "print(1)"')), '');
  assert.equal(inlinePythonRefusal(shell('python -m scripts.review.checks.layout')), '');
  assert.equal(inlinePythonRefusal({ tool: 'read', input: { path: 'notes/TODO.md' } }), '');
});

test('a self-written search over the parsed tree is refused', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  // - the exact shape that cost a long run: ast.parse, ast.walk, and itertools.combinations over the results
  const search =
    'python -c "import ast, itertools; tree = ast.parse(text); ' +
    'for combo in itertools.combinations(kinds, 4): pass"';
  assert.notEqual(selfWrittenComputeRefusal(shell(search)), '');
  assert.equal(selfWrittenComputeRefusal(shell('python -c "print(1)"')), '');
  assert.equal(selfWrittenComputeRefusal({ tool: 'write', input: { path: 'notes/TODO.md' } }), '');
});

test('a destructive git command is refused, and a read-only one is not', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.notEqual(destructiveGitRefusal(shell('git checkout -- notes/TODO.md')), '');
  assert.notEqual(destructiveGitRefusal(shell('git restore src/a.py')), '');
  assert.notEqual(destructiveGitRefusal(shell('git reset --hard HEAD~1')), '');
  assert.notEqual(destructiveGitRefusal(shell('git clean -fd')), '');
  assert.equal(destructiveGitRefusal(shell('git checkout -b feature')), '');
  assert.equal(destructiveGitRefusal(shell('git status --short')), '');
  assert.equal(destructiveGitRefusal(shell('git log --oneline -1')), '');
  assert.equal(destructiveGitRefusal({ tool: 'read', input: { path: 'notes/TODO.md' } }), '');
});

test('raw deletion is refused with trash and temp alternatives', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  for (const command of [
    'Remove-Item notes/old.md',
    'rm -rf runs/temp/scratch/old',
    'cmd /c del C:\\AI\\notes\\old.md',
    ['power', 'shell -Command "Remove-Item notes/old.md"'].join(''),
    'Get-ChildItem x | Remove-Item',
    'python -c "import os; os.remove(\'x\')"',
    'python -c "import shutil; shutil.rmtree(\'x\')"',
    "node -e \"require('fs').rmSync('x')\"",
    "[System.IO.File]::Delete('x')",
    'git rm notes/old.md',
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
    deleteGuardRefusal({ tool: 'apply_patch', input: { content: '*** Delete File: notes/old.md\n' } }),
    /File deletion refused/,
  );
  for (const call of [
    shell('Move-Item notes/old.md trash/2026-12-25/old.md'),
    shell('New-Item runs/temp/scratch/tmp.json'),
    shell('python -m scripts.tools.maintenance.state_cleanup --temp'),
    shell('echo "rm notes/old.md"'),
    shell('git commit -m "remove old file"'),
    shell('git rm --cached notes/old.md'),
    { tool: 'write', input: { path: 'notes/TODO.md', content: 'rm something\n' } },
    { tool: 'read', input: { path: 'notes/TODO.md' } },
  ]) {
    assert.equal(deleteGuardRefusal(call), '', JSON.stringify(call));
  }
});

test('a commit runs alone: work chained around it is refused', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.notEqual(commitChainRefusal(shell('git commit -m msg; git log -1')), '');
  assert.notEqual(commitChainRefusal(shell('git commit -m msg | Tee-Object log')), '');
  assert.notEqual(commitChainRefusal(shell('git commit -m msg || true')), '');
  assert.notEqual(commitChainRefusal(shell('git commit -m msg && git log -1')), '');
  assert.notEqual(commitChainRefusal(shell('ruff check x; git add -A && git commit -m msg')), '');
  assert.notEqual(commitChainRefusal(shell('pytest -q; git commit -m msg')), '');
  assert.equal(commitChainRefusal(shell("git commit -m 'fix; thing'")), '');
  assert.equal(commitChainRefusal(shell('git commit -m msg')), '');
  assert.equal(commitChainRefusal(shell('git add -A && git commit -m msg')), '');
  assert.equal(commitChainRefusal({ tool: 'read', input: { path: 'notes/TODO.md' } }), '');
});

test('a blocking job wait is refused, reading a finished job is not', () => {
  const shell = (command) => ({ tool: POWERSHELL_TOOL, input: { command } });
  assert.notEqual(jobWaitRefusal(shell('Wait-Job -Id $job')), '');
  assert.notEqual(jobWaitRefusal(shell('Receive-Job -Id $job -Wait -AutoRemoveJob')), '');
  assert.equal(jobWaitRefusal(shell('Receive-Job -Id $job')), '');
  assert.equal(jobWaitRefusal(shell('Get-Job')), '');
  assert.equal(jobWaitRefusal({ tool: 'read', input: { path: 'notes/TODO.md' } }), '');
});

test('a probe script outside the repository is refused, one inside is allowed', () => {
  const shell = (command, extra = {}) => ({ tool: 'shell', input: { command, ...extra } });
  assert.equal(outsideScript(WORKSPACE, 'D:/scratch/probe.py'), true);
  assert.equal(outsideScript(WORKSPACE, 'D:/work/repo/runs/temp/scratch/probe.py'), false);
  assert.notEqual(
    probeRefusal({ tool: 'write', input: { path: 'D:/scratch/probe.py', content: 'print(1)' } }, WORKSPACE),
    '',
  );
  assert.notEqual(probeRefusal(shell('python D:/scratch/probe.py --budget 270'), WORKSPACE), '');
  assert.equal(probeRefusal(shell('python -m scripts.benchmarks.inference_engines.loom_probe'), WORKSPACE), '');
});

test('a foreground command past the wall-clock limit needs a repository runner', () => {
  const shell = (command, timeout) => ({ tool: 'shell', input: { command, timeout } });
  assert.equal(LONG_REASON.includes(`${LONG_MS / 60_000} minute`), true);
  assert.notEqual(probeRefusal(shell('python scripts/probe.py', LONG_MS + 1), WORKSPACE), '');
  assert.equal(
    probeRefusal(shell('python -m scripts.benchmarks.inference_engines.loom_probe', LONG_MS + 1), WORKSPACE),
    '',
  );
  assert.equal(probeRefusal(shell('bat/windows/build_frameworks.bat --build', LONG_MS + 1), WORKSPACE), '');
  assert.equal(probeRefusal(shell('python -m pytest scripts/tests/cases/review', LONG_MS + 1), WORKSPACE), '');
  assert.equal(probeRefusal(shell('git commit -m message', LONG_MS + 1), WORKSPACE), '');
  assert.equal(
    probeRefusal(
      { tool: 'shell', input: { command: 'python scripts/probe.py', timeout: LONG_MS, background: true } },
      WORKSPACE,
    ),
    '',
  );
});

test('a scratch script run directly is refused foreground or background, the bounded runner passes', () => {
  const shell = (command, extra = {}) => ({ tool: 'shell', input: { command, timeout: 110_000, ...extra } });
  assert.match(BOUNDED_REASON, /probe_runner/);
  assert.notEqual(probeRefusal(shell('uv run --no-sync python runs/temp/scratch/split_runs.py'), WORKSPACE), '');
  assert.notEqual(probeRefusal(shell('python runs/temp/scratch/split_runs.py', { background: true }), WORKSPACE), '');
  assert.notEqual(probeRefusal(shell('python runs\\temp\\scratch\\split_runs.py'), WORKSPACE), '');
  assert.equal(
    probeRefusal(
      shell(
        'uv run --no-sync python -m scripts.tools.probe_runner --script runs/temp/scratch/split_runs.py --deadline 90',
        { background: true },
      ),
      WORKSPACE,
    ),
    '',
  );
  assert.equal(probeRefusal(shell('python scripts/tools/probe_runner.py --help'), WORKSPACE), '');
  assert.equal(probeRefusal({ tool: 'read', input: { path: 'runs/temp/scratch/split_runs.py' } }, WORKSPACE), '');
});

test('a code question arms the gate for searches and an index lookup disarms it', () => {
  const gate = new RetrievalGate();
  gate.arm('where is the caller of launch_module');
  assert.equal(gate.blocked('read', {}), false);
  assert.equal(gate.blocked('read_file', {}), false);
  assert.equal(gate.blocked('read_many_files', {}), false);
  assert.equal(gate.blocked('glob', {}), true);
  assert.equal(gate.blocked('grep', {}), true);
  assert.equal(gate.blocked('write', {}), false);
  assert.equal(gate.blocked('edit', {}), false);
  assert.equal(gate.blocked('shell', {}), false);
  assert.equal(gate.blocked('cbm_search', {}), false);
  gate.satisfy('cbm_search', {}, { isError: false, content: ['hit'] });
  assert.equal(gate.blocked('glob', {}), false);
});

test('qmd and graphify MCP tools satisfy the code index gate', () => {
  for (const name of ['mcp__qmd__search', 'qmd_search', 'mcp__graphify__query_graph']) {
    const gate = new RetrievalGate();
    gate.arm('where is the caller of launch_module');
    assert.equal(gate.blocked('glob', {}), true);
    gate.satisfy(name, {}, { isError: false, content: ['hit'] });
    assert.equal(gate.blocked('glob', {}), false, name);
  }
});

test('web search is never gated and does not satisfy the code index gate', () => {
  const gate = new RetrievalGate();
  gate.arm('where is the caller of launch_module');
  for (const name of [
    'web_search_exa',
    'web_search',
    'websearch',
    'search_web',
    'internet_search',
    'mcp__exa__web_search_exa',
    'brave_search',
    'tavily_search',
    'get_search_content',
  ]) {
    assert.equal(gate.isWebSearch(name), true, name);
    assert.equal(gate.gated(name), false, name);
    assert.equal(gate.blocked(name, {}), false, name);
    assert.equal(gate.isRetrieval(name, {}), false, name);
  }
  assert.equal(gate.blocked('glob', {}), true);
});

test('a failed lookup does not disarm the gate and seeks stay capped', () => {
  const gate = new RetrievalGate({ maxSteers: 2 });
  gate.arm('explain the architecture of the launcher');
  gate.satisfy('cbm_search', {}, { isError: true, content: ['error'] });
  assert.equal(gate.blocked('glob', {}), true);
  assert.equal(gate.steerText(), STEER_TEXT);
  assert.equal(gate.steerText(), STEER_TEXT);
  assert.equal(gate.steerText(), '');
  assert.equal(gate.steers, 2);
});

test('plain discussion, an allow entry and a new prompt reset the gate', () => {
  const gate = new RetrievalGate({ allow: ['cbm_search'] });
  gate.arm('hello there');
  assert.equal(gate.blocked('glob', {}), false);
  gate.arm('find the bug in this file');
  assert.equal(gate.isRetrieval('cbm_search', {}), false);
  assert.equal(gate.blocked('cbm_search', {}), false);
  gate.arm('hello again');
  assert.equal(gate.blocked('glob', {}), false);
});

test('the denial names the index tools and the steers share one state', () => {
  const gates = new RetrievalGates({ maxSteers: 1 });
  gates.for('a').arm('where is the caller');
  assert.equal(gates.for('a'), gates.for('a'));
  assert.equal(gates.for('a').blocked('glob', {}), true);
  assert.equal(DENY_REASON.includes('cbm_search'), true);
  assert.equal(gates.for('b').blocked('glob', {}), false);
});

test('an invalid steer cap is rejected', () => {
  assert.throws(() => new RetrievalGate({ maxSteers: -1 }), /invalid maxSteers/);
  assert.throws(() => new RetrievalGate({ maxSteers: 1.5 }), /invalid maxSteers/);
});

test('the response self-check reminder arrives once per turn', () => {
  const check = new ResponseCheck();
  assert.match(REMINDER_TEXT, /Fix any caveat you can yourself/);
  assert.match(REMINDER_TEXT, /pre-existing or adjacent failures/);
  assert.match(REMINDER_TEXT, /FAILURES\.md` in the private local overlay/);
  assert.equal(check.reminder(), '');
  check.arm('hello there');
  assert.equal(check.reminder(), REMINDER_TEXT);
  assert.equal(check.reminder(), '');
  check.arm('again please');
  assert.equal(check.reminder(), REMINDER_TEXT);
  check.arm('');
  assert.equal(check.reminder(), '');
});

test('response self-checks stay per session', () => {
  const checks = new ResponseChecks();
  checks.for('a').arm('hello there');
  assert.equal(checks.for('a').reminder(), REMINDER_TEXT);
  assert.equal(checks.for('b').reminder(), '');
  checks.drop('a');
  assert.equal(checks.for('a').reminder(), '');
});

test('a long run piped into a tail is refused, a short one is fine', () => {
  const hidden = { tool: POWERSHELL_TOOL, input: { command: 'graphify label D:/work/repo | Select-Object -Last 20' } };
  assert.match(outputPipeRefusal(hidden), /Progress-hiding pipe/);
  const benchmark = {
    tool: 'bash',
    input: { command: 'python -m scripts.benchmarks.llamacpp.x --dry-run | Select-Object -Last 5' },
  };
  assert.match(outputPipeRefusal(benchmark), /Progress-hiding pipe/);
  const shortRun = { tool: POWERSHELL_TOOL, input: { command: 'git log --oneline -3 | Select-Object -Last 2' } };
  assert.equal(outputPipeRefusal(shortRun), '');
  const logged = {
    tool: POWERSHELL_TOOL,
    input: { command: 'graphify label D:/work/repo *> runs/temp/scratch/label.log' },
  };
  assert.equal(outputPipeRefusal(logged), '');
});

test('Node and npm commands are refused until Bun is tried and confirmed', () => {
  const shell = (command) => ({ tool: 'shell', input: { command } });
  for (const command of [
    'node --version',
    'npm install something',
    'npx tsc',
    '"C:/Tools/node js/node.exe" app.js',
    'cd repo && npm test',
    'cmd /c node --version',
    'env FOO=1 node app.js',
  ]) {
    assert.equal(useBunRefusal(shell(command)), BUN_REASON);
  }
  assert.equal(useBunRefusal(shell('bun --version')), '');
  assert.equal(useBunRefusal(shell('bunx tsc --noEmit')), '');
  assert.equal(useBunRefusal(shell('BUN_FALLBACK_CONFIRMED=1 node --version')), '');
  assert.equal(useBunRefusal(shell('echo node')), '');
  assert.equal(useBunRefusal(shell("git grep -n 'node --test\\|npm install' -- scripts")), '');
  assert.equal(useBunRefusal(shell('echo "npm install is blocked"')), '');
  assert.equal(useBunRefusal(shell('python - <<"PY"\nnode --version\nPY')), '');
});

test('the harness smoke is schedule-gated after a recent run', () => {
  const root = mkdtempSync(join(tmpdir(), 'harness-smoke-policy-'));
  const shared = join(root, 'runs', 'shared-state', 'shared');
  try {
    mkdirSync(shared, { recursive: true });
    const state = join(shared, 'harness-smoke.json');
    const fullRun = join(shared, 'full-run.json');
    const shell = (command) => ({ tool: 'shell', input: { command } });
    const smoke = shell('python -m scripts.tools.harness_smoke');
    assert.equal(harnessSmokeRefusal(smoke, root, 100_000), '');
    writeFileSync(state, JSON.stringify({ last_run_at: 100_000, last_run_pushes: 0 }));
    writeFileSync(fullRun, JSON.stringify({ total_pushes: 0 }));
    assert.match(harnessSmokeRefusal(smoke, root, 100_001), /schedule-gated/);
    assert.match(harnessSmokeRefusal(shell('python scripts/tools/harness_smoke.py'), root, 100_001), /schedule-gated/);
    assert.equal(harnessSmokeRefusal(shell('python -m scripts.tools.harness_coverage'), root, 100_001), '');
    assert.equal(harnessSmokeRefusal(smoke, root, 100_000 + 24 * 60 * 60), '');
    writeFileSync(fullRun, JSON.stringify({ total_pushes: 20 }));
    assert.equal(harnessSmokeRefusal(smoke, root, 100_002), '');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
