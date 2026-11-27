# Harness overlay

Policies this workstation adds to an agent harness, kept beside the code they guard rather than in `state/`, which
the harness discards and the scan guard refuses to walk.

## Shared policies

[policies/](policies) holds the harness-agnostic decisions: [deep_scan.js](policies/deep_scan.js),
[launcher_scripts.js](policies/launcher_scripts.js) and [retrieval_gate.js](policies/retrieval_gate.js). Each takes
tool name and input, reads no harness API, and returns a reason string or a boolean, so an adapter only translates
that answer into its host's denial. Behavior: [deep scan](../.agents/DEEP-SCAN-GUARD.md), [retrieval
gate](../.agents/AUTO-RAG.md), [launcher script](guard-launcher-scripts/DETAIL.md).

## dsh adapters

1. [guard-deep-scan](guard-deep-scan/index.js) refuses a recursive shell scan, `glob` or `grep` over an ignored tree.
2. [auto-rag](auto-rag/index.js) requires one code-index lookup before ordinary tools, then steers a direct answer
   back to the index at most twice.
3. [guard-launcher-scripts](guard-launcher-scripts/index.js) refuses an ad-hoc script that starts or stops a stack.

The profile links each bundle by path, so this folder is a live dependency: `%USERPROFILE%\.dsh\profiles\desktop\package.json`
carries `"@local/guard-deep-scan": "link:C:/AI/harness/guard-deep-scan"` and the same form for the other two, and
`pnpm install` in that profile recreates the links. A harness start imports it; an edit reaches the next start, not
the running one.

## OpenCode adapter

[opencode/guards](opencode/guards/index.js) registers all three policies through the OpenCode V2 hooks
(`session.prompt`, `tool.execute.before`, `tool.execute.after`, `session.context`). OpenChamber runs the OpenCode
server, so the one adapter covers both clients. Load it by path in `opencode.json(c)`:

```jsonc
{ "plugins": ["C:/AI/harness/opencode/guards"] }
```

The hook shapes follow the V2 plugin docs; the loaded plugin refuses a live scan and a live script write. The retrieval
gate needs an index tool: the graphify MCP server serves the same `graphify-out/graph.json` the dsh plugin uses, as a
direct tool list rather than Code Mode, so `graphify_*` names satisfy the gate and every call stays visible to the
hooks. The machine's `opencode.json(c)` carries both entries:

```jsonc
{
  "plugins": ["C:/AI/harness/opencode/guards"],
  "mcp": {
    "servers": {
      "graphify": {
        "type": "local",
        "command": ["graphify-mcp", "C:/AI/graphify-out/graph.json"],
        "cwd": "C:/AI",
        "codemode": false
      }
    }
  }
}
```

Keep `codemode: false`: Code Mode groups the tools behind one `execute` call, which the gate would have to allow
unconditionally, and the gate could no longer tell a lookup from a read.

## Checks

`node --test harness/policies/policies.test.js harness/policies/adapters.test.js` runs the model-free policy and
adapter checks; it starts no harness, model or service.

Machine-specific routes, ports and account settings stay in the profile's own `cordis.patch.yml`, not here. That
profile is versioned separately in `overlay/`, a private repository this one ignores; its README carries the two
copy commands that apply a change and capture a live one.
