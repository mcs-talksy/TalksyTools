
"""
generate_course_docs.py

Generate nicely formatted Word documents from Talksy course directories.

Usage:
    python generate_course_docs.py <courseDir> [--native <lang>] [--learning <lang,lang,...>]

Examples:
    python generate_course_docs.py ./MyCoursesDir
    python generate_course_docs.py ./MyCoursesDir --native fr
    python generate_course_docs.py ./MyCoursesDir --native en --learning fr,de

Defaults:
    --native    en
    --learning  all learning languages found in courses.json for the given native

Directory structure expected:
    <courseDir>/
        courses.json
        Lessons/
            001.json
            002.json
            ...   (loaded in alphabetical order)

Output:
    <courseDir>/output/<Title>_<NativeLang>_<LearningLang>.docx
"""

import argparse
import json
import os
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor, Inches, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


# ── Colours ────────────────────────────────────────────────────────────────────
C_ACCENT        = RGBColor(0x2E, 0x6D, 0xB4)   # header blue
C_ACCENT_LIGHT  = "EBF2FB"                      # header background tint (hex, for shading)
C_LEARNING      = RGBColor(0x1A, 0x5E, 0xA8)   # learning-language sentence
C_NATIVE        = RGBColor(0x4A, 0x4A, 0x4A)   # native-language sentence (dark grey)
C_CONTEXT       = RGBColor(0x7A, 0x7A, 0x7A)   # context label (mid grey)
C_DIVIDER       = "C8D8EC"                      # thin rule colour (hex)
C_LESSON_BG     = "F7F9FD"                      # lesson header background
C_ACCENT_HEX    = "2E6DB4"                      # accent blue (hex for borders/shading)
C_LESSON_NUM    = RGBColor(0xC0, 0xD0, 0xE8)   # pale lesson number


# ── Language metadata ──────────────────────────────────────────────────────────
LANG_META = {
    "en": {"flag": "🇬🇧", "label": "English"},
    "fr": {"flag": "🇫🇷", "label": "French"},
    "de": {"flag": "🇩🇪", "label": "German"},
    "it": {"flag": "🇮🇹", "label": "Italian"},
    "es": {"flag": "🇪🇸", "label": "Spanish"},
}

AGE_LABELS = {
    "junior":   "Junior",
    "teenager": "Teenager",
    "adult":    "Adult",
    "senior":   "Senior",
}


# ── Low-level XML helpers ──────────────────────────────────────────────────────

def set_para_shading(para, fill_hex):
    """Set paragraph background shading colour."""
    pPr = para._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"),   "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"),  fill_hex)
    pPr.append(shd)


def set_para_border(para, sides):
    """
    Add paragraph borders.
    sides = dict of side -> (color_hex, size_eighths, space)
    e.g. {"bottom": ("C8D8EC", 4, 1), "start": ("2E6DB4", 12, 4)}
    """
    pPr  = para._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    for side, (colour, size, space) in sides.items():
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"),   "single")
        el.set(qn("w:sz"),    str(size))
        el.set(qn("w:space"), str(space))
        el.set(qn("w:color"), colour)
        pBdr.append(el)
    pPr.insert(0, pBdr)


def set_para_indent(para, left_twips=0, right_twips=0):
    """Set paragraph indentation in twips."""
    pPr = para._p.get_or_add_pPr()
    ind = OxmlElement("w:ind")
    if left_twips:
        ind.set(qn("w:left"), str(left_twips))
    if right_twips:
        ind.set(qn("w:right"), str(right_twips))
    pPr.append(ind)


def set_para_spacing(para, before=0, after=0, line=None):
    """Set paragraph spacing (in twips). line is line spacing in twips."""
    pPr = para._p.get_or_add_pPr()
    spc = OxmlElement("w:spacing")
    spc.set(qn("w:before"), str(before))
    spc.set(qn("w:after"),  str(after))
    if line:
        spc.set(qn("w:line"),     str(line))
        spc.set(qn("w:lineRule"), "auto")
    pPr.append(spc)


def add_run(para, text, *, bold=False, italic=False, colour=None, size_pt=None, font="Arial"):
    run = para.add_run(text)
    run.bold   = bold
    run.italic = italic
    run.font.name = font
    if colour:
        run.font.color.rgb = colour
    if size_pt:
        run.font.size = Pt(size_pt)
    return run


# ── Document-level helpers ─────────────────────────────────────────────────────

def add_rule(doc, colour_hex=C_DIVIDER, thickness=4, before=0, after=0):
    """Append a paragraph that renders as a horizontal rule via bottom border."""
    p = doc.add_paragraph()
    set_para_spacing(p, before=before, after=after)
    set_para_border(p, {"bottom": (colour_hex, thickness, 1)})
    return p


