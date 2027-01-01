"""Read benchmark run evidence onto the shared ladder and derive supersession.

A record names one engine and model stack, the rung its run reached, and whether it passed. The
highest passing rung is current for its stack. Every other passing record of that stack is
superseded by it. A failing record never supersedes anything.

The stack key is the exact canonical `(engine, model)` pair. A record with no engine groups by
model alone. An `evidence` block in `report.json` wins over the legacy extraction below.
"""

import json
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.shared.evidence_ladder import RANK, Rung, rung_for

ENGINE_ALIASES: dict[str, str | None] = {
    "llamacpp": "llama.cpp",
    "llama.cpp": "llama.cpp",
    "strata": "Strata",
    "polystrata": "PolyStrata",
    "hrx": "HRX",
    "loom": "Loom",
    "lemonade": "Lemonade Server",
    "koboldcpp": "KoboldCpp",
    "avalon": "Avalon",
    "hipfire": "hipfire",
    "endpoint": None,
}
BACKEND_ENGINES = {"llamacpp": "llama.cpp", "strata": "Strata"}
RETEST_ENGINES = {"llamacpp": "llama.cpp", "strata": "Strata", "hrx": "HRX", "loom": "Loom"}
SOURCES = ("bug_hunt", "feature_impl", "coding_agent", "inference_engines")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHARD = re.compile(r"-\d{5}-of-\d{5}(?=\.gguf|$)")


def _canonical_engine(value: object) -> str | None:
    """The roster engine name for a runner alias, or the trimmed original when it is unknown."""
    if not value:
        return None
    text = str(value).strip()
    return ENGINE_ALIASES.get(text.lower(), text)


def _canonical_model(value: object) -> str | None:
    """A model label without a folder or a shard suffix, so split GGUFs read as one model."""
    if not value:
        return None
    text = Path(str(value)).name
    return SHARD.sub("", text)


@dataclass(frozen=True)
class Evidence:
    """One measured run placed on the evidence ladder."""

    engine: str | None
    model: str | None
    kind: str
    rung: Rung
    passed: bool
    date: str
    run_id: str
    context_window: int | None
    outcome: str
    detail: str
    source: str

    @property
    def stack(self) -> tuple[str, str]:
        return (self.engine or "", self.model or "")

    @property
    def stack_label(self) -> str:
        parts = [part for part in (self.engine, self.model) if part]
        return " / ".join(parts) if parts else "unknown"


@dataclass(frozen=True)
class Resolution:
    """The current record of one stack and the records it supersedes."""

    stack: tuple[str, str]
    current: Evidence | None
    superseded: tuple[Evidence, ...]
    failed: tuple[Evidence, ...]


def _evidence_block(
    *,
    kind: str,
    passed: bool,
    engine: str | None = None,
    model: str | None = None,
    context_window: int | None = None,
    detail: str = "",
) -> dict[str, Any]:
    """The schema a runner writes under `evidence` in its report.json."""
    return {
        "schema": 1,
        "engine": _canonical_engine(engine),
        "model": _canonical_model(model),
        "kind": kind,
        "rung": rung_for(kind, context_window).value,
        "passed": bool(passed),
        "context_window": int(context_window) if context_window is not None else None,
        "detail": detail,
    }


def _load_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _identity(path: Path, root: Path) -> tuple[str, str, str] | None:
    """Outcome, date and run id from a run path, or None for sandbox copies and untimed runs."""
    relative = path.relative_to(root)
    parts = relative.parts
    if "changed" in parts:
        return None
    run_index = next(
        (index for index in range(len(parts) - 1, -1, -1) if parts[index].isdigit() and len(parts[index]) >= 15), None
    )
    if run_index is None:
        return None
    run_id = parts[run_index]
    if run_index >= 1 and DATE.match(parts[run_index - 1]):
        day = parts[run_index - 1]
        outcome = parts[run_index - 2] if run_index >= 2 else ""
        return outcome, day, run_id
    try:
        day = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
    except OSError:
        return None
    outcome = parts[run_index - 1] if run_index >= 1 else ""
    return outcome, day, run_id


