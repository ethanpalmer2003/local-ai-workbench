"""Print the API key for one Codex route for command-backed Desktop authentication."""

import argparse

from scripts.config.coding_agent import clients as agent_clients
from scripts.config.strata import connections
from scripts.launchers.strata import strata_pi


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=("local", "nonlocal"))
    args = parser.parse_args(argv)
    if args.route == "local":
        entries = connections.saved_connections()
        connection = next(
            (entry for entry in entries if entry.config.get("model_name") == agent_clients.STRATA_SERVICE.model_name),
            entries[0],
        )
        key = strata_pi.local_api_key(connection)
    else:
        key = agent_clients.NONLOCAL_CODING_AGENT.api_key()
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