def add_spacer(doc, after_pt=6):
    p = doc.add_paragraph()
    set_para_spacing(p, before=0, after=int(after_pt * 20))
    return p


# ── Course header ──────────────────────────────────────────────────────────────

def build_course_header(doc, course, native_lang, learning_lang):
    n = LANG_META.get(native_lang,   {"flag": "", "label": native_lang})
    l = LANG_META.get(learning_lang, {"flag": "", "label": learning_lang})

    age_label = " · ".join(
        AGE_LABELS.get(g, g) for g in (course.get("targetAgeGroups") or [])
    )

    # Language bar: 🇬🇧 English  →  🇫🇷 French
    p = doc.add_paragraph()
    set_para_spacing(p, before=0, after=120)
    add_run(p,
            f"{n['flag']} {n['label']}   →   {l['flag']} {l['label']}",
            bold=True, colour=C_ACCENT, size_pt=11)

    # Course title with left accent bar + light background
    p = doc.add_paragraph()
    set_para_spacing(p, before=60, after=120)
    set_para_shading(p, C_ACCENT_LIGHT)
    set_para_border(p, {"start": (C_ACCENT_HEX, 18, 6)})
    set_para_indent(p, left_twips=160)
    add_run(p, course.get("title", ""), bold=True, colour=C_ACCENT, size_pt=26)

    # Description
    desc = course.get("description", "")
    if desc:
        p = doc.add_paragraph()
        set_para_spacing(p, before=80, after=120)
        add_run(p, desc, italic=True, colour=C_NATIVE, size_pt=13)

    # Level + age chips
    level = course.get("level", "")
    p = doc.add_paragraph()
    set_para_spacing(p, before=80, after=200)
    if level:
        add_run(p, f" {level} ", bold=True, colour=C_ACCENT, size_pt=10)
    if age_label:
        add_run(p, f"    {age_label}", colour=C_CONTEXT, size_pt=10)

    # Thick accent rule
    add_rule(doc, colour_hex=C_ACCENT_HEX, thickness=12, before=0, after=160)


# ── Lesson header ──────────────────────────────────────────────────────────────

def build_lesson_header(doc, lesson, index, native_lang, learning_lang):
    title = (
        (lesson.get("title") or {}).get(native_lang)
        or (lesson.get("title") or {}).get(learning_lang)
        or ""
    ).strip()

    desc = ((lesson.get("description") or {}).get(native_lang) or "").strip()

    # Number + title row
    p = doc.add_paragraph()
    set_para_spacing(p, before=240, after=60)
    set_para_shading(p, C_LESSON_BG)
    set_para_border(p, {
        "start":  (C_ACCENT_HEX, 10, 4),
        "bottom": (C_DIVIDER,     2, 1),
    })
    set_para_indent(p, left_twips=100)
    add_run(p, f"{index:02d}  ", bold=True, colour=C_LESSON_NUM, size_pt=12)
    add_run(p, title,           bold=True, colour=C_ACCENT,      size_pt=14)

    # Description
    if desc:
        p = doc.add_paragraph()
        set_para_spacing(p, before=40, after=100)
        set_para_indent(p, left_twips=100)
        add_run(p, desc, italic=True, colour=C_CONTEXT, size_pt=11)

    # Thin rule + breathing room before exercises
    add_rule(doc, colour_hex=C_ACCENT_HEX, thickness=4, before=80, after=140)


# ── Exercise block ─────────────────────────────────────────────────────────────

def build_exercise(doc, exercise, native_lang, learning_lang):
    context_text  = (
        (exercise.get("context") or {}).get(native_lang)
        or (exercise.get("context") or {}).get(learning_lang)
        or ""
    ).strip()
    learning_text = ((exercise.get("text") or {}).get(learning_lang) or "").strip()
    native_text   = ((exercise.get("text") or {}).get(native_lang)   or "").strip()

    # Context label (small, bold, grey)
    if context_text:
        p = doc.add_paragraph()
        set_para_spacing(p, before=100, after=20)
        set_para_indent(p, left_twips=360)
        add_run(p, context_text, bold=True, colour=C_CONTEXT, size_pt=9)

    # Learning-language sentence (blue, slightly larger)
    if learning_text:
        p = doc.add_paragraph()
        set_para_spacing(p, before=0 if context_text else 100, after=20)
        set_para_indent(p, left_twips=360)
        add_run(p, learning_text, colour=C_LEARNING, size_pt=13)

    # Native-language sentence (dark grey, slightly smaller)
    if native_text:
        p = doc.add_paragraph()
        set_para_spacing(p, before=0, after=80)
        set_para_indent(p, left_twips=360)
        add_run(p, native_text, colour=C_NATIVE, size_pt=10)


