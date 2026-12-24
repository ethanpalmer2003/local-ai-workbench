# DeepSeek Harness on Windows

Generic shell and sandbox behavior: [harness](../HARNESS.md). This page keeps what is specific to dsh.

- Permission is two knobs only: sandbox mode and approval policy, bundled into presets. There is no command allow-list and no "allow always" grant. An approval covers one operation. Switch with `/permission`, set a durable default in Settings -> Permissions, or `defaultPreset` in `%USERPROFILE%\.dsh\profiles\desktop\cordis.patch.yml` under `@deepseek-ai/dsh-permission-presets`.
- A foreground `pwsh` command is capped at 60 s, then promoted to a background job: stop it with `job_kill` rather than reading it, and start anything known to run minutes with `run_in_background`.
- The model-free suite passes at full access. Under `workspace-write` some tests fail, because the sandbox denies the piped child process that `platform.win32_ver` and scipy's numpy import use.
- Withdraw a launcher by moving it into `<repo>/trash`: `bat/` blocks that only while its integrity label is wrong, so repair it first ([low integrity](../../skills/custom/windows/electron-blank-window/SKILL.md)).
- The built-in `web_search` bills a DeepSeek account and answers `402 Insufficient Balance` when
  that account is empty, whatever model route the conversation uses. An OpenCode subscription cannot
  pay for it, and neither can `OPENCODE_ENABLE_EXA` or `opencode.json`, which configure the OpenCode
  CLI rather than this harness.

## Searching goes through the Exa MCP instead

- Searching goes through the Exa MCP instead: the profile bundle `%USERPROFILE%\.dsh\bundles\exa-mcp`
  mounts `https://mcp.exa.ai/mcp` and exposes `mcp__exa__web_search_exa` and
  `mcp__exa__web_fetch_exa` with no credential.
- When those tools are absent, `web_fetch` still reaches a Bing query with `format=rss` or the GitHub
  search API, while DuckDuckGo and Mojeek return captchas. Say a general search is unavailable rather
  than guessing.
- Repo search tooling, its install steps and its measured behavior: [code search](../CODE-SEARCH.md).
