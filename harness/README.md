# Harness overlay

Policies this workstation adds to an agent harness, kept beside the code they guard rather than in `state/`, which
the harness discards and the scan guard refuses to walk.

## Active harness

This host runs OpenCode, Pi, Oppi, Goose, Codex and FreeHand with the shared blockers. OpenChamber is removed.
Command Code and dsh are kept from earlier wiring without updates here.
[COVERAGE.md](COVERAGE.md) lists each host's capabilities and the branches each adapter enforces,
[deferred.yaml](../scripts/config/shared/deferred.yaml) records what stays parked, and
`python -m scripts.tools.reporting.harness_coverage` regenerates it.

## Shared policies

[policies/](policies) holds the harness-agnostic decisions: [commit_chain.js](policies/commit_chain.js),
[deep_scan.js](policies/deep_scan.js), [delete_guard.js](policies/delete_guard.js), [destructive_git.js](policies/destructive_git.js),
[full_runs.js](policies/full_runs.js), [inline_python.js](policies/inline_python.js),
[job_wait.js](policies/job_wait.js), [launcher_scripts.js](policies/launcher_scripts.js),
[harness_smoke.js](policies/harness_smoke.js), [output_pipes.js](policies/output_pipes.js),
[probe_scripts.js](policies/probe_scripts.js), [response_check.js](policies/response_check.js),
[retrieval_gate.js](policies/retrieval_gate.js), [third_party_write.js](policies/third_party_write.js) and
[use_bun.js](policies/use_bun.js).
[policies/support/tool_vocabulary.js](policies/support/tool_vocabulary.js) maps host tool names to the canonical
categories the policies read, and the other shared support modules live beside it. Each policy takes tool name and
input, reads no harness API, and returns a reason string or a boolean, so an adapter only translates that answer
into its host's denial. Behavior: [deep scan](../.agents/rules/DEEP-SCAN-GUARD.md),
[retrieval gate](../.agents/rules/AUTO-RAG.md), [launcher script](guard-launcher-scripts/DETAIL.md).
The smoke follows the periodic window in `scripts/tools/push_schedule.py`.

## Shared host guard and command-hook hosts

[guards/host_guard.js](guards/host_guard.js) runs the refusal chain, retrieval gate and response reminder for
non-OpenCode hosts and translates Pi/Oppi, Goose and Codex tool names into the shared vocabulary.
[guards/event_guard.mjs](guards/event_guard.mjs) bridges that guard to command hooks: each event reads stdin
JSON, restores per-session state from `--state-dir`, and prints the host's block or context response.

- Pi and Oppi load [project-guards.ts](../scripts/config/coding_agent/pi/extensions/project-guards.ts) as a
  Pi extension, so `tool_call`, `tool_result`, `input` and `context` events share one in-process guard.
- Goose and Codex receive generated hook files under their isolated state homes:
  `<GOOSE_PATH_ROOT>/.agents/plugins/project-guards/` and `$CODEX_HOME/hooks.json`.
  `scripts.launchers.coding_clients` writes both plus their provider configs. Codex reviews and trusts
  the generated hooks once through `/hooks`. Pass `--dangerously-bypass-hook-trust` after `--` only for
  unattended automation.
- Both command hooks register `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop`. The retrieval
  gate is marked visible only when an index MCP server (graphify or qmd) is present.
- FreeHand's user-only `pre_bash` hook runs [guards/freehand_guard.mjs](guards/freehand_guard.mjs) before each
  bash command, returning the refusal chain's reason with a non-zero exit. FreeHand has no prompt or context
  hook, so the retrieval gate and response reminder are not wired, and bash redirection into ignored trees is
  not seen by the write-tool-only third-party guard.

## dsh adapters

dsh is deferred, so these bundles and the [overlay](overlay) copy are kept as they are and not updated.

1. [guard-deep-scan](guard-deep-scan/index.js) refuses a recursive shell scan, `glob` or `grep` inside or above a measured heavy tree.
2. [auto-rag](auto-rag/index.js) requires one code-index lookup before code searches, then steers a direct answer
   back to the index at most twice.
3. [guard-launcher-scripts](guard-launcher-scripts/index.js) refuses an ad-hoc script that starts or stops a stack.