def _source(path: Path, root: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.relative_to(root).as_posix()


def _context(value: object) -> int | None:
    if not isinstance(value, (int, str)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _from_block(block: dict[str, Any], identity: tuple[str, str, str], path: Path, root: Path) -> Evidence | None:
    if "kind" not in block or "passed" not in block:
        return None
    outcome, day, run_id = identity
    kind = str(block["kind"])
    context_window = _context(block.get("context_window"))
    rung_name = str(block.get("rung") or "")
    rung = Rung(rung_name) if rung_name in {item.value for item in Rung} else rung_for(kind, context_window)
    return Evidence(
        engine=_canonical_engine(block.get("engine")),
        model=_canonical_model(block.get("model")),
        kind=kind,
        rung=rung,
        passed=bool(block["passed"]),
        date=str(block.get("date") or day),
        run_id=str(block.get("run_id") or run_id),
        context_window=context_window,
        outcome=outcome,
        detail=str(block.get("detail") or ""),
        source=_source(path, root),
    )


def _record(
    identity: tuple[str, str, str],
    path: Path,
    root: Path,
    *,
    kind: str,
    passed: bool,
    engine: str | None,
    model: str | None,
    context_window: int | None,
    detail: str,
) -> Evidence:
    outcome, day, run_id = identity
    return Evidence(
        engine=_canonical_engine(engine),
        model=_canonical_model(model),
        kind=kind,
        rung=rung_for(kind, context_window),
        passed=passed,
        date=day,
        run_id=run_id,
        context_window=context_window,
        outcome=outcome,
        detail=detail,
        source=_source(path, root),
    )


def _settings(report: dict[str, Any]) -> dict[str, Any]:
    value = report.get("settings")
    if not isinstance(value, dict):
        return {}
    return value


def _rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    value = report.get("results")
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _agent_detail(kind: str, settings: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[bool, str]:
    """The pass result and one-line detail for a whole-repo agent run."""
    if kind == "bug-hunt":
        passed = all(bool(row.get("fixed")) for row in rows)
        seconds = [row["seconds"] for row in rows if isinstance(row.get("seconds"), (int, float))]
        label = str(settings.get("bug") or rows[0].get("bug") or "bug")
        outcome = "fixed" if passed else "not fixed"
        detail = f"{label} {outcome} in {max(seconds):.1f} s" if seconds else f"{label} {outcome}"
        return passed, detail
    passed = all(bool(row.get("check_passed")) and bool(row.get("tests_passed")) for row in rows)
    case = str(settings.get("case") or rows[0].get("case") or "feature")
    mode = str(settings.get("mode") or rows[0].get("mode") or "")
    result = "passed" if passed else "failed"
    detail = f"{case}-{mode} {result}" if mode else f"{case} {result}"
    return passed, detail


def _agent_task(
    report: dict[str, Any], identity: tuple[str, str, str], path: Path, root: Path, kind: str
) -> list[Evidence]:
    settings = _settings(report)
    rows = _rows(report)
    raw_model = settings.get("model") or next((row.get("model") for row in rows if row.get("model")), None)
    model = _canonical_model(raw_model)
    if not model or not rows:
        return []
    passed, detail = _agent_detail(kind, settings, rows)
    context = _context(settings.get("context_window") or rows[0].get("context_window"))
    return [
        _record(
            identity,
            path,
            root,
            kind=kind,
            passed=passed,
            engine=settings.get("engine"),
            model=model,
            context_window=context,
            detail=detail,
        )
    ]


def _coding_agent(
    report: dict[str, Any], results: dict[str, Any], identity: tuple[str, str, str], path: Path, root: Path
) -> list[Evidence]:
    rows = [row for row in results.get("results") or [] if isinstance(row, dict) and row.get("task")]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        backend, model = row.get("backend"), row.get("model")
        if backend and model:
            groups.setdefault((str(backend), str(model)), []).append(row)
    contexts = {
        str(entry["backend"]): _context(entry.get("effective_context"))
        for entry in results.get("backends") or []
        if isinstance(entry, dict) and entry.get("backend")
    }
    default_context = _context(_settings(report).get("context_size"))
    records = []
    for (backend, model), items in groups.items():
        solved = sum(bool(item.get("passed")) for item in items)
        total = len(items)
        decode = [
            item["decode_tokens_per_second"]
            for item in items
            if isinstance(item.get("decode_tokens_per_second"), (int, float))
        ]
        detail = f"{solved}/{total} tasks"
        if decode:
            detail += f", decode median {statistics.median(decode):.1f} tok/s"
        records.append(
            _record(
                identity,
                path,
                root,
                kind="coding-agent",
                passed=solved == total,
                engine=BACKEND_ENGINES.get(backend, backend),
                model=model,
                context_window=contexts.get(backend, default_context),
                detail=detail,
            )
        )
    return records


def _screen(results: list[Any], identity: tuple[str, str, str], path: Path, root: Path) -> list[Evidence]:
    records = []
    for row in results:
        if not isinstance(row, dict):
            continue
        model = row.get("model")
        decode = row.get("decode_tokens_per_second")
        prefill = row.get("cold_prefill_tokens_per_second")
        if not model or not isinstance(decode, (int, float)) or not isinstance(prefill, (int, float)):
            continue
        records.append(
            _record(
                identity,
                path,
                root,
                kind="screen",
                passed=decode > 0 and prefill > 0,
                engine=row.get("engine"),
                model=model,
                context_window=None,
                detail=f"decode {decode:.1f} tok/s, cold prefill {prefill:.1f} tok/s",
            )
        )
    return records


def _retest(report: dict[str, Any], identity: tuple[str, str, str], path: Path, root: Path) -> list[Evidence]:
    records = []
    for item in report.get("results") or []:
        if not isinstance(item, dict):
            continue
        engine = RETEST_ENGINES.get(str(item.get("key") or ""))
        if not engine:
            continue
        passed = item.get("status") == "passed"
        label = str(item.get("label") or engine)
        records.append(
            _record(
                identity,
                path,
                root,
                kind="serve",
                passed=passed,
                engine=engine,
                model=None,
                context_window=None,
                detail=f"{label} retest {'passed' if passed else 'failed'}",
            )
        )
    return records


def _extract_category(
    source: str,
    category: str,
    name: str,
    report: dict[str, Any],
    identity: tuple[str, str, str],
    path: Path,
    root: Path,
) -> list[Evidence]:
    category = category.replace("_", "-")
    if category == "bug-hunt" or name.startswith("bug_hunt/"):
        return _agent_task(report, identity, path, root, "bug-hunt")
    if category == "feature-impl" or name.startswith("feature_impl/"):
        return _agent_task(report, identity, path, root, "feature-impl")
    if source == "coding_agent":
        results = _load_json(path.parent / "results.json")
        return _coding_agent(report, results, identity, path, root) if isinstance(results, dict) else []
    if source == "inference_engines":
        results = _load_json(path.parent / "results.json")
        return _screen(results, identity, path, root) if isinstance(results, list) else []
    return []


def _extract_report(
    source: str, path: Path, root: Path, report: dict[str, Any], identity: tuple[str, str, str]
) -> list[Evidence]:
    block = report.get("evidence")
    if isinstance(block, dict):
        record = _from_block(block, identity, path, root)
        return [record] if record is not None else []
    relative = path.relative_to(root)
    if "retest" in relative.parts:
        return [] if path.parent.name == "artifacts" else _retest(report, identity, path, root)
    if path.parent.name != "artifacts":
        return []
    category = str(report.get("category") or "")
    name = str(report.get("name") or "")
    return _extract_category(source, category, name, report, identity, path, root)


def collect(root: Path | None = None) -> list[Evidence]:
    """Every evidence record under the benchmark output, oldest sources read in path order."""
    root = project_cfg.BENCHMARK_OUTPUT_DIR if root is None else root
    records: list[Evidence] = []
    for source in SOURCES:
        folder = root / source
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("report.json")):
            if "changed" in path.relative_to(root).parts:
                continue
            identity = _identity(path, root)
            if identity is None:
                continue
            report = _load_json(path)
            if isinstance(report, dict):
                records.extend(_extract_report(source, path, root, report, identity))
    return records


def _order(record: Evidence) -> tuple[int, str, str]:
    return (RANK[record.rung], record.date, record.run_id)


def resolve(records: list[Evidence]) -> list[Resolution]:
    """Group records by stack and name the current record, superseded passes and failed runs."""
    groups: dict[tuple[str, str], list[Evidence]] = {}
    for record in records:
        groups.setdefault(record.stack, []).append(record)
    resolutions = []
    for stack in sorted(groups):
        items = groups[stack]
        passed = [item for item in items if item.passed]
        failed = tuple(sorted((item for item in items if not item.passed), key=_order, reverse=True))
        if not passed:
            resolutions.append(Resolution(stack, None, (), failed))
            continue
        current = max(passed, key=_order)
        superseded = tuple(sorted((item for item in passed if item is not current), key=_order, reverse=True))
        resolutions.append(Resolution(stack, current, superseded, failed))
    return resolutions


def current_by_engine(records: list[Evidence]) -> dict[str, Resolution]:
    """The best current resolution for each engine, carrying every superseded pass of that engine."""
    grouped: dict[str, list[Resolution]] = {}
    for resolution in resolve(records):
        current = resolution.current
        if current is not None and current.engine:
            grouped.setdefault(current.engine, []).append(resolution)
    best: dict[str, Resolution] = {}
    for engine, items in grouped.items():
        top = max(items, key=lambda item: _order(item.current) if item.current else (-1, "", ""))
        superseded = tuple(sorted((old for item in items for old in item.superseded), key=_order, reverse=True))
        best[engine] = Resolution(top.stack, top.current, superseded, ())
    return best


def superseded_rungs(resolution: Resolution) -> list[str]:
    """The distinct superseded rung names of a resolution, highest first."""
    return sorted({item.rung.value for item in resolution.superseded}, key=lambda name: RANK[Rung(name)], reverse=True)


def _ladder_cells(records: list[Evidence] | None = None) -> dict[str, str]:
    """One compact cell per engine for the roster: the current rung and the rungs it supersedes."""
    source = collect() if records is None else records
    cells: dict[str, str] = {}
    for engine, resolution in current_by_engine(source).items():
        current = resolution.current
        if current is None:
            continue
        superseded = superseded_rungs(resolution)
        cell = f"{current.rung.value} {current.date}"
        if superseded:
            cell += f" (supersedes {', '.join(superseded)})"
        cells[engine] = cell
    return cells
