# Harness behavior

Facts and rules that hold under any agent harness here. Vendor mechanics stay in the per-harness pages:
[DeepSeek](windows/DEEPSEEK-HARNESS.md), [Codex](windows/CODEX-HARNESS.md), and the Windows host notes in
[windows harness](windows/HARNESS.md). Each rule is stated here once, [restrictions](RESTRICTIONS.md) indexes it, and
[failures](../skills/custom/failure-modes/SKILL.md) records what happens when it is missed.

## Denials and the sandbox

- A denial is a policy, not a bug: escalate that exact operation once, then report it. A retry, a wrapper or a
  second shell is not a fix, and the denial stays in force.
- OpenCode asks before any path outside this repository through `.opencode/opencode.jsonc` (`external_directory`).
  Shell commands still run with host authority, so this is a prompt, not an OS sandbox.
- The sandbox is per invocation. `python -m scripts.shared.execution_context` names the host context. A confined
  sandbox can make a piped child process, a loopback socket or a `0700` temp directory fail while the same work
  succeeds outside. Say which context a result came from. A sandboxed socket error is inconclusive, not a
  service that is down.
- [The OpenCode launcher](../../scripts/launchers/coding_agent/opencode.py) roots OpenCode state, caches, and local
  app data under `runs/state/opencode`. Shared uv, Bun and QMD tooling lives under `runs/state/tools`, and QMD
  models live under `data/huggingface/models/qmd`.

## Shell

- Use a scratch script or the edit tool instead of multi-line code through a shell command. Shell quoting and
  heredocs can corrupt files.
- Stage explicit paths. `git add -A` stages whatever the tree holds, including app-written state. The layout
  check catches an ignored path after the fact, never the intent.
- Send a long run to a log and read the log. A piped tail buffers until exit and makes progress look stalled.

## Time

- The harness promotes a foreground call that runs too long to a background job, and the vendor page names its
  cap. Start anything known to run minutes in the background and poll a state document, not a success-only
  condition.
