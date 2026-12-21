# Launcher script guard

Why: a scratch script that reached for `launch_module` started services the launcher did not own, so a
restart left two stacks on one machine and the extras had to be killed by hand. The launcher already covers
port clearing, supervision and teardown. Hand-rolling that is how duplicates happen.

What it refuses, per tool call:

- Writing or editing a `.py` file outside the maintained `scripts/` tree whose text mentions `launch_util`,
  `launch_module`, `scripts.launchers` or `resolve_env`. Scratch files under `runs/` are refused like files
  outside the repository.
- Running such a file through a shell when it already exists outside `scripts/`.

What it allows: Python under `scripts/`, where launcher modules, probes and their tests belong.

The refusal names the supported path: start a stack through its launcher ([bat index](../../../bat/README.md)
lists the routine entry points and `scripts.launchers` holds the modules), read readiness from its ports,
the health endpoint and `/v1/models`, stop it with `python -m scripts.launchers.kill_all_services` or by
closing the launcher window, and run one live llama.cpp check with
`python -m scripts.launchers.llamacpp.llamacpp --probe`.

Limits: the guard reads the content being written, not intent. A script created by other means (an
installer, a copied file) is caught only when run through a shell call this guard sees, and shell
obfuscation such as a base64 payload is out of scope. The rule it enforces is stated in
[the failure modes](../../../.agents/skills/custom/failure-modes/SKILL.md) and [the launcher page](../../../scripts/launchers/PROXIES.md).

