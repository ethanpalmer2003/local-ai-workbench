# Harness policies and adapters

Policies this workstation adds to an agent harness, kept beside the code they guard rather than in `state/`, which
the harness discards and the scan guard refuses to walk.

## Active harness

This host runs Pi, Oppi, Codex and FreeHand with the shared blockers. Command Code keeps earlier wiring without
updates here.

## Retired inventory

Retired models, harnesses and frameworks are named only in [RETIRED.md](../docs/RETIRED.md), with the reason each
was retired. Removed harnesses have no catalog entry, download spec, launcher, adapter, settings or state path here,
so `update_frameworks` neither checks nor updates them.
[COVERAGE.md](COVERAGE.md) lists each host's capabilities and the branches each adapter enforces,
[deferred.yaml](../src/config/shared/deferred.yaml) records what stays parked, and
`python -m src.tools.reporting.harness_coverage` regenerates it.

## Shared policies

[policies/](policies) holds the harness-agnostic decisions: [blocker_gate.js](policies/blocker_gate.js), [commit_chain.js](policies/commit_chain.js),
[deep_scan.js](policies/deep_scan.js), [delete_guard.js](policies/delete_guard.js), [destructive_git.js](policies/destructive_git.js),
[full_runs.js](policies/full_runs.js), [inline_python.js](policies/inline_python.js),
[job_wait.js](policies/job_wait.js), [launcher_scripts.js](policies/launcher_scripts.js),
[harness_smoke.js](policies/harness_smoke.js), [output_pipes.js](policies/output_pipes.js),
[probe_scripts.js](policies/probe_scripts.js), [response_check.js](policies/response_check.js),
[restart_guard.js](policies/restart_guard.js),
[retrieval_gate.js](policies/retrieval_gate.js), [third_party_write.js](policies/third_party_write.js) and
[use_bun.js](policies/use_bun.js).
[policies/support/tool_vocabulary.js](policies/support/tool_vocabulary.js) maps host tool names to the canonical
categories the policies read, and the other shared support modules live beside it. Each policy takes tool name and
input, reads no harness API, and returns a reason string or a boolean, so an adapter only translates that answer
into its host's denial. Behavior: [deep scan](../.agents/rules/DEEP-SCAN-GUARD.md),
[retrieval gate](../.agents/rules/AUTO-RAG.md), [launcher script](guard-launcher-scripts/DETAIL.md).

Locale bundles use one contract: `locale/en.json` supplies `meta.title`, `meta.description` and `meta.detail`.
a translation adds `de.json`, and `package.json` exports `./locale/*.json`. The linked rule or guard page describes
the behavior.

The smoke follows the periodic window in `src/tools/push_schedule.py`.

## Shared host guard and command-hook hosts

[guards/host_guard.js](guards/host_guard.js) runs the refusal chain, retrieval gate and response reminder for
active hosts and translates Pi/Oppi and Codex tool names into the shared vocabulary.
[guards/event_guard.mjs](guards/event_guard.mjs) bridges that guard to command hooks: each event reads stdin
JSON, restores per-session state from `--state-dir`, and prints the host's block or context response.

- Pi and Oppi load [project-guards.ts](../src/config/coding_agent/pi/extensions/project-guards.ts) as a
  Pi extension, so `tool_call`, `tool_result`, `input` and `context` events share one in-process guard.
- Codex receives generated hook files under its isolated state home: `$CODEX_HOME/hooks.json`.
  `src.launchers.coding_clients` writes that plus its provider config. Codex reviews and trusts
  the generated hooks once through `/hooks`. Pass `--dangerously-bypass-hook-trust` after `--` only for
  unattended automation.
- The command hook registers `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop`. A repeated user-fixable blocker latches the blocker gate: every tool is refused until the next user prompt and the reminder tells the agent to stop and ask. The retrieval
  gate is marked visible only when an index MCP server (graphify or qmd) is present.
- FreeHand's user-only `pre_bash` hook runs [guards/freehand_guard.mjs](guards/freehand_guard.mjs) before each
  bash command, returning the refusal chain's reason with a non-zero exit. The managed FreeHand checkout is
  patched by the launcher to add a `prompt` hook, and the same guard prints the response reminder as context
  for each user turn. The retrieval gate is not wired, and bash redirection into ignored trees is not seen by
  the write-tool-only third-party guard.

## Command Code adapter

[commandcode/guards](commandcode/guards/index.js) is a mod for the Command Code desktop app and CLI. It registers the
same policies through `transformInput`, `beforeToolCall`, `afterToolCall`, `onSessionStart` and `onStop`, and
renames Command Code's shell and file tools into the
vocabulary the policies read. The Windows tool-name bindings live in [windows/tool_names.js](windows/tool_names.js). On Linux the tool names follow the plain shell `PATH`. The registry only loads it when a settings file names it, so the machine's local
`.commandcode/settings.local.json` carries the path:

```jsonc
{ "mods": { "paths": ["<repo>/harness/commandcode/guards/index.js"] } }
```

The retrieval gate needs a visible index tool. The same graphify server is registered at local scope
(`~/.commandcode/projects/<slug>/mcp.json`), so its tools arrive as `mcp__graphify__*` and satisfy the gate.
`cmdc mods list` names the loaded mod and `cmdc mods inspect <path>` reports its hooks without running it.

## Checks

`bun test harness/policies/support/policies.test.js harness/policies/support/adapters.test.js harness/guards/imports.test.js`
runs the model-free policy, adapter and harness-import checks. It starts no harness, model or service. Shell calls to `node`, `npm` or `npx` are refused
unless prefixed with `BUN_FALLBACK_CONFIRMED=1` after trying Bun.

The end-to-end smoke is `python -m src.tools.harness_smoke` (`--hosts pi oppi codex freehand`
narrows it). It is schedule-gated by `src/tools/push_schedule.py`.

It launches each real host with a temporary config and a local scripted stub, then checks the guard refused the
stub's tool call. No model or network is used. The full run takes about a minute.

