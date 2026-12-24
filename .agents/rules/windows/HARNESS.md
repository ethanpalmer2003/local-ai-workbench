# Windows harness behavior

Facts and rules that hold on the Windows 11 host. The vendor pages own their own mechanics:
[DeepSeek](DEEPSEEK-HARNESS.md) its permission presets, foreground cap and search billing,
[Codex](CODEX-HARNESS.md) its AppContainer and escalation. Generic harness rules live in
[the harness page](../HARNESS.md). Each rule is stated once, [restrictions](../RESTRICTIONS.md) indexes it,
and [failures](../../skills/custom/failure-modes/SKILL.md) records what happens when it is missed.

## Denials and the sandbox

- A policy denial is not a bug: escalate that exact operation once, then report it. A retry, wrapper or
  second shell never fixes it, and the denial stays in force.
- The sandbox is per invocation. `python -m scripts.shared.execution_context` names it. Under
  `workspace-write` or AppContainer a piped child process, a loopback socket or a `0700` temp directory can fail
  while the same work succeeds outside. Say which context a result came from. A socket failure inside the sandbox
  proves nothing about whether the service is down.

## Shell

- No multi-line Python through `pwsh -Command`, and no `python -c` carrying quotes, braces or newlines: heredocs
  break, PowerShell rewrites the quoting, and a bad edit corrupts files. Use a scratch script or the edit tool.
- Stage explicit paths. Running `git add -A` records everything in the tree, including app-written state. The
  layout check finds an ignored path afterwards, but not the intent.
- PowerShell has no `tail`, `grep`, `head` or `cut`: page with `Select-Object -First/-Last N` and search with
  `Select-String`. `@(@('a','b'))` flattens to two strings, so build pair lists in Python.
- A long run piped through `Select-Object -Last N` prints nothing until it exits, so progress looks stalled.
  Send it to a log and tail the log.
- PowerShell uses absolute forward-slash paths and a working directory.

### Run Git from PowerShell

- Run Git from PowerShell. Git Bash is `C:/Program Files/Git/bin/bash.exe`, since plain `bash` hits WindowsApps.

## Windows files

- `tempfile.mkdtemp` and `TemporaryDirectory` create mode `0700`. On Windows that DACL excludes a restricted
  token, so a confined run cannot create or delete inside the directory it just made. Create scratch with
  `Path.mkdir()`.
- A write or delete denial that looks like a folder ACL is usually a Low mandatory integrity label.
  `icacls <path>` shows `Mandatory Label\Low`. Repair and background: [low integrity](../../skills/custom/windows/electron-blank-window/SKILL.md).
  Files an earlier low-integrity run wrote can stay unreadable until the label is repaired.

## Time

- Long foreground calls become background jobs under the vendor cap. Start known multi-minute work detached
  and poll a state document instead of one success condition.
