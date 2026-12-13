"""Generate the last-run capability matrix from recorded run evidence.

Only work worth scheduling appears: the live suites and benchmarks that start native services and
take minutes. Each row keeps the numbers the last run recorded, links its evidence, and is marked
stale when the build, weights, corpus or producing script it recorded no longer match what is
installed. A check that never ran is listed as never run instead of being hidden.
"""

import argparse
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.benchmarks.language import language_corpus
from scripts.benchmarks.shared import provenance, reporting
from scripts.config import project_config as project_cfg
from scripts.config.shared import deferred as parked
from scripts.shared.generated_page import publish
from scripts.shared.tables import render_table

OUTPUT = project_cfg.GENERATED_CAPABILITY_PAGE
REPORT = "artifacts/report.json"
# Test evidence roots. Benchmark runs use the same report layout under a second root
ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
# Long opt-in work: subject under runs/tests, then the label a reader recognizes
CAPABILITIES = (
    ("shared/live_frameworks", "Live launcher and proxy wiring"),
    ("probes/gemma_runtime_screen", "Gemma runtime screen"),
    ("probes/audiocpp/vad_turns", "Silero VAD turns"),
    ("probes/audiocpp/single_server_speech", "Single AudioCpp server speech"),
    ("probes/audiocpp/audiocpp_streaming", "AudioCpp streaming"),
    ("probes/audiocpp/audiocpp_backend_compare", "AudioCpp backend comparison"),
    ("probes/audiocpp/ming_page_smoke", "Ming page smoke"),
    ("probes/asr/practice_smoke", "Practice gateway smoke"),
    ("asr/asr_resident_compare", "Resident ASR comparison"),
    ("probes/asr/latency", "Paced ASR latency"),
    ("probes/asr/language_practice_whisper", "Practice Whisper recognition"),
    ("asr/whisper_embedded_compare", "Embedded Whisper comparison"),
    ("asr/gemma_audio_compare", "Gemma audio comparison"),
    ("asr/parakeetcpp/smoke", "Parakeet Vulkan smoke"),
    ("probes/koboldcpp/kobold_embedded_compare", "Kobold embedded image comparison"),
    ("probes/koboldcpp/kobold_audiocpp_modes", "Kobold speech modes"),
    ("koboldcpp/kobold_stack_vram", "Kobold stacked VRAM"),
    ("llamacpp/benchmark_specspeed", "Speculative decoding benchmark"),
    ("llamacpp/benchmark_context_stream", "Context stream benchmark"),
    ("llamacpp/benchmark_speedbench", "Speed benchmark"),
    ("llamacpp/benchmark_ngram", "N-gram benchmark"),
    ("probes/llamacpp/gemma_breeze", "Gemma with Breeze speech"),
    ("probes/hrx_updates", "HRX build and benchmark"),
    ("shared/drama3_offload", "Drama offload screen"),
    ("language/framework_compare", "Language practice versus Lemonade"),
)

# how much work one row is, which decides the runner budget: smoke 90 s, probe 300 s, benchmark 900 s
CATEGORY = {
    "shared/live_frameworks": "probe",
    "probes/gemma_runtime_screen": "smoke",
    "probes/audiocpp/vad_turns": "probe",
    "probes/audiocpp/single_server_speech": "probe",
    "probes/audiocpp/audiocpp_streaming": "probe",
    "probes/audiocpp/audiocpp_backend_compare": "probe",
    "probes/audiocpp/ming_page_smoke": "smoke",
    "probes/asr/practice_smoke": "probe",
    "asr/asr_resident_compare": "probe",
    "probes/asr/latency": "probe",
    "probes/asr/language_practice_whisper": "probe",
    "asr/whisper_embedded_compare": "probe",
    "asr/gemma_audio_compare": "probe",
    "asr/parakeetcpp/smoke": "smoke",
    "probes/koboldcpp/kobold_embedded_compare": "probe",
    "probes/koboldcpp/kobold_audiocpp_modes": "smoke",
    "koboldcpp/kobold_stack_vram": "probe",
    "llamacpp/benchmark_specspeed": "smoke",
    "llamacpp/benchmark_context_stream": "smoke",
    "llamacpp/benchmark_speedbench": "benchmark",
    "llamacpp/benchmark_ngram": "benchmark",
    "probes/llamacpp/gemma_breeze": "probe",
    "probes/hrx_updates": "probe",
    "shared/drama3_offload": "benchmark",
    "language/framework_compare": "benchmark",
}
DEFAULT_CATEGORY = "probe"


