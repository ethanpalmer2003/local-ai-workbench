# OpenCode configuration

- [opencode.jsonc](opencode.jsonc): default model `opencode-go/deepseek-v4.1-flash`, loaded instruction globs and external-directory permissions, allowing this repository and its paths without a prompt.
- `compaction.buffer` is `50%`, the [harness rule](../.agents/rules/HARNESS.md) for non-local LLMs: compact at half the model's context window.