The profile links each bundle by path, so this folder is a live dependency: the user home's `.dsh/profiles/desktop/package.json`
carries `"@local/guard-deep-scan": "link:<repo>/harness/guard-deep-scan"`, with `<repo>` the checkpoint's own
absolute path, and the same form for the other two. `pnpm install` in that profile recreates the links. A harness
start imports it. An edit reaches the next start, not the running one.

## OpenCode adapter

[opencode/guards](opencode/guards/index.js) registers every shared policy through the OpenCode V2 hooks
(`session.prompt`, `tool.execute.before`, `tool.execute.after`, `session.context`). Load it by path in `opencode.json(c)`:

```jsonc
{ "plugins": ["<repo>/harness/opencode/guards"] }
```

The hook shapes follow the V2 plugin docs. OpenCode Desktop and CLI share the server, so one adapter covers both
clients. After a policy or adapter edit, run `opencode-cli.exe reload` to load it without restarting. The loaded plugin
refuses a live scan and a live script write. The retrieval
gate needs an index tool: the graphify MCP server serves the same `graphify-out/graph.json` the dsh plugin uses,
namespaced as `tools.graphify.*`. Code Mode reaches it through one `execute` call, so the adapter allows `execute` and
checks each nested call, which still fires the hook. The machine's `opencode.json(c)` carries both entries:

```jsonc
{
  "plugins": ["<repo>/harness/opencode/guards"],
  "mcp": {
    "servers": {
      "graphify": {
        "type": "local",
        "command": ["graphify-mcp", "<repo>/graphify-out/graph.json"],
        "cwd": "<repo>"
      }
    }
  }
}
```

The server reads the graph file as it stands, so a rebuild stays a separate step: the dsh `/graphify` command or the
`graphify` CLI, which reports in `graph_stats` when the graph is older than `HEAD`. Community names can come from the
folder taxonomy instead of a model: `python -m scripts.tools.refresh_index --labels` rewrites them from the
role folders and regenerates the report and wiki without an LLM.

Web search comes from the Exa MCP server at `https://mcp.exa.ai/mcp`, which needs no credential. OpenCode's built-in
`websearch` has no provider configured here and cancels, so an agent should use `web_search_exa` and `web_fetch_exa`.
The retrieval gate never denies web search tools. They also do not count as index retrieval.

## Command Code adapter

[commandcode/guards](commandcode/guards/index.js) is a mod for the Command Code desktop app and CLI. It registers the
same policies through `transformInput`, `beforeToolCall`, `afterToolCall`, `onSessionStart` and `onStop`, and
renames Command Code's shell and file tools into the
vocabulary the policies read. The Windows tool-name bindings live in [windows/tool_names.js](windows/tool_names.js). The registry only loads it when a settings file names it, so the machine's local
`.commandcode/settings.local.json` carries the path:

```jsonc
{ "mods": { "paths": ["<repo>/harness/commandcode/guards/index.js"] } }
```

The retrieval gate needs a visible index tool. The same graphify server is registered at local scope
(`~/.commandcode/projects/<slug>/mcp.json`), so its tools arrive as `mcp__graphify__*` and satisfy the gate.
`cmdc mods list` names the loaded mod and `cmdc mods inspect <path>` reports its hooks without running it.

## Checks

`bun test harness/policies/policies.test.js harness/policies/adapters.test.js` runs the model-free policy and
adapter checks. It starts no harness, model or service. Shell calls to `node`, `npm` or `npx` are refused
unless prefixed with `BUN_FALLBACK_CONFIRMED=1` after trying Bun.

The end-to-end smoke is `python -m scripts.tools.harness_smoke` (`--hosts pi oppi goose codex opencode freehand`
narrows it). It is schedule-gated by `scripts/tools/push_schedule.py`.

It launches each real host with a temporary config and a local scripted stub, then checks the guard refused the
stub's tool call. No model or network is used. The full run takes about a minute.

Machine-specific routes, ports and account settings stay in the profile's own `cordis.patch.yml`, not here. That
profile is versioned separately in `overlay/`, a private repository this one ignores. Its README carries the two
copy commands that apply a change and capture a live one.