def add_exercise_divider(doc):
    p = doc.add_paragraph()
    set_para_spacing(p, before=20, after=20)
    set_para_indent(p, left_twips=360)
    set_para_border(p, {"bottom": (C_DIVIDER, 2, 1)})


# ── Main document builder ──────────────────────────────────────────────────────

def build_document(course, lessons, native_lang, learning_lang):
    doc = Document()

    # Page size: A4 with narrow-ish margins
    section = doc.sections[0]
    section.page_width  = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin    = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin   = Cm(2.0)
    section.right_margin  = Cm(2.0)

    # Default paragraph style: Arial 11pt
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(11)

    build_course_header(doc, course, native_lang, learning_lang)

    for lesson_idx, lesson in enumerate(lessons):
        build_lesson_header(doc, lesson, lesson_idx + 1, native_lang, learning_lang)

        exercises = [
            ex for ex in (lesson.get("exercises") or [])
            if ex.get("type") == "practice"
        ]

        for ex_idx, exercise in enumerate(exercises):
            build_exercise(doc, exercise, native_lang, learning_lang)
            if ex_idx < len(exercises) - 1:
                add_exercise_divider(doc)

        add_spacer(doc, after_pt=8)

        if lesson_idx < len(lessons) - 1:
            add_rule(doc, colour_hex=C_DIVIDER, thickness=6, before=0, after=80)

    return doc


# ── File helpers ───────────────────────────────────────────────────────────────

def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_lessons(lessons_dir):
    p = Path(lessons_dir)
    if not p.is_dir():
        return []
    files = sorted(p.glob("*.json"))
    return [load_json(f) for f in files]


# ── CLI ────────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate course Word documents from a Talksy course directory."
    )
    parser.add_argument("course_dir", help="Path to course directory")
    parser.add_argument("--native",   default="en",
                        help="Native language code (default: en)")
    parser.add_argument("--learning", default=None,
                        help="Comma-separated learning language codes (default: all)")
    return parser.parse_args()


def main():
    args = parse_args()
    course_dir = Path(args.course_dir)

    if not course_dir.is_dir():
        print(f"Error: directory not found: {course_dir}", file=sys.stderr)
        sys.exit(1)

    courses_path = course_dir / "courses.json"
    if not courses_path.exists():
        print(f"Error: courses.json not found in {course_dir}", file=sys.stderr)
        sys.exit(1)

    all_courses  = load_json(courses_path)
    native_lang  = args.native

    # Filter to courses matching the native language
    matching = [
        c for c in all_courses
        if (c.get("nativeLanguage") or {}).get("code") == native_lang
    ]
    if not matching:
        print(f"Error: no courses found for native language '{native_lang}'", file=sys.stderr)
        sys.exit(1)

    # Determine learning languages
    available = list(dict.fromkeys(
        (c.get("learningLanguage") or {}).get("code")
        for c in matching
        if (c.get("learningLanguage") or {}).get("code")
    ))

    if args.learning:
        requested = [l.strip() for l in args.learning.split(",")]
        target_langs = []
        for l in requested:
            if l in available:
                target_langs.append(l)
            else:
                print(f"Warning: no course for native={native_lang} learning={l}, skipping.")
    else:
        target_langs = available

    if not target_langs:
        print("Error: no valid learning languages to process.", file=sys.stderr)
        sys.exit(1)

    # Load lessons (shared across all language pairs)
    lessons_dir = course_dir / "Lessons"
    lessons     = load_lessons(lessons_dir)
    print(f"Loaded {len(lessons)} lesson(s) from {lessons_dir}")

    # Output directory
    out_dir = course_dir / "output"
    out_dir.mkdir(exist_ok=True)

    # Generate one document per language pair
    for learning_lang in target_langs:
        course = next(
            (c for c in matching
             if (c.get("learningLanguage") or {}).get("code") == learning_lang),
            None
        )
        if not course:
            continue

        n_label  = LANG_META.get(native_lang,   {}).get("label", native_lang)
        l_label  = LANG_META.get(learning_lang, {}).get("label", learning_lang)
        title    = course.get("title", "Course")
        safe_title = "".join(c for c in title if c.isalnum() or c in " _-").strip().replace(" ", "_")
        filename = f"{safe_title}_{n_label}_{l_label}.docx"
        out_path = out_dir / filename

        print(f"Generating: {native_lang} → {learning_lang}  ({title})")
        doc = build_document(course, lessons, native_lang, learning_lang)
        doc.save(out_path)
        print(f"  ✓  Saved → {out_path}")

    print("\nDone.")


if __name__ == "__main__":
    main()
