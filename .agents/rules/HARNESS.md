# Harness behavior

Facts and rules that hold under any agent harness here. Vendor mechanics stay in the per-harness pages:
[Codex](windows/CODEX-HARNESS.md), and the Windows host notes in
[windows harness](windows/HARNESS.md). Each rule is stated here once, [restrictions](RESTRICTIONS.md) indexes it, and
[failures](../skills/custom/failure-modes/SKILL.md) records what happens when it is missed.

## Denials and the sandbox

- A denial is a policy, not a bug: escalate that exact operation once, then report it. A retry, a wrapper or a
  second shell is not a fix, and the denial stays in force.
- OpenCode asks before any path outside this repository through the launcher-written `external_directory` permission in its generated config. Shell commands still run with host authority, so this is a prompt, not an OS sandbox.
- The sandbox is per invocation. `python -m scripts.shared.execution_context` names the host context. A confined
  sandbox can make a piped child process, a loopback socket or a `0700` temp directory fail while the same work
  succeeds outside. Say which context a result came from. A sandboxed socket error is inconclusive, not a
  service that is down.
- [The OpenCode launcher](../../scripts/launchers/coding_agent/opencode.py) roots OpenCode state, caches, and local
  app data under `runs/framework-state/coding_agent/opencode`. Shared uv, Bun and QMD tooling lives under
  `runs/state/tools`, and QMD
  models live under `data/qmd/models`.

### OS access backstop

- Two boundaries want an OS-level backstop: paths outside this repository, and the heavy trees in
  [deep scan](DEEP-SCAN-GUARD.md). Harness prompts and guards cover both today, and a shell with host
  authority bypasses them, so neither is an OS boundary yet.
- Same-account ACLs cannot help: the agent and the user's own shell share one principal.
- Windows backstop: run agents as a dedicated user and deny that user read on the protected trees
  (`icacls` deny entries), while paths outside the repository stay reachable only through prompts.
- Linux backstop: keep the protected trees owned by the user account with no access for others, and
  run agents as a different user outside the owning group.
- Proving either variant is deferred work in [TODO](../../notes/TODO.md). Nothing here changes the
  current prompts or guards.

## Context and compaction

- Non-local LLMs compact at half their model context window. DeepSeek V4.1 Flash is 1,000,000 tokens,
  so automatic compaction starts at 500,000. Local routes set no compaction threshold and follow their
  memory and context budget instead. Each active harness launcher applies the rule: OpenCode
  `compaction.buffer`, Pi/Oppi compaction reserve, Goose auto-compact threshold, Codex auto-compact
  token limit, and FreeHand compaction threshold.

## Shell

- Use a scratch script or the edit tool instead of multi-line code through a shell command. Shell quoting and
  heredocs can corrupt files.
- Stage explicit paths. `git add -A` stages whatever the tree holds, including app-written state. The layout
  check catches an ignored path after the fact, never the intent.
- Send a long run to a log and read the log. A piped tail buffers until exit and makes progress look stalled.

## Time

- A shell timeout or background start is not a kill. Expiry parks the child as a background job, and a hung
  job never sends its completion notice. Agent-written scratch under `runs/temp/` runs through the bounded
  runner `python -m scripts.tools.probe_runner --script <path> --deadline <seconds>`, which kills the tree
  at the deadline and returns 124. Proven repo code and downloads need no wrapper.
- The harness promotes a foreground call that runs too long to a background job, and the vendor page names its
  cap. Start anything known to run minutes in the background, through its bounded runner where it has one, and
  poll a state document, not a success-only condition.
