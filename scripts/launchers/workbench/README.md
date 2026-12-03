# Workbench dashboard

Local, read-only dashboard for the configured workspace: services, catalog models, GPU state, recent run
evidence and bounded log tails.

```powershell
python -m scripts.launchers.workbench
python -m scripts.launchers.workbench --no-browser
bat/browser/launch_workbench.bat
```

The page is served on `WORKBENCH` in [launcher_config.py](../launcher_config.py), loopback only. Startup
loads no model and starts no service.

## Routes

| Route | Answer |
| --- | --- |
| `/api/status` | GPU snapshot, service rows, model counts and five recent runs |
| `/api/models` | every catalog entry with install state, size, roles and active flag |
| `/api/services` | configured endpoints, readiness, listener and PID |
| `/api/runs` | newest run folders under the configured evidence roots |
| `/api/logs` | recent files under the log and generated roots |
| `/api/log-tail?path=...&lines=...` | bounded tail of one allowlisted file |
| `/api/health` | process liveness |

## Boundaries

- The UI never starts, stops or loads a service. Actions stay with their existing launchers until a
  dedicated action layer owns ownership and rollback.
- The UI reads existing owners: `model_cfg`, `launcher_config`, `launch_util`, `gpu_memory`, `cleanup`
  and the log/generated roots.
- No arbitrary path or command is accepted. Log reads resolve under the allowlisted roots.
- `/test/` stays the owner of speech controls and measurements; the Speech tab embeds it.
- The front end is static ES modules, so it needs no Node build or package manager.
