# Windows harness behavior

Facts and rules that hold on the Windows 11 host. The vendor pages own their own mechanics:
[DeepSeek](DEEPSEEK-HARNESS.md) its permission presets, foreground cap and search billing,
[Codex](CODEX-HARNESS.md) its AppContainer and escalation. Generic harness rules live in
[the harness page](../HARNESS.md). Each rule is stated once, [restrictions](../RESTRICTIONS.md) indexes it,
and [failures](../FAILURES.md) records what happens when it is missed.

## Denials and the sandbox

- A denial is a policy, not a bug: escalate that exact operation once, then report it. A retry, a wrapper or a
  second shell is not a fix, and the denial stays in force.
- The sandbox is per invocation. `python -m scripts.shared.execution_context` names it. Under
  `workspace-write` or AppContainer a piped child process, a loopback socket or a `0700` temp directory can fail
  while the same work succeeds outside. Say which context a result came from. A sandboxed socket error is
  inconclusive, not a service that is down.

## Shell

- No multi-line Python through `pwsh -Command`, and no `python -c` carrying quotes, braces or newlines: heredocs
  break, PowerShell rewrites the quoting, and a bad edit corrupts files. Use a scratch script or the edit tool.
- Stage explicit paths. `git add -A` stages whatever the tree holds, including app-written state. The layout
  check catches an ignored path after the fact, never the intent.
- PowerShell has no `tail`, `grep`, `head` or `cut`: page with `Select-Object -First/-Last N` and search with
  `Select-String`. `@(@('a','b'))` flattens to two strings, so build pair lists in Python.
- A long run piped through `Select-Object -Last N` prints nothing until it exits, so progress looks stalled.
  Send it to a log and tail the log.
- PowerShell uses absolute forward-slash paths and a working directory.
- Run Git from PowerShell. Git Bash is `C:/Program Files/Git/bin/bash.exe`, since plain `bash` hits WindowsApps.

## Windows files

- `tempfile.mkdtemp` and `TemporaryDirectory` create mode `0700`. On Windows that DACL excludes a restricted
  token, so a confined run cannot create or delete inside the directory it just made. Create scratch with
  `Path.mkdir()`.
- A write or delete denial that looks like a folder ACL is usually a Low mandatory integrity label.
  `icacls <path>` shows `Mandatory Label\Low`. Repair and background: [low integrity](ELECTRON-LOW-INTEGRITY-CRASH.md).
  Files an earlier low-integrity run wrote can stay unreadable until the label is repaired.

## Time

- The harness promotes a foreground call that runs too long to a background job, and the vendor page names its
  cap. Start anything known to run minutes in the background and poll a state document, not a success-only
  condition.
