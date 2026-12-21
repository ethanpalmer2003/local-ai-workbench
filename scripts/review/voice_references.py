"""Reference-clip quality for the clone voices: sound annotations, scene text and broken characters.

a clone speaks the reference clip, so a transcript naming
a sound teaches the model that sound
"""

from collections.abc import Callable, Iterable
from typing import Any, TypedDict

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.shared.tables import render_table

SOUND_TOKENS = ("cough", "laugh", "sigh", "giggle", "scream", "breathe", "chuckle", "gasp", "yawn", "groan", "moan")
SCENE_MARKS = ("[", "]", "(", ")", "*")
BROKEN_CHARACTERS = ("\ufffd", "Ã", "â€")


class Row(TypedDict):
    voice: str
    clip: str
    problems: list[str]


def _problems(transcript: str) -> list[str]:
    """Why a reference transcript is unfit to clone from. Empty when it reads as plain speech."""
    found: list[str] = []
    lowered = transcript.lower()
    sounds = [token for token in SOUND_TOKENS if token in lowered]
    if sounds:
        found.append("sound annotation: " + ", ".join(sounds))
    if any(mark in transcript for mark in SCENE_MARKS):
        found.append("scene direction brackets")
    if any(mark in transcript for mark in BROKEN_CHARACTERS):
        found.append("broken characters")
    return found


def _report(voices: Iterable[str] | None = None, resolve: Callable[..., Any] | None = None) -> list[Row]:
    """One row per configured clone voice: its chosen clip and what makes that clip unfit, if anything."""
    rows: list[Row] = []
    selected_voices = speech_cfg.AUDIOCPP_PROXY_CLONE_VOICES if voices is None else voices
    resolver = audiocpp_catalog.resolve_voice_ref if resolve is None else resolve
    for voice in selected_voices:
        reference = resolver(voice)
        if reference is None:
            rows.append({"voice": voice, "clip": "", "problems": ["no reference clip"]})
            continue
        clip, transcript = reference
        rows.append({"voice": voice, "clip": clip, "problems": _problems(str(transcript))})
    return rows


def main() -> int:
    """Print every reference that needs regenerating. The local overlay covers the audio itself."""
    rows = _report()
    flagged = [row for row in rows if row["problems"]]
    if flagged:
        print(
            render_table(
                [[row["voice"], "; ".join(str(item) for item in row["problems"]), row["clip"]] for row in flagged],
                ("voice", "problems", "clip"),
            )
        )
    print(f"[OK] {len(rows) - len(flagged)} of {len(rows)} clone references read as plain speech")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
