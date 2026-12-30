
"""
lesson_viewer.py

Display a lessons file with wordlist words highlighted in green.

Usage:
    python lesson_viewer.py --wordlists wl1.txt wl2.txt --lessons lessons.txt

Lesson file format:
    Title
    -----------   (any run of dashes)
    Lesson text...
                  (blank line between lessons)
"""

import argparse
import re
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import (
    QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor
)
from PyQt6.QtWidgets import QApplication, QMainWindow, QTextEdit, QStatusBar


# ---------------------------------------------------------------------------
# Colours / styles
# ---------------------------------------------------------------------------

BG_COLOUR         = "#ffffff"   # white background (VS Code Light)
TEXT_COLOUR       = "#000000"   # black body text
TITLE_COLOUR      = "#0070c1"   # VS Code blue
SEPARATOR_COLOUR  = "#000000"   # Black
HIGHLIGHT_FG      = "#22813d"   # green text for wordlist matches
FONT_FAMILY       = "Courier New"
FONT_SIZE_BODY    = 16
FONT_SIZE_TITLE   = 16


# ---------------------------------------------------------------------------
# Word-list loading
# ---------------------------------------------------------------------------

def plural_variants(word: str) -> set[str]:
    """Return common plural/singular variants for a word or phrase.

    Operates on the last token so multi-word phrases are handled correctly
    (e.g. "sitting room" -> "sitting rooms").  Ported from wordlist_monitor.py.
    """
    variants: set[str] = {word}
    tokens = word.rsplit(" ", 1)
    prefix = tokens[0] + " " if len(tokens) == 2 else ""
    w = tokens[-1]

    # singular -> plural
    if re.search(r"(s|x|z|ch|sh)$", w):
        variants.add(prefix + w + "es")
    elif re.search(r"[^aeiou]y$", w):
        variants.add(prefix + w[:-1] + "ies")
    elif re.search(r"fe?$", w):
        stem = w[:-2] if w.endswith("fe") else w[:-1]
        variants.add(prefix + stem + "ves")
    elif not w.endswith("s"):
        variants.add(prefix + w + "s")

    # plural -> singular
    if w.endswith("ies"):
        variants.add(prefix + w[:-3] + "y")
    if w.endswith("ves"):
        variants.add(prefix + w[:-3] + "f")
        variants.add(prefix + w[:-3] + "fe")
    if w.endswith("es") and not w.endswith("ies"):
        variants.add(prefix + w[:-2])
        variants.add(prefix + w[:-1])
    if w.endswith("s") and not w.endswith("ss"):
        variants.add(prefix + w[:-1])

    return variants


def load_wordlists(paths: list[str]) -> tuple[set[str], int, int]:
    """Return (expanded_word_set, max_phrase_word_count, original_entry_count).

    The expanded set includes plural/singular variants of every entry so that
    e.g. "cat" in the wordlist also matches "cats" in the lesson text.
    """
    base: set[str] = set()
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                entry = line.strip().lower()
                if entry:
                    base.add(entry)

    expanded: set[str] = set()
    for entry in base:
        expanded.update(plural_variants(entry))

    max_len = max((len(e.split()) for e in expanded), default=1)
    return expanded, max_len, len(base)


# ---------------------------------------------------------------------------
# Lesson parsing
# ---------------------------------------------------------------------------

SEPARATOR_RE = re.compile(r"^-{3,}\s*$")


def parse_lessons(path: str) -> list[dict]:
    """
    Returns list of {"title": str, "separator": str, "lines": [str]}
    Preserves the original separator string so the display looks identical.
    """
    lessons = []
    with open(path, encoding="utf-8") as f:
        raw_lines = f.readlines()

    i = 0
    n = len(raw_lines)

    while i < n:
        # Skip leading blank lines
        while i < n and raw_lines[i].strip() == "":
            i += 1
        if i >= n:
            break

        title = raw_lines[i].rstrip()
        i += 1

        # Separator
        separator = ""
        if i < n and SEPARATOR_RE.match(raw_lines[i].strip()):
            separator = raw_lines[i].rstrip()
            i += 1
        else:
            continue  # malformed – skip

        # Body lines until blank line or EOF
        body = []
        while i < n and raw_lines[i].strip() != "":
            body.append(raw_lines[i].rstrip())
            i += 1

        lessons.append({"title": title, "separator": separator, "lines": body})

    return lessons


