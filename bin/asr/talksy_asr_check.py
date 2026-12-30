#
# Talksy ASR Check Tool
# Copyright (C) 2026 Mick Costello
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#

"""
talksy_asr_check.py

Automated ASR regression checker for Talksy course content.

For a given language and course .txt file, this script:
  1. Parses the Talksy course text format into lessons/exercises.
  2. Generates TTS audio for each exercise's <<text>> field via `say`.
  3. Passes that audio to a small Swift/Speech-framework recognizer binary
     (TalksyASR) to get back a recognized string.
  4. Scores the recognized string against the target (and alt target, if
     present) using the same Levenshtein-based scoring as the Talksy app's
     Scoring.swift, and reports failures against the pass threshold.

Usage:
    python3 talksy_asr_check.py fr-FR courses/french_shopping.txt
    python3 talksy_asr_check.py de-DE courses/german_dinner.txt --pass-score 80 --csv out.csv

Requires:
    - macOS with `say` and the requested voices installed
      (System Settings > Accessibility > Spoken Content > System Voice > Manage Voices...)
    - The TalksyASR recognizer binary built from the accompanying Swift package
      (see README.md), with Speech Recognition permission granted.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Voice table
# ---------------------------------------------------------------------------

VOICE_TABLE: dict[str, dict[str, str]] = {
    "en": {"female": "Moira", "male": "Jamie"},
    "fr": {"female": "Audrey", "male": "Thomas"},
    "de": {"female": "Anna", "male": "Viktor"},
    "it": {"female": "Emma", "male": "Luca"},
    "es": {"female": "Marisol", "male": "Jorge"},
}
DEFAULT_GENDER = "female"

# Options relevant to this script (others are parsed but ignored).
OPT_LOW_CONFIDENCE = "low-asr-confidence"
OPT_VERY_LOW_CONFIDENCE = "very-low-asr-confidence"
OPT_ALWAYS_PASS = "always-pass-asr"
OPT_MALE_VOICE = "use-male-voice"
OPT_FEMALE_VOICE = "use-female-voice"

DEFAULT_PASS_SCORE = 85.0


# ---------------------------------------------------------------------------
# Scoring — ported from Talksy/Scoring.swift so results match the real app.
# ---------------------------------------------------------------------------

def clean_string(s: str) -> str:
    """Mirrors Scoring.swift's cleanString: strip punctuation, collapse
    whitespace, trim, lowercase. Normalizes to NFC first so precomposed vs.
    decomposed accented characters (e.g. from ASR output) don't cause
    spurious mismatches."""
    s = unicodedata.normalize("NFC", s)
    no_punct = "".join(ch for ch in s if not unicodedata.category(ch).startswith("P"))
    collapsed = re.sub(r"\s+", " ", no_punct)
    return collapsed.strip().lower()


def levenshtein_distance(a: str, b: str) -> int:
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la

    matrix = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        matrix[i][0] = i
    for j in range(lb + 1):
        matrix[0][j] = j

    for i, ca in enumerate(a):
        for j, cb in enumerate(b):
            if ca == cb:
                matrix[i + 1][j + 1] = matrix[i][j]
            else:
                matrix[i + 1][j + 1] = min(matrix[i][j], matrix[i + 1][j], matrix[i][j + 1]) + 1

    return matrix[la][lb]


def calculate_pronunciation_score(
    recognized_text: str, target_text: str, alt_target_text: Optional[str] = None
) -> int:
    recognized = clean_string(recognized_text)
    target = clean_string(target_text)

    distance = levenshtein_distance(target, recognized)
    max_length = max(len(target), len(recognized))
    score = 0 if max_length == 0 else int((1.0 - distance / max_length) * 100)

    if alt_target_text:
        alt_target = clean_string(alt_target_text)
        alt_distance = levenshtein_distance(alt_target, recognized)
        alt_max_length = max(len(alt_target), len(recognized))
        alt_score = 0 if alt_max_length == 0 else int((1.0 - alt_distance / alt_max_length) * 100)
        return max(score, alt_score)

    return score


def determine_threshold(base_score: float, flags: set[str]) -> float:
    if OPT_VERY_LOW_CONFIDENCE in flags:
        return base_score * 0.5
    if OPT_LOW_CONFIDENCE in flags:
        return base_score * 0.75
    return base_score


# ---------------------------------------------------------------------------
# Talksy course-format parser
# ---------------------------------------------------------------------------

@dataclass
class Exercise:
    context: Optional[str]
    text: str
    alt_text: Optional[str]
    options: set[str]


@dataclass
class Lesson:
    title: str
    description: str = ""
    options: set[str] = field(default_factory=set)
    exercises: list[Exercise] = field(default_factory=list)


@dataclass
class Course:
    title: str
    description: str
    options: set[str]
    lessons: list[Lesson]


def parse_options(raw: Optional[str]) -> set[str]:
    if not raw:
        return set()
    raw = raw.strip().strip("[]")
    if not raw:
        return set()
    return {tok.strip() for tok in raw.split(",") if tok.strip()}


def parse_exercise_line(line: str) -> Optional[tuple[Optional[str], str, Optional[str], set[str]]]:
    """Parse one exercise line:
        <<context:>> <<text>> | <<altText>> [<<options>>]
    Context and altText/options are optional. Context is "everything up to
    the first colon" and is discarded (only the <<text>> field is tested).
    """
    line = line.strip()
    if not line:
        return None

    # 1. Pull off a trailing [options] block, if present.
    options: set[str] = set()
    m = re.search(r"\[([^\[\]]*)\]\s*$", line)
    if m:
        options = parse_options(m.group(1))
        line = line[: m.start()].rstrip()

    # 2. Context is everything up to the first colon (discarded).
    context = None
    if ":" in line:
        context, rest = line.split(":", 1)
        context = context.strip() or None
        rest = rest.strip()
    else:
        rest = line.strip()

    # 3. Split text / altText on the first '|'.
    if "|" in rest:
        text, alt_text = rest.split("|", 1)
        text = text.strip()
        alt_text = alt_text.strip() or None
    else:
        text = rest.strip()
        alt_text = None

    if not text:
        return None

    return context, text, alt_text, options


def parse_course_file(path: Path) -> Course:
    lines = path.read_text(encoding="utf-8").splitlines()

    course_fields: dict[str, str] = {}
    course_options: set[str] = set()

    i = 0
    n = len(lines)

    # --- course-level header ---
    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        m = re.match(r"^course\s+(\w+)\s*:\s*(.*)$", stripped, re.IGNORECASE)
        if not m:
            break
        key, value = m.group(1).lower(), m.group(2).strip().strip('"')
        if key == "options":
            course_options = parse_options(value)
        else:
            course_fields[key] = value
        i += 1

    # --- lessons ---
    lessons: list[Lesson] = []
    current: Optional[Lesson] = None
    in_exercises = False

    while i < n:
        stripped = lines[i].strip()
        i += 1

        if not stripped:
            continue

        if stripped.startswith("# ") and not stripped.startswith("##"):
            if current is not None:
                lessons.append(current)
            current = Lesson(title=stripped[2:].strip())
            in_exercises = False
            continue

        if stripped.startswith("##"):
            if current is None:
                continue
            content = stripped.lstrip("#").strip()
            if not current.description:
                current.description = content
            else:
                current.options = parse_options(content)
            continue

        if re.match(r"^-{3,}$", stripped):
            in_exercises = True
            continue

        if in_exercises and current is not None:
            parsed = parse_exercise_line(stripped)
            if parsed is None:
                continue
            context, text, alt_text, ex_options = parsed
            current.exercises.append(Exercise(context, text, alt_text, ex_options))

    if current is not None:
        lessons.append(current)

    return Course(
        title=course_fields.get("title", ""),
        description=course_fields.get("description", ""),
        options=course_options,
        lessons=lessons,
    )


# ---------------------------------------------------------------------------
# Option resolution (exercise > lesson > course, default female)
# ---------------------------------------------------------------------------

def effective_flags(course: Course, lesson: Lesson, exercise: Exercise) -> set[str]:
    return course.options | lesson.options | exercise.options


def effective_gender(course: Course, lesson: Lesson, exercise: Exercise) -> str:
    for opts in (exercise.options, lesson.options, course.options):
        if OPT_MALE_VOICE in opts:
            return "male"
        if OPT_FEMALE_VOICE in opts:
            return "female"
    return DEFAULT_GENDER


# ---------------------------------------------------------------------------
# TTS generation + recognition
# ---------------------------------------------------------------------------

def say_generate(text: str, voice: str, out_path: Path, rate: Optional[int] = None) -> None:
    """Generate TTS audio via `say`. `rate` is words-per-minute; `say`'s own
    default is roughly 175-200 wpm depending on voice. Lower values (e.g.
    120-150) speak more slowly/clearly, which can noticeably improve ASR
    accuracy on faster/denser exercise text."""
    cmd = ["say", "-v", voice]
    if rate is not None:
        cmd += ["-r", str(rate)]
    cmd += ["-o", str(out_path), text]
    subprocess.run(cmd, check=True, capture_output=True)


def recognize(recognizer_path: Path, audio_path: Path, locale: str, timeout: float = 45.0) -> dict:
    try:
        proc = subprocess.run(
            [str(recognizer_path), str(audio_path), locale],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "recognizer process timed out"}

    output = proc.stdout.strip()
    if not output:
        return {"success": False, "error": proc.stderr.strip() or "recognizer produced no output"}

    try:
        # In case the binary logs anything else to stdout, take the last line.
        return json.loads(output.splitlines()[-1])
    except json.JSONDecodeError:
        return {"success": False, "error": f"unparseable recognizer output: {output!r}"}


def safe_filename(*parts: str) -> str:
    joined = "_".join(parts)
    joined = re.sub(r"[^\w\-]+", "_", joined)
    return joined.strip("_")[:100] or "exercise"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def write_csv(path: Path, results: list[dict]) -> None:
    fieldnames = ["lesson", "text", "alt_text", "recognized", "score", "threshold", "status"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def main() -> None:
    parser = argparse.ArgumentParser(description="Talksy ASR accuracy checker")
    parser.add_argument("language", help="BCP-47 locale, e.g. fr-FR, de-DE, it-IT, es-ES")
    parser.add_argument("course_file", type=Path, help="Path to a Talksy course .txt file")
    parser.add_argument("--pass-score", type=float, default=DEFAULT_PASS_SCORE,
                         help=f"Base pass score, 0-100 (default {DEFAULT_PASS_SCORE})")
    parser.add_argument("--recognizer", type=Path,
                        #  default=Path("./TalksyASR/.build/release/TalksyASR"),
                         default=Path("./.build/release/TalksyASR"),
                         help="Path to the built TalksyASR recognizer binary")
    parser.add_argument("--workdir", type=Path, default=None,
                         help="Directory for generated audio files (default: a temp dir)")
    parser.add_argument("--csv", type=Path, default=None,
                         help="Optional path to write full results as CSV")
    parser.add_argument("--keep-audio", action="store_true",
                         help="Don't delete the temp workdir's audio files on exit (ignored with --workdir)")
    parser.add_argument("--rate", type=int, default=50,
                         help="Words-per-minute for `say` TTS generation. `say`'s own default is "
                              "roughly 175-200 wpm depending on voice; try 120-150 for slower, clearer "
                              "audio if you're seeing false-fail ASR mismatches. Omit to use the voice's "
                              "default rate.")
    args = parser.parse_args()

    if not args.course_file.exists():
        sys.exit(f"Course file not found: {args.course_file}")

    lang_prefix = args.language.split("-")[0].lower()
    voices = VOICE_TABLE.get(lang_prefix)
    if not voices:
        sys.exit(f"No VOICE_TABLE entry for language prefix '{lang_prefix}' "
                  f"(from '{args.language}'). Known: {', '.join(VOICE_TABLE)}")

    if not args.recognizer.exists():
        sys.exit(f"Recognizer binary not found at {args.recognizer}\n"
                  f"Build it first — see TalksyASR/README.md")

    course = parse_course_file(args.course_file)
    if not course.lessons:
        sys.exit("No lessons parsed from course file — check the file format.")

    workdir = args.workdir or Path(tempfile.mkdtemp(prefix="talksy_asr_"))
    workdir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    total = passed = skipped = 0

    for lesson in course.lessons:
        # print()
        print(f"  Checking lesson - {lesson.title}")
        # print("  -------------------------------")
        # print()
        for idx, exercise in enumerate(lesson.exercises):
            # print(f"    {idx:3} {exercise.text}")
            total += 1
            flags = effective_flags(course, lesson, exercise)

            if OPT_ALWAYS_PASS in flags:
                skipped += 1
                passed += 1
                results.append({
                    "lesson": lesson.title, "text": exercise.text, "alt_text": exercise.alt_text or "",
                    "recognized": "", "score": "", "threshold": "",
                    "status": "SKIPPED (always-pass-asr)",
                })
                continue

            gender = effective_gender(course, lesson, exercise)
            voice = voices.get(gender, voices[DEFAULT_GENDER])
            audio_path = workdir / f"{safe_filename(lesson.title, str(idx))}.aiff"

            try:
                say_generate(exercise.text, voice, audio_path, rate=args.rate)
            except subprocess.CalledProcessError as e:
                results.append({
                    "lesson": lesson.title, "text": exercise.text, "alt_text": exercise.alt_text or "",
                    "recognized": "", "score": "", "threshold": "",
                    "status": f"ERROR generating audio: {e.stderr.decode(errors='replace') if e.stderr else e}",
                })
                continue

            rec = recognize(args.recognizer, audio_path, args.language)
            if not rec.get("success"):
                results.append({
                    "lesson": lesson.title, "text": exercise.text, "alt_text": exercise.alt_text or "",
                    "recognized": "", "score": "", "threshold": "",
                    "status": f"ERROR recognizing: {rec.get('error')}",
                })
                continue

            recognized_text = rec.get("text", "")
            score = calculate_pronunciation_score(recognized_text, exercise.text, exercise.alt_text)
            threshold = determine_threshold(args.pass_score, flags)
            status = "PASS" if score >= threshold else "FAIL"
            if status == "PASS":
                passed += 1

            results.append({
                "lesson": lesson.title, "text": exercise.text, "alt_text": exercise.alt_text or "",
                "recognized": recognized_text, "score": score, "threshold": round(threshold, 1),
                "status": status,
            })

    failed = [r for r in results if r["status"] == "FAIL"]
    errored = [r for r in results if r["status"].startswith("ERROR")]

    print()
    print("=" * 64)
    print(f"Talksy ASR Check — {args.language} — {args.course_file.name}")
    print("=" * 64)
    rate_desc = f"{args.rate} wpm" if args.rate is not None else "voice default"
    print(f"Pass score: {args.pass_score}  Speech rate: {rate_desc}")
    print(f"Total: {total}  Passed: {passed}  Failed: {len(failed)}  "
          f"Skipped: {skipped}  Errors: {len(errored)}")
    print()

    if failed:
        print("FAILED EXERCISES")
        print("-" * 64)
        for r in failed:
            print(f"[{r['lesson']}]")
            print(f"  target:     {r['text']}")
            if r["alt_text"]:
                print(f"  alt target: {r['alt_text']}")
            print(f"  recognized: {r['recognized']}")
            print(f"  score: {r['score']}  (threshold {r['threshold']})")
            print()

    if errored:
        print("ERRORS (audio generation / recognition failures — not scoring failures)")
        print("-" * 64)
        for r in errored:
            print(f"[{r['lesson']}] {r['text']!r}: {r['status']}")
        print()

    if args.csv:
        write_csv(args.csv, results)
        print(f"Full results written to {args.csv}")

    print(f"Audio files kept in: {workdir}")


if __name__ == "__main__":
    main()
