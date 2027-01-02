# Pi configuration

- Package/extension owner: [inventory.py](inventory.py). Manifest/path resolver: [packages.py](packages.py). Launcher settings: `PI_CLIENT`.
- Install: `frameworks/coding_agent/pi`. Editable sources: `config/coding_agent/pi`. State: `runs/framework-state/coding_agent/pi/agent`.
- `PI_CODING_AGENT_DIR` selects the active home. Native package names, provider IDs and environment names keep their required spelling.
- Enabled extensions/default tools/CLI flags/environment come from one inventory. Do not maintain another package list in a launcher.
- Web search: `pi-web-access` provides `web_search`, `fetch_content` and related tools. Its zero-config path uses Exa MCP. Optional provider keys go in Pi's `web-search.json`.

## Lens native settings

- Lens native settings: [lens.json](lens.json). Extension code: [extensions/](extensions/). Generated native copies belong in the selected agent home.

```text
update_frameworks.bat/.sh --only coding_agent/pi --check-only
update_frameworks.bat/.sh --only coding_agent/pi
```

- Check/preview before applying. Package synchronization can install/remove dependencies and needs approval. Preserve personal settings/sessions and credentials.
- Write containment and permission hooks are owned here. Pi runs as the current user on Windows or Linux.
  Extensions plus OS permissions enforce access. [protected-paths.ts](extensions/protected-paths.ts)
  restricts write and edit to `<repo>`. [permission-gate.ts](extensions/permission-gate.ts)
  prompts for destructive or broad commands and blocks them non-interactively.
  [project-guards.ts](extensions/project-guards.ts) loads the shared refusal chain, retrieval gate and
  response reminder from [harness/guards](../../../../harness/guards/host_guard.js). Oppi loads this same
  extension beside its own extension.
- The launcher deploys extensions to the client's canonical `agent_dir/extensions`, discovered through
  `PI_CODING_AGENT_DIR`. A root `.pi` is unused.
- Bash can still write outside the workspace through other commands. OS boundaries use a dedicated
  Windows user with NTFS restrictions or a dedicated Linux user with file ownership restrictions. They
  do not replace OS permissions or make Bash a full sandbox.
- Benchmarks use the same extension/tool mode across clients. Explicit differences must be recorded. [Shared comparison guide](../../../benchmarks/coding_agent/README.md).