# ---------------------------------------------------------------------------
# Rendering into QTextEdit
# ---------------------------------------------------------------------------

def make_char_fmt(colour: str, bg: str | None = None,
                  bold: bool = False, size: int = FONT_SIZE_BODY) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(colour))
    if bg:
        fmt.setBackground(QColor(bg))
    font = QFont(FONT_FAMILY, size)
    font.setBold(bold)
    fmt.setFont(font)
    return fmt


def make_block_fmt(top_margin: int = 0, bottom_margin: int = 0) -> QTextBlockFormat:
    fmt = QTextBlockFormat()
    fmt.setTopMargin(top_margin)
    fmt.setBottomMargin(bottom_margin)
    return fmt


def insert_highlighted_line(cursor: QTextCursor, line: str,
                             wordset: set[str], max_phrase_len: int) -> None:
    """
    Insert a single body line, greedy-matching wordlist phrases and
    highlighting them.  Non-matched text uses the normal body format.
    """
    normal_fmt = make_char_fmt(TEXT_COLOUR)
    highlight_fmt = make_char_fmt(HIGHLIGHT_FG, bold=True)

    tokens = re.findall(r"[A-Za-z']+|[^A-Za-z']+", line)
    # Build list of (word_token, original_text_chunk) pairs so we can
    # reconstruct spacing exactly.
    # Strategy: split into word-runs and non-word-runs, attempt greedy
    # phrase matching on the word-runs.

    # Flatten to positional list: each item is (is_word, text)
    parts: list[tuple[bool, str]] = [
        (bool(re.match(r"[A-Za-z']", t)), t) for t in tokens
    ]

    word_positions: list[int] = [i for i, (is_w, _) in enumerate(parts) if is_w]

    matched_part_indices: set[int] = set()
    wi = 0
    while wi < len(word_positions):
        found = False
        for length in range(min(max_phrase_len, len(word_positions) - wi), 0, -1):
            word_part_indices = word_positions[wi:wi + length]
            phrase = " ".join(parts[idx][1].lower() for idx in word_part_indices)
            if phrase in wordset:
                for idx in word_part_indices:
                    matched_part_indices.add(idx)
                wi += length
                found = True
                break
        if not found:
            wi += 1

    # Now write parts with appropriate formatting.
    # For multi-word phrases the inter-word separators sit between matched
    # word parts; include them in the highlight span.
    in_highlight = False
    pending_non_word = ""

    def flush_non_word(text: str, highlighted: bool) -> None:
        if text:
            cursor.insertText(text, highlight_fmt if highlighted else normal_fmt)

    i = 0
    while i < len(parts):
        is_word, text = parts[i]
        if not is_word:
            # Could be space between two highlighted words – defer decision
            pending_non_word += text
            i += 1
            continue

        this_highlighted = i in matched_part_indices
        # Check if the *next* word is also highlighted (to pull in the space)
        next_word_idx = word_positions[word_positions.index(i) + 1] if i in word_positions and word_positions.index(i) + 1 < len(word_positions) else None
        next_highlighted = next_word_idx in matched_part_indices if next_word_idx is not None else False

        if this_highlighted:
            if pending_non_word:
                # If previous word was also highlighted, keep space in highlight
                prev_word_pos = word_positions.index(i) - 1 if word_positions.index(i) > 0 else None
                prev_highlighted = (word_positions[prev_word_pos] in matched_part_indices) if prev_word_pos is not None else False
                flush_non_word(pending_non_word, prev_highlighted)
                pending_non_word = ""
            cursor.insertText(text, highlight_fmt)
        else:
            if pending_non_word:
                flush_non_word(pending_non_word, False)
                pending_non_word = ""
            cursor.insertText(text, normal_fmt)

        i += 1

    if pending_non_word:
        flush_non_word(pending_non_word, False)


