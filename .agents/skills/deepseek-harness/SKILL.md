---
name: deepseek-harness description: Use when a DeepSeek Harness tool call is denied, a Windows path fails to
write or delete, a piped child process errors, or a shell edit corrupts a file. Covers permission presets,
Low-integrity labels, 0700 temp directories and safe edit patterns.
---

# DeepSeek Harness on Windows

Load both notes before diagnosing: [HARNESS.md](../../HARNESS.md) owns the generic facts (denials, `0700` temp
directories, shell hygiene), and [DEEPSEEK-HARNESS.md](../../windows/DEEPSEEK-HARNESS.md) owns the dsh preset,
the 60 s cap and the search billing.

## Decision order

1. A path that writes elsewhere but not here is usually `Mandatory Label\Low`, not an ACL deny: [low integrity](../../windows/ELECTRON-LOW-INTEGRITY-CRASH.md).
2. A confined run that drops piped child processes is the `workspace-write` difference: [DeepSeek Harness](../../windows/DEEPSEEK-HARNESS.md).
3. A scratch directory a confined run cannot write is the `0700` DACL: [harness](../../HARNESS.md).
4. A tool call that mangles its quoting is the shell rule: [harness](../../HARNESS.md).

## Reporting

- Escalate exactly one operation, then report the outcome. Approval never changes the session preset.
- State the execution context before native or GPU work.
