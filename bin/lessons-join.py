
"""
generate_lessons_json.py

Takes one or more Talksy "lessons text" files (e.g. misc_en.txt, misc_fr.txt, ...)
that all belong to the same course (same prefix before the language suffix) and
generates the numbered lesson JSON files (Lessons/001.json, 002.json, ...) for
that course.

Usage:
    python generate_lessons_json.py misc_en.txt misc_fr.txt misc_de.txt misc_it.txt misc_es.txt
    python generate_lessons_json.py Course/*.txt

Multiple courses can be passed in a single run: files are grouped by their
directory + filename prefix (everything before the trailing "_<lang>.txt"),
and each group gets its own "Lessons" directory + its own 001.json numbering.

--------------------------------------------------------------------------
Text file format (per language)
--------------------------------------------------------------------------

course title: <<course title>>
course description: <<course description>>
course level: "<<level>>"
course targetAgeGroups: <<...>>
course sortOrder: <<...>>
course options: <<...>>

# <<lesson title>>
## <<lesson description>>
## <<lesson options>>          (optional second '##' line)
------------
<<context:>> <<text>>|<<altText>> [<<options>>]
<<context:>> <<text>>|<<altText>> [<<options>>]
...

# <<next lesson title>>
...

Notes:
  - The "course ..." header lines are metadata for courses.json and are
    ignored by this script (a separate script builds courses.json).
  - context, altText and options are all optional on an exercise line.
  - Only the first ('##') line after the lesson title is used as the lesson
    description; a second ('##') line, if present, is used as lesson
    options.
  - Exercise options are only parsed from ONE language (the "reference"
    language - 'en' if present, otherwise whichever language file was
    given first / sorts first) since they are common to every language.
  - Anything in "(...)" on an exercise line is stage direction and is
    stripped out before gender-checking the speaker.
"""

import argparse
import glob
import json
import os
import re
import sys
from collections import OrderedDict, defaultdict

# --------------------------------------------------------------------------
# Character gender lookup - EDIT THIS LIST as the character roster changes.
# Matching is case-insensitive and matches whole words only (so "Marco" in
# "Marco:" matches, but won't accidentally match inside a longer word).
# --------------------------------------------------------------------------
maleCharacters = [
    "Dad",
    "Mark",
    "David",
    "Thomas",
    "Ryan",
    "Marco",
    "Luca",
    "Jake",
    "Jack",
    "Son",
]

femaleCharacters = [
    "Mum",
    "Sophie",
    "Maria",
    "Anna",
    "Lena",
    "Chloe",
    "Mia",
    "Woman",
]

VOICE_OPTION_MALE = "use-male-voice"
VOICE_OPTION_FEMALE = "use-female-voice"

# Preferred reference language for parsing shared (language-agnostic) data
# such as options, and for the gender-of-speaker check.
REFERENCE_LANGUAGE = "en"

FILENAME_RE = re.compile(
    r"^(?P<prefix>.+)_(?P<lang>[A-Za-z]{2,3}(?:-[A-Za-z0-9]+)*)\.txt$"
)

SEPARATOR_RE = re.compile(r"^-{3,}\s*$")


# --------------------------------------------------------------------------
# Low level line parsing
# --------------------------------------------------------------------------

def parse_exercise_line(line):
    """
    Parse a single exercise line of the form:

        context: text | altText [options]

    where context, "| altText" and "[options]" are all optional.
    Returns a dict: {"context": str|None, "text": str,
                      "altText": str|None, "options_raw": str|None}
    """
    working = line.rstrip("\n")

    # 1) Pull out the [options] block first, wherever it is.
    options_raw = None
    m = re.search(r"\[(.*?)\]", working)
    if m:
        options_raw = m.group(1).strip()
        working = working[: m.start()] + working[m.end():]

    # 2) Split off altText on the first '|'
    if "|" in working:
        before, alt = working.split("|", 1)
        alt_text = alt.strip()
        if alt_text == "":
            alt_text = None
    else:
        before = working
        alt_text = None

    # 3) Split off context on the first ':'
    if ":" in before:
        context, text = before.split(":", 1)
        context = context + ":"
        context = context.strip()
        text = text.strip()
        if context == "":
            context = None
    else:
        context = None
        text = before.strip()

    return {
        "context": context,
        "text": text,
        "altText": alt_text,
        "options_raw": options_raw,
    }


def clean_options(raw):
    """
    Turn a raw options string (e.g. ".use-male-voice" or
    ".use-male-voice, .repeat" or "[.use-male-voice]") into a clean list
    of option strings, e.g. ["use-male-voice"].
    """
    if not raw:
        return []
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if raw.strip() == "":
        return []
    parts = [p.strip() for p in raw.split(",")]
    cleaned = []
    for p in parts:
        p = p.lstrip(".").strip()
        if p:
            cleaned.append(p)
    return cleaned


def has_voice_option(options_list):
    lowered = {o.lower() for o in options_list}
    return VOICE_OPTION_MALE.lower() in lowered or VOICE_OPTION_FEMALE.lower() in lowered