def populate(text_edit: QTextEdit, lessons: list[dict],
             wordset: set[str], max_phrase_len: int) -> None:
    """Fill the QTextEdit with all lessons, styled and highlighted."""
    cursor = text_edit.textCursor()
    cursor.beginEditBlock()

    title_fmt     = make_char_fmt(TITLE_COLOUR, bold=True, size=FONT_SIZE_TITLE)
    separator_fmt = make_char_fmt(SEPARATOR_COLOUR)
    normal_fmt    = make_char_fmt(TEXT_COLOUR)
    block_normal  = make_block_fmt(top_margin=0, bottom_margin=2)
    block_title   = make_block_fmt(top_margin=14, bottom_margin=0)
    block_sep     = make_block_fmt(top_margin=0, bottom_margin=4)
    block_gap     = make_block_fmt(top_margin=6, bottom_margin=6)

    for lesson_idx, lesson in enumerate(lessons):
        # Blank spacer between lessons (except before the first)
        if lesson_idx > 0:
            cursor.insertBlock(block_gap, normal_fmt)

        # Title
        cursor.insertBlock(block_title, title_fmt)
        cursor.insertText(lesson["title"], title_fmt)

        # Separator
        cursor.insertBlock(block_sep, separator_fmt)
        cursor.insertText(lesson["separator"], separator_fmt)

        # Body lines
        for line in lesson["lines"]:
            cursor.insertBlock(block_normal, normal_fmt)
            insert_highlighted_line(cursor, line, wordset, max_phrase_len)

    cursor.endEditBlock()


# ---------------------------------------------------------------------------
# Stats helper
# ---------------------------------------------------------------------------

def build_stats(lessons: list[dict], wordset: set[str], max_phrase_len: int, original_count: int) -> str:
    all_text = " ".join(" ".join(l["lines"]) for l in lessons)
    all_tokens = re.findall(r"[a-z']+", all_text.lower())
    unique_tokens = set(all_tokens)

    matched: set[str] = set()
    tokens = list(all_tokens)
    i = 0
    while i < len(tokens):
        found = False
        for length in range(min(max_phrase_len, len(tokens) - i), 0, -1):
            phrase = " ".join(tokens[i:i + length])
            if phrase in wordset:
                matched.add(phrase)
                i += length
                found = True
                break
        if not found:
            i += 1

    return (
        f"  {len(lessons)} lessons  |  "
        f"{len(all_tokens)} total words  |  "
        f"{len(unique_tokens)} unique words  |  "
        f"{len(matched)} wordlist matches  |  "
        f"Wordlist entries: {original_count}"
    )


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class LessonViewer(QMainWindow):
    def __init__(self, lessons: list[dict], wordset: set[str],
                 max_phrase_len: int, stats: str) -> None:
        super().__init__()
        self.setWindowTitle("Lesson Viewer")
        self.resize(860, 700)

        viewer = QTextEdit()
        viewer.setReadOnly(True)
        viewer.setStyleSheet(f"""
            QTextEdit {{
                background-color: {BG_COLOUR};
                color: {TEXT_COLOUR};
                padding: 18px 24px;
                border: none;
            }}
            QScrollBar:vertical {{
                background: #f3f3f3;
                width: 10px;
                border-radius: 5px;
            }}
            QScrollBar::handle:vertical {{
                background: #c2c2c2;
                border-radius: 5px;
                min-height: 20px;
            }}
        """)
        self.setCentralWidget(viewer)

        populate(viewer, lessons, wordset, max_phrase_len)
        viewer.moveCursor(QTextCursor.MoveOperation.Start)

        status = QStatusBar()
        status.setStyleSheet(f"""
            QStatusBar {{
                background: #f3f3f3;
                color: #555555;
                border-top: 1px solid #e0e0e0;
                font-family: {FONT_FAMILY};
                font-size: 11px;
            }}
        """)
        status.showMessage(stats)
        self.setStatusBar(status)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Display a lessons file with wordlist words highlighted."
    )
    parser.add_argument(
        "--wordlists", nargs="+", required=True,
        metavar="FILE", help="One or more word-list files."
    )
    parser.add_argument(
        "--lessons", required=True,
        metavar="FILE", help="Lessons text file."
    )
    args = parser.parse_args()

    wordset, max_phrase_len, original_count = load_wordlists(args.wordlists)
    lessons = parse_lessons(args.lessons)

    if not lessons:
        print("No lessons found in the lessons file.", file=sys.stderr)
        sys.exit(1)

    stats = build_stats(lessons, wordset, max_phrase_len, original_count)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    window = LessonViewer(lessons, wordset, max_phrase_len, stats)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
