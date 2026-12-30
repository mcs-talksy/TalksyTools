
"""
generate_lessons_text.py

Generates a plain-text lessons file for one or more languages from a Talksy
course directory.

Usage:
    python3 generate_lessons_text.py <course_dir> [lang_code ...]

Arguments:
    course_dir   Path to a course directory. Must contain a courses.json file
                 and a Lessons/ subdirectory of lesson JSON files.
    lang_code    Zero or more BCP-47 language codes (e.g. en fr de it es).
                 If omitted, every language found in courses.json (both
                 nativeLanguage and learningLanguage entries across all
                 course objects) is used.

Output:
    For each requested language code <lang>, writes <course_dir>/<lang>.txt

Expected input layout:

    Course/
      courses.json
      Lessons/
        001-lesson1.json
        002-lesson2.json
        ...

courses.json is a JSON array of course objects (see Talksy course schema).
Each lesson file is a JSON object with "title", "description", "options"
(optional), and "exercises" (a list of exercise objects, each with "type",
"text", optional "altText", optional "context", optional "options").

Lesson files are processed in filename order (e.g. 001-, 002-, ...), so name
them with a numeric prefix to control ordering.

Output format (per language file):

    course title: <course title>
    course description: <course description>
    course level: <course level>
    course targetAgeGroups: <course targetAgeGroups>
    course sortOrder: <course sortOrder>
    course options: <course options>

    # <lesson title>
    ## <lesson description>
    ## <lesson options>
    ------------
    <context for exercise 1:> <exercise 1 text> <exercise 1 altText> <exercise 1 options>
    <context for exercise 2:> <exercise 2 text> <exercise 2 altText> <exercise 2 options>
    ...

    # <next lesson title>
    ...

Field omission rules:
    - Course/lesson/exercise "options" are only printed if present and
      non-empty in the source file. An empty or missing options list means
      the "course options:" / "## " options line / trailing options on an
      exercise line is omitted entirely (no placeholder, no empty brackets).
    - Lesson "description" is only printed (as a "## " line) if present and
      non-empty for the target language.
    - Exercise "context" is only printed (as a leading "<context>:" prefix)
      if present and non-empty for that exercise. Context is plain text in
      the lesson JSON (not per-language) unless the lesson author makes it
      a per-language dict; both forms are supported.
    - Exercise "altText" is only appended if present and non-empty for the
      target language.
    - If a course, lesson, or exercise has no translation at all for a
      requested language code, that field is simply left blank (not "N/A",
      not a placeholder).
"""

import argparse
import json
import sys
from pathlib import Path


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_localized(field, lang_code):
    """
    Given a field that may be:
      - a dict keyed by language code (e.g. {"en": "...", "fr": "..."})
      - a plain string (language-independent)
      - missing / None
    return the string for lang_code, or "" if not present.
    """
    if field is None:
        return ""
    if isinstance(field, dict):
        value = field.get(lang_code, "")
        return value if value else ""
    if isinstance(field, str):
        return field
    return ""


def format_options(options):
    """
    Return a printable representation of an options list, or "" if the
    list is missing/empty. Non-empty options are joined with ', '.
    """
    if not options:
        return ""
    return ", ".join(str(o) for o in options)


def collect_course_languages(courses):
    """Collect every distinct language code referenced across all course
    entries' nativeLanguage / learningLanguage fields."""
    codes = []
    for course in courses:
        for key in ("nativeLanguage", "learningLanguage"):
            lang = course.get(key)
            if lang and isinstance(lang, dict):
                code = lang.get("code")
                if code and code not in codes:
                    codes.append(code)
    return codes


def pick_course_for_language(courses, lang_code):
    """
    Pick the course entry whose nativeLanguage matches lang_code, since
    title/description in courses.json are written in the native language.
    Falls back to the first course entry if no exact match is found, so the
    script still produces output (with blank title/description as
    appropriate) rather than failing.
    """
    for course in courses:
        native = course.get("nativeLanguage", {})
        if native.get("code") == lang_code:
            return course
    return courses[0] if courses else None