# which question the row answers: does the shipped default still work, or is an alternative better
SECTION = {
    "shared/live_frameworks": "defaults",
    "probes/gemma_runtime_screen": "defaults",
    "probes/audiocpp/vad_turns": "defaults",
    "probes/audiocpp/single_server_speech": "defaults",
    "probes/audiocpp/audiocpp_streaming": "defaults",
    "probes/asr/practice_smoke": "defaults",
    "probes/asr/latency": "defaults",
    "probes/koboldcpp/kobold_audiocpp_modes": "defaults",
    "koboldcpp/kobold_stack_vram": "defaults",
    "llamacpp/benchmark_specspeed": "defaults",
    "llamacpp/benchmark_context_stream": "defaults",
    "llamacpp/benchmark_ngram": "defaults",
    "probes/llamacpp/gemma_breeze": "defaults",
    "probes/audiocpp/audiocpp_backend_compare": "alternatives",
    "probes/audiocpp/ming_page_smoke": "alternatives",
    "asr/asr_resident_compare": "alternatives",
    "probes/asr/language_practice_whisper": "alternatives",
    "asr/whisper_embedded_compare": "alternatives",
    "asr/gemma_audio_compare": "alternatives",
    "asr/parakeetcpp/smoke": "alternatives",
    "probes/koboldcpp/kobold_embedded_compare": "alternatives",
    "llamacpp/benchmark_speedbench": "alternatives",
    "probes/hrx_updates": "alternatives",
    "shared/drama3_offload": "alternatives",
    "language/framework_compare": "alternatives",
}
DEFAULT_SECTION = "defaults"


@dataclass(frozen=True)
class Row:
    label: str
    subject: str
    evidence: Path | None
    report: dict[str, Any] | None


def _latest_evidence(root: Path, subject: str) -> Path | None:
    """The newest run of one registered capability, ignoring the wider output history beside it.

    Depth tolerant: benchmark runs carry an OS-and-adapter segment above the outcome folder.
    """
    folder = root / subject
    if not folder.is_dir():
        return None
    newest: Path | None = None
    newest_key = ""
    for report in folder.rglob(REPORT):
        parts = report.parts
        key = ""
        for index, part in enumerate(parts[:-2]):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", part):
                key = f"{part}/{parts[index + 1]}"
        if newest is None or key > newest_key:
            newest, newest_key = report, key
    return newest


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def rows() -> list[Row]:
    """One row per registered capability, with its latest evidence when any exists."""
    result = []
    for subject, label in CAPABILITIES:
        found = []
        for root in ROOTS:
            path = _latest_evidence(root, subject)
            if path is not None:
                found.append(path)
        evidence = max(found, key=lambda item: item.stat().st_mtime) if found else None
        result.append(Row(label, subject, evidence, _load(evidence) if evidence else None))
    return result


def _chat_headline(row: dict[str, Any]) -> str | None:
    chat = (row.get("legs") or {}).get("chat")
    if not chat or chat.get("status") != "measured":
        return None
    # evidence written by an older runner may carry fewer keys, so a missing sample is skipped
    samples = [item.get("first_token_seconds") for item in chat.get("requests") or [] if isinstance(item, dict)]
    first = [sample for sample in samples if sample]
    return f"{row.get('backend')} TTFT {reporting.mean_text(first)} s"


def _headline(report: dict[str, Any] | None) -> str:
    """The numbers a reader should keep seeing, even after the row goes stale."""
    if not report:
        return "-"
    results = report.get("results")
    if isinstance(results, list) and results and isinstance(results[0], dict):
        parts = [piece for row in results if isinstance(row, dict) for piece in [_chat_headline(row)] if piece]
        if parts:
            return ", ".join(parts)
    summary = report.get("summary")
    if isinstance(summary, dict) and summary.get("pooled_wer") is not None:
        return f"WER {summary['pooled_wer']:.1%}"
    seconds = report.get("total_seconds")
    return f"{seconds:.0f} s" if isinstance(seconds, int | float) else "-"


def _changed(report_model: dict[str, Any]) -> str | None:
    current = provenance.file_identity(str(report_model.get("label", "model")), Path(str(report_model.get("path"))))
    if not current.get("present"):
        return f"{current['label']} missing"
    if (current.get("bytes"), current.get("modified")) != (report_model.get("bytes"), report_model.get("modified")):
        return f"{current['label']} changed"
    return None


def _framework_moved(report_framework: dict[str, Any]) -> str | None:
    key = str(report_framework.get("key", ""))
    if not key or key not in project_cfg.COMPONENTS:
        return None
    current = provenance.framework_state(key)
    recorded = report_framework.get("commit")
    if recorded and current.get("commit") and recorded != current["commit"]:
        return f"{key} moved"
    rebuilt = provenance.changed_binaries(report_framework.get("binaries") or {}, current.get("binaries") or {})
    if rebuilt:
        return f"{key} rebuilt: {rebuilt[0]}"
    return None


def category(subject: str) -> str:
    """How much work one capability is, used for its runner budget."""
    return CATEGORY.get(subject, DEFAULT_CATEGORY)


def section(subject: str) -> str:
    """Whether the row tests the shipped default or an alternative."""
    return SECTION.get(subject, DEFAULT_SECTION)


