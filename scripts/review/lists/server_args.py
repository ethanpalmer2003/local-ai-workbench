"""Print the effective llama.cpp server command for a profile, layer by layer.

Each layer is printed with its source, so a value that appears twice shows which layer wins and which
one it shadows. Answers "why is this flag set" without reading four files.
"""

import argparse
from pathlib import Path

from scripts.launchers import launcher_config as cfg
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.launchers.llamacpp.llamacpp_profiles import ALL_LLAMACPP_PROFILES


def layers(conf: LlamaConfig) -> list[tuple[str, dict[str, object]]]:
    """The argument maps that build the command, widest scope first."""
    shared: dict[str, object] = {
        key: value
        for key, value in cfg.LLAMACPP_SERVER_ARGS.items()
        if key.lstrip("-") not in conf.unsupported_server_args
    }
    return [
        ("LLAMACPP_SERVER_ARGS", shared),
        ("build extras", dict(conf.build_extra)),
        ("defaults.ini", dict(conf.get_ini())),
        ("profile extra_args", dict(conf.profile.extra_args)),
    ]


def report(profile: str, build: str | None) -> str:
    """The layered view plus the duplicates and their winner."""
    conf = LlamaConfig(profile_name=profile, build_name=build, profiles=ALL_LLAMACPP_PROFILES)
    lines = [
        f"profile : {profile}",
        f"build   : {build or '(rolling default)'} -> {conf.build_dir}",
        f"flags   : {list(conf.profile.flags)}",
        "",
    ]
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for name, table in layers(conf):
        lines.append(f"[{name}] {len(table)} key(s)")
        for key, value in table.items():
            normalized = key.lstrip("-")
            earlier = seen.get(normalized)
            mark = f"  (overrides {earlier})" if earlier else ""
            lines.append(f"  {key} = {value!r}{mark}")
            if earlier:
                duplicates.append(f"{normalized}: {earlier} -> {name}")
            seen[normalized] = name
        lines.append("")
    for flag in conf.profile.flags:
        # - a flag is only a duplicate of an exact name: `--reasoning` is not `--reasoning-preserve`
        if flag.startswith("--") and flag[2:] in seen:
            duplicates.append(f"{flag[2:]}: a value and a bare flag both set it")
    if duplicates:
        lines.append("[DUPLICATE] a later layer sets the same flag:")
        lines.extend(f"  {item}" for item in duplicates)
    else:
        lines.append("[OK] no argument is set by more than one layer")
    lines += ["", "[COMMAND] the real command, in emission order"]
    command = conf.build_cmd(Path("server-args.log"))
    lines.extend(f"  {part}" for part in command)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", help="llama.cpp profile name")
    parser.add_argument("--build", help="build name; default is the rolling one")
    args = parser.parse_args(argv)
    if args.profile not in ALL_LLAMACPP_PROFILES:
        parser.error(f"unknown profile {args.profile}; known: {', '.join(sorted(ALL_LLAMACPP_PROFILES))}")
    print(report(args.profile, args.build))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
