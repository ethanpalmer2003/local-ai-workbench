"""
Quickly sweep SILENCE_NOISE_DB / SILENCE_MIN_DUR combos against the mp3.

- Reports how many silences each combo finds
- Does not touch MAX_MERGED_DUR or export any clips
- Use to dial in the two silence settings, then copy values into split_from_csv.py
- Usage: `python -m scripts.tools.input.tune_silence --voice <id>`
"""

import argparse
import re

from scripts.config import local_overlay
from scripts.tools.input.audio_workflow import MIN_DUR_VALUES, NOISE_DB_VALUES, silencedetect, source_paths


def detect_silences(mp3_path, noise_db, min_dur):
    result = silencedetect(mp3_path, noise_db, min_dur)
    return len(re.findall(r"silence_start:\s*(-?[\d.]+)", result.stderr))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice", default=local_overlay.default_voice())
    args = parser.parse_args()
    paths = source_paths(args.voice)

    print(f"[INFO] {'noise_db':>10} {'min_dur':>8} {'silences_found':>15}")
    for noise_db in NOISE_DB_VALUES:
        for min_dur in MIN_DUR_VALUES:
            count = detect_silences(paths.media_path, noise_db, min_dur)
            print(f"[INFO] {noise_db:>10} {min_dur:>8} {count:>15}")


if __name__ == "__main__":
    main()