def build_lesson_block(lesson, lang_code):

    lines = []

    title = get_localized(lesson.get("title"), lang_code)
    lines.append(f"# {title}")

    description = get_localized(lesson.get("description"), lang_code)
    if description:
        lines.append(f"## {description}")

    lesson_options = format_options(lesson.get("options"))
    if lesson_options:
        lines.append(f"## {lesson_options}")

    lines.append("--------")

    for exercise in lesson.get("exercises", []):

        line = ""

        context = get_localized(exercise.get("context"), lang_code)
        if context:
            line += context + " "

        line += get_localized(exercise.get("text"), lang_code)

        alt_text = get_localized(exercise.get("altText"), lang_code)
        if alt_text:
            line += " | " + alt_text

        exercise_options = format_options(exercise.get("options"))
        if exercise_options:
            line += " [" + exercise_options + "]"

        lines.append(line)

    return "\n".join(lines)


def generate_for_language(course_dir: Path, lessons_dir: Path, courses, lang_code: str) -> str:
    course = pick_course_for_language(courses, lang_code)

    out_lines = []

    title = get_localized(course.get("title"), lang_code) if course else ""
    description = get_localized(course.get("description"), lang_code) if course else ""
    level = course.get("level", "") if course else ""
    target_age_groups = course.get("targetAgeGroups", []) if course else []
    sort_order = course.get("sortOrder", "") if course else ""
    course_options = format_options(course.get("options")) if course else ""

    out_lines.append(f"course title: {title}")
    out_lines.append(f"course description: {description}")
    out_lines.append(f"course level: {level}")
    out_lines.append(f"course targetAgeGroups: {', '.join(target_age_groups) if target_age_groups else ''}")
    out_lines.append(f"course sortOrder: {sort_order}")
    out_lines.append(f"course options: {course_options}")
    out_lines.append("")

    lesson_files = sorted(
        p for p in lessons_dir.glob("*.json") if p.is_file()
    )

    blocks = []
    for lesson_path in lesson_files:
        lesson = load_json(lesson_path)
        blocks.append(build_lesson_block(lesson, lang_code))

    out_lines.append("\n\n".join(blocks))

    return "\n".join(out_lines).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(
        description="Generate per-language plain-text lesson files from a Talksy course directory."
    )
    parser.add_argument("course_dir", type=str, help="Path to the course directory (contains courses.json and Lessons/)")
    parser.add_argument(
        "lang_codes",
        type=str,
        nargs="*",
        help="Optional list of BCP-47 language codes (e.g. en fr de it es). "
             "If omitted, all languages found in courses.json are used.",
    )

    args = parser.parse_args()

    course_dir = Path(args.course_dir).expanduser().resolve()
    courses_path = course_dir / "courses.json"
    lessons_dir = course_dir / "Lessons"

    if not course_dir.is_dir():
        print(f"Error: course directory not found: {course_dir}", file=sys.stderr)
        sys.exit(1)
    if not courses_path.is_file():
        print(f"Error: courses.json not found in {course_dir}", file=sys.stderr)
        sys.exit(1)
    if not lessons_dir.is_dir():
        print(f"Error: Lessons directory not found in {course_dir}", file=sys.stderr)
        sys.exit(1)

    courses = load_json(courses_path)
    if not isinstance(courses, list) or not courses:
        print("Error: courses.json must contain a non-empty JSON array", file=sys.stderr)
        sys.exit(1)

    lang_codes = args.lang_codes if args.lang_codes else collect_course_languages(courses)

    if not lang_codes:
        print("Error: no language codes given and none found in courses.json", file=sys.stderr)
        sys.exit(1)

    for lang_code in lang_codes:
        content = generate_for_language(course_dir, lessons_dir, courses, lang_code)
        out_path = course_dir / f"{lang_code}.txt"
        out_path.write_text(content, encoding="utf-8")
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