def deferred(subject: str) -> str | None:
    """Why a parked capability is not judged. None for work that is expected to run.

    Work parked on purpose keeps its row so the page says why it is not judged, and a rerun is not expected.
    """
    entry = parked.for_subject(subject)
    return entry.reason if entry else None


def freshness(report: dict[str, Any] | None) -> str:
    """Whether the recorded build, weights, corpus and producing scripts still describe this workspace."""
    if not report:
        return "never run"
    status = str(report.get("status") or "")
    if status and status not in ("completed", "passed"):
        return f"[WARN] last run {status}"
    state = report.get("provenance")
    if not isinstance(state, dict):
        return "[WARN] unprovenanced"
    models = [model for model in state.get("models") or [] if isinstance(model, dict)]
    reasons = [reason for reason in map(_changed, models) if reason]
    frameworks = [framework for framework in state.get("frameworks") or [] if isinstance(framework, dict)]
    reasons.extend(reason for reason in map(_framework_moved, frameworks) if reason)
    producer = state.get("producer")
    if isinstance(producer, dict):
        reasons.extend(f"producer changed: {name}" for name in provenance.changed_manifest(producer))
    corpus = state.get("corpus")
    if isinstance(corpus, dict):
        current = language_corpus.identity()
        if corpus.get("manifest_sha256") != current["manifest_sha256"]:
            reasons.append("corpus manifest changed")
    return "[WARN] stale: " + ", ".join(reasons) if reasons else "[OK]"


def _when(row: Row, report: dict[str, Any] | None) -> str:
    state = (report or {}).get("provenance") or {}
    recorded = state.get("recorded_at") if isinstance(state, dict) else None
    if isinstance(recorded, str):
        return recorded[:10]
    if row.evidence is None:
        return "-"
    try:
        return datetime.fromtimestamp(int(row.evidence.parent.parent.name) / 1e9, UTC).strftime("%Y-%m-%d")
    except ValueError:
        return "-"


def _evidence_link(row: Row) -> str:
    """Cite the run instead of linking it: output folders are untracked, so a link would rot."""
    if row.evidence is None:
        return "-"
    return f"report ({Path(os.path.relpath(row.evidence, OUTPUT.parent)).as_posix()})"


def _status(report: dict[str, Any] | None) -> str:
    if not report:
        return "-"
    value = report.get("status")
    return str(value) if value else "-"


# one table per section, same columns
HEADER = "| Work | Category | Last run | Status | Result | Freshness | Evidence |"
HEADER_RULE = "| --- | --- | --- | --- | --- | --- | --- |"


def render(rows_: list[Row]) -> str:
    lines = [
        "# Capability matrix",
        "",
        "Generated by `python -m scripts.tools.reporting.capability_matrix`; do not edit by hand.",
        "Only long opt-in work appears. `[WARN] stale` keeps the recorded numbers and names what changed.",
        "`[defer]` marks work parked on purpose, which is not a rerun candidate.",
        "",
    ]
    for name, question in (
        ("defaults", "Does the shipped default still work?"),
        ("alternatives", "Is an alternative better than the default?"),
    ):
        selected = [row for row in rows_ if section(row.subject) == name]
        if not selected:
            continue
        lines += ["", f"## {name.title()} testing", "", question, "", HEADER, HEADER_RULE]
        for row in selected:
            mark = "[defer]" if deferred(row.subject) else freshness(row.report)
            lines.append(
                f"| {row.label} | {category(row.subject)} | {_when(row, row.report)} | {_status(row.report)} | "
                f"{_headline(row.report)} | {mark} | {_evidence_link(row)} |"
            )
    parked = [f"{row.label} ({deferred(row.subject)})" for row in rows_ if deferred(row.subject)]
    if parked:
        lines += ["", "Deferred, no rerun planned: " + ", ".join(parked) + "."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report stale rows and exit non-zero without writing")
    parser.add_argument(
        "--verify", action="store_true", help="Fail when the committed page no longer matches its source"
    )
    args = parser.parse_args(argv)
    rows_ = rows()
    text = render(rows_)
    parked = [row.label for row in rows_ if deferred(row.subject)]
    stale = [row.label for row in rows_ if deferred(row.subject) is None and freshness(row.report).startswith("[WARN]")]
    if args.verify:
        return publish(OUTPUT, text, True, "scripts.tools.reporting.capability_matrix")
    if args.check:
        print(f"[INFO] {len(rows_)} capabilities, {len(stale)} needing a rerun, {len(parked)} deferred")
        if stale:
            print(render_table([[label] for label in stale], ("stale",)))
        return 1 if stale else 0
    publish(OUTPUT, text, False, "scripts.tools.reporting.capability_matrix")
    print(
        f"[INFO] {len(rows_)} capabilities, {len(stale)} stale, {len(parked)} deferred, "
        f"{sum(row.report is None for row in rows_)} never run"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