def detect_gender(context):
    """
    Look at a (possibly messy) context/speaker string, strip out any
    "(...)" stage direction, and check the remaining words against the
    maleCharacters / femaleCharacters lists.
    Returns "male", "female" or None.
    """
    if not context:
        return None
    cleaned = re.sub(r"\([^)]*\)", " ", context)
    words = {w.lower() for w in re.findall(r"[A-Za-z']+", cleaned)}

    for name in maleCharacters:
        if name.lower() in words:
            print(words,  "male")
            return "male"
    for name in femaleCharacters:
        if name.lower() in words:
            print(words,  "female")
            return "female"
    return None


# --------------------------------------------------------------------------
# Lesson text file parsing
# --------------------------------------------------------------------------

def parse_lesson_file(path):
    """
    Parse one language's lesson text file into a list of lesson dicts:
        {"title": str, "description": str, "options_raw": str|None,
         "exercises": [ {context, text, altText, options_raw}, ... ]}
    The leading "course ..." metadata block is skipped.
    """
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    lessons = []
    i = 0
    n = len(lines)

    # Skip everything before the first lesson heading ("# ...")
    while i < n and not lines[i].lstrip().startswith("# "):
        i += 1

    current = None
    while i < n:
        raw_line = lines[i].rstrip("\n")
        stripped = raw_line.lstrip()

        if stripped.startswith("# "):
            if current is not None:
                lessons.append(current)
            current = {
                "title": stripped[2:].strip(),
                "description": "",
                "options_raw": None,
                "exercises": [],
            }
            i += 1

            # Up to two consecutive '##' lines: description, then options.
            hash_count = 0
            while i < n and lines[i].lstrip().startswith("##"):
                content = lines[i].lstrip()[2:].strip()
                if hash_count == 0:
                    current["description"] = content
                elif hash_count == 1:
                    current["options_raw"] = content
                hash_count += 1
                i += 1

            # Skip blank lines before the separator.
            while i < n and lines[i].strip() == "":
                i += 1

            # Skip the "----" separator line if present.
            if i < n and SEPARATOR_RE.match(lines[i].strip()):
                i += 1
            continue

        if stripped == "":
            i += 1
            continue

        # Otherwise: an exercise line for the current lesson.
        if current is None:
            # Stray content before any lesson heading - ignore.
            i += 1
            continue

        current["exercises"].append(parse_exercise_line(raw_line))
        i += 1

    if current is not None:
        lessons.append(current)

    return lessons


# --------------------------------------------------------------------------
# Grouping input files into courses (by directory + filename prefix)
# --------------------------------------------------------------------------

def group_files_by_course(filepaths):
    """
    Returns: { (directory, prefix): { lang: filepath, ... }, ... }
    """
    groups = defaultdict(dict)
    for path in filepaths:
        directory, filename = os.path.split(path)
        m = FILENAME_RE.match(filename)
        if not m:
            print(f"WARNING: skipping '{path}' - filename doesn't match "
                  f"'<prefix>_<lang>.txt'", file=sys.stderr)
            continue
        prefix = m.group("prefix")
        lang = m.group("lang")
        key = (directory, prefix)
        if lang in groups[key]:
            print(f"WARNING: multiple files for language '{lang}' in "
                  f"course '{prefix}' - overwriting {groups[key][lang]} "
                  f"with {path}", file=sys.stderr)
        groups[key][lang] = path
    return groups


# --------------------------------------------------------------------------
# Building the lesson JSON for one course
# --------------------------------------------------------------------------

