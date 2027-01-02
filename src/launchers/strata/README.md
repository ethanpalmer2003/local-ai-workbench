# Strata with a coding harness

```text
python -m src.launchers.strata.strata_pi
python -m src.launchers.strata.strata_pi --client oppi
python -m src.launchers.strata.strata_pi --client codex
python -m src.launchers.strata.strata_pi --no-start
python -m src.launchers.strata.strata_pi --config C:/path/to/native-config.json
```

- `--client` chooses `oppi`, `pi` or `codex`, all using the configured local Strata model.
- Reuse a ready backend from saved native settings. Model/auth/context/image capability come from that server. A reused backend remains running. A task-owned backend stops with the harness, including failed startup. Occupied ports are refused.
- Otherwise launch with Strata's bundled Python and the selected native JSON. New backend starts reject inherited MCP servers. Explicit `strata_mcp` access is separate.
- `STRATA_SERVICE` covers launcher selection/port/timeouts. [native configuration](../../config/strata/README.md).
- Pi and Oppi cover prompts/tools/extensions/sessions under `runs/framework-state/coding_agent/<client>/agent`. Provider routes are added beside llama.cpp. Credentials come from environment, not source literals.

## New launcher logs

- New launcher logs: `runs/shared-state/logs/strata/`. Native desktop/engine state remains app-managed.
- [Strata configuration](../../config/strata/README.md), [comparisons](../../benchmarks/coding_agent/README.md).
