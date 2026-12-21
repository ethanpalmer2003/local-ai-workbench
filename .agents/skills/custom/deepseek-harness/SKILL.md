---
name: deepseek-harness
description: Use when a harness tool call is denied, a Windows path edit fails, or a shell edit corrupts a file.
---

# DeepSeek Harness on Windows

Load both notes before diagnosing: [HARNESS.md](../../../rules/HARNESS.md) covers the generic facts (denials, `0700` temp
directories, shell hygiene), and [DEEPSEEK-HARNESS.md](../../../rules/windows/DEEPSEEK-HARNESS.md) covers the dsh preset,
the 60 s cap and the search billing.

## Decision order

1. A path that writes elsewhere but not here is usually `Mandatory Label\Low`, not an ACL deny: [low integrity](../windows/electron-blank-window/SKILL.md).
2. A confined run that drops piped child processes is the `workspace-write` difference: [DeepSeek Harness](../../../rules/windows/DEEPSEEK-HARNESS.md).
3. A scratch directory a confined run cannot write is the `0700` DACL: [harness](../../../rules/HARNESS.md).
4. A tool call that mangles its quoting is the shell rule: [harness](../../../rules/HARNESS.md).

## Reporting

- Escalate exactly one operation, then report the outcome. Approval never changes the session preset.
- State the execution context before native or GPU work.