def build_course_lessons(course_key, lang_files):
    directory, prefix = course_key
    langs = sorted(lang_files.keys())

    parsed = {lang: parse_lesson_file(path) for lang, path in lang_files.items()}

    ref_lang = REFERENCE_LANGUAGE if REFERENCE_LANGUAGE in parsed else langs[0]

    lesson_counts = {lang: len(lessons) for lang, lessons in parsed.items()}
    ref_count = lesson_counts[ref_lang]
    for lang, count in lesson_counts.items():
        if count != ref_count:
            print(f"WARNING [{prefix}]: language '{lang}' has {count} "
                  f"lessons but reference language '{ref_lang}' has "
                  f"{ref_count}", file=sys.stderr)

    out_dir = os.path.join(directory, "Lessons")
    os.makedirs(out_dir, exist_ok=True)

    lesson_json_list = []

    for lesson_idx in range(ref_count):
        title = {}
        description = {}

        for lang in langs:
            if lesson_idx >= len(parsed[lang]):
                continue
            lesson = parsed[lang][lesson_idx]
            title[lang] = lesson["title"]
            description[lang] = lesson["description"]

        ref_lesson = parsed[ref_lang][lesson_idx]
        lesson_options = clean_options(ref_lesson.get("options_raw"))

        ex_counts = {}
        for lang in langs:
            if lesson_idx < len(parsed[lang]):
                ex_counts[lang] = len(parsed[lang][lesson_idx]["exercises"])
        ref_ex_count = ex_counts.get(ref_lang, 0)
        for lang, count in ex_counts.items():
            if count != ref_ex_count:
                print(f"WARNING [{prefix}] lesson {lesson_idx + 1} "
                      f"('{ref_lesson['title']}'): language '{lang}' has "
                      f"{count} exercises but reference language "
                      f"'{ref_lang}' has {ref_ex_count}", file=sys.stderr)

        exercises_json = []
        for ex_idx in range(ref_ex_count):
            text_map = {}
            alt_map = {}
            context_map = {}

            for lang in langs:
                lessons_for_lang = parsed[lang]
                if lesson_idx >= len(lessons_for_lang):
                    continue
                exs = lessons_for_lang[lesson_idx]["exercises"]
                if ex_idx >= len(exs):
                    continue
                ex = exs[ex_idx]
                text_map[lang] = ex["text"]
                if ex["altText"]:
                    alt_map[lang] = ex["altText"]
                context_map[lang] = ex["context"]

            # Languages that actually have this exercise at all (the
            # ground truth set - context_map/alt_map are only populated
            # for languages where the corresponding field was truthy, so
            # they can't be used on their own to find "missing" languages).
            languages_with_exercise = list(text_map.keys())

            # Warn if context is present for some languages but not others.
            present = [l for l in languages_with_exercise if context_map.get(l)]
            missing = [l for l in languages_with_exercise if not context_map.get(l)]
            if present and missing:
                print(f"WARNING [{prefix}] lesson {lesson_idx + 1} "
                      f"exercise {ex_idx + 1}: context present for "
                      f"{present} but missing for {missing}", file=sys.stderr)

            # Warn if altText is present for some languages but not others.
            alt_present = [l for l in languages_with_exercise if alt_map.get(l)]
            alt_missing = [l for l in languages_with_exercise if not alt_map.get(l)]
            if alt_present and alt_missing:
                print(f"WARNING [{prefix}] lesson {lesson_idx + 1} "
                      f"exercise {ex_idx + 1}: altText present for "
                      f"{alt_present} but missing for {alt_missing}", file=sys.stderr)

            # Options are only parsed from the reference language.
            ref_exs = parsed[ref_lang][lesson_idx]["exercises"]
            ref_ex = ref_exs[ex_idx] if ex_idx < len(ref_exs) else None
            options_list = clean_options(ref_ex["options_raw"]) if ref_ex else []

            # Gender-of-speaker check: only look at "en" context if we have
            # it, otherwise fall back to the reference language's context.
            gender_context = context_map.get("en") or (ref_ex["context"] if ref_ex else None)
            if gender_context and not has_voice_option(options_list):
                gender = detect_gender(gender_context)
                if gender == "male":
                    options_list.append(VOICE_OPTION_MALE)
                elif gender == "female":
                    options_list.append(VOICE_OPTION_FEMALE)

            # context is only included per-language when actually present
            # (e.g. a stage-direction-only line has no speaker/context).
            context_out = {l: c for l, c in context_map.items() if c}

            exercise_entry = OrderedDict()
            exercise_entry["type"] = "practice"
            if context_out:
                exercise_entry["context"] = context_out
            exercise_entry["text"] = text_map
            if alt_map:
                exercise_entry["altText"] = alt_map
            exercise_entry["options"] = options_list

            exercises_json.append(exercise_entry)

        lesson_entry = OrderedDict()
        lesson_entry["title"] = title
        lesson_entry["description"] = description
        lesson_entry["options"] = lesson_options
        lesson_entry["exercises"] = exercises_json
        lesson_entry["vocabulary"] = []

        lesson_json_list.append(lesson_entry)

    # Write out numbered files: 001.json, 002.json, ...
    for i, lesson_entry in enumerate(lesson_json_list, start=1):
        out_path = os.path.join(out_dir, f"{i:03d}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(lesson_entry, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"Wrote {out_path}")

    return len(lesson_json_list)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def expand_paths(args):
    paths = []
    for a in args:
        matches = glob.glob(a)
        if matches:
            paths.extend(matches)
        else:
            paths.append(a)
    return paths


def main():
    parser = argparse.ArgumentParser(
        description="Generate numbered lesson JSON files from lesson text files."
    )
    parser.add_argument(
        "files", nargs="+",
        help="One or more lesson text files (e.g. misc_en.txt misc_fr.txt ...). "
             "Glob patterns are also accepted."
    )
    args = parser.parse_args()

    filepaths = expand_paths(args.files)
    filepaths = [p for p in filepaths if os.path.isfile(p)]
    if not filepaths:
        print("No valid input files found.", file=sys.stderr)
        sys.exit(1)

    groups = group_files_by_course(filepaths)
    if not groups:
        print("No files matched the '<prefix>_<lang>.txt' naming pattern.",
              file=sys.stderr)
        sys.exit(1)

    for course_key, lang_files in groups.items():
        directory, prefix = course_key
        langs = sorted(lang_files.keys())
        print(f"\n== Course '{prefix}' ({directory or '.'}) - languages: {langs} ==")
        count = build_course_lessons(course_key, lang_files)
        print(f"   {count} lesson(s) written.")


if __name__ == "__main__":
    main()
