
"""
wordlist_monitor.py — Word Coverage Monitor
Usage:
    python word_monitor.py --words words1.txt words2.txt --phrases phrases1.txt phrases2.txt

Arguments:
    --wordlists    One or more word list files (one word per line)
    --phrases      One or more phrase/text files to monitor for word usage
"""

import sys
import re
import argparse
from pathlib import Path
from collections import Counter

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QListWidget, QListWidgetItem, QMenu, QSpinBox,
    QCheckBox, QToolBar, QStatusBar, QSizePolicy, QFrame,
    QSplitter, QAbstractItemView,
)
from PyQt6.QtCore import (
    Qt, QFileSystemWatcher, QTimer, pyqtSignal, QObject,
)
from PyQt6.QtGui import (
    QColor, QFont, QAction, QBrush, QIcon, QKeySequence,
)


# ── Colour palette ────────────────────────────────────────────────────────────
CLR_UNUSED   = QColor("#d11b1b")   # vivid red
CLR_ONCE     = QColor("#dcb415")   # warm orange-brown (readable on white)
CLR_FREQUENT = QColor("#22813d")   # rich green
CLR_DEFAULT  = QColor("#6e7681")   # neutral grey (colour-off mode)
CLR_BG       = QColor("#ffffff")   # pure white
CLR_BG_ALT   = QColor("#f3f3f3")   # VS Code activity-bar grey
CLR_FG       = QColor("#1f1f1f")   # near-black text
CLR_BORDER   = QColor("#e0e0e0ff")   # light divider


# ── Filter constants ──────────────────────────────────────────────────────────
FILTER_ALL       = "all"
FILTER_UNUSED    = "unused"
FILTER_ONCE      = "once"
FILTER_FREQUENT  = "frequent"


def load_words(paths: list[str]) -> list[str]:
    """Load and deduplicate words from one or more files (one word per line)."""
    seen, words = set(), []
    for p in paths:
        try:
            for line in Path(p).read_text(encoding="utf-8").splitlines():
                w = line.strip().lower()
                if w and w not in seen:
                    seen.add(w)
                    words.append(w)
        except OSError as exc:
            print(f"Warning: could not read word file {p!r}: {exc}", file=sys.stderr)
    return words


def plural_variants(word: str) -> set[str]:
    """Return a set of common plural/singular variants for a word or phrase.

    Handles the last token of multi-word phrases ("sitting room" → "sitting rooms").
    Rules applied (first match wins when pluralising):
      • already ends in s/es/ies  → also try singular
      • ends in s/x/z/ch/sh       → add 'es'
      • ends in consonant + y     → replace 'y' with 'ies'
      • ends in f/fe              → replace with 'ves'  (leaf→leaves, knife→knives)
      • otherwise                 → add 's'
    """
    variants: set[str] = {word}

    # Work on just the last token so multi-word phrases are handled correctly
    tokens = word.rsplit(" ", 1)
    prefix = tokens[0] + " " if len(tokens) == 2 else ""
    w = tokens[-1]

    # ── Singular → plural ────────────────────────────────────────────────────
    if re.search(r"(s|x|z|ch|sh)$", w):
        variants.add(prefix + w + "es")
    elif re.search(r"[^aeiou]y$", w):
        variants.add(prefix + w[:-1] + "ies")
    elif re.search(r"fe?$", w):
        stem = w[:-2] if w.endswith("fe") else w[:-1]
        variants.add(prefix + stem + "ves")
    elif not w.endswith("s"):
        variants.add(prefix + w + "s")

    # ── Plural → singular (reverse common patterns) ─────────────────────────
    if w.endswith("ies"):
        variants.add(prefix + w[:-3] + "y")
    if w.endswith("ves"):
        variants.add(prefix + w[:-3] + "f")    # leaves → leaf
        variants.add(prefix + w[:-3] + "fe")   # knives → knife
    if w.endswith("es") and not w.endswith("ies"):
        variants.add(prefix + w[:-2])           # buses → bus
        variants.add(prefix + w[:-1])           # homes → home (strip just s)
    if w.endswith("s") and not w.endswith("ss"):
        variants.add(prefix + w[:-1])           # cats → cat

    return variants


def count_word_usage(words: list[str], phrase_paths: list[str]) -> Counter:
    """Return a Counter mapping each word/phrase to how many times it appears across all phrase files.

    Works for both single words ("dog") and multi-word phrases ("sitting room",
    "lots of") by searching directly in the normalised text rather than tokenising.
    Counts hits for the entry itself plus common plural/singular variants so that
    "cat" in the word list matches "cats" in the text and vice-versa.
    """
    text_parts = []
    for p in phrase_paths:
        try:
            text_parts.append(Path(p).read_text(encoding="utf-8").lower())
        except OSError as exc:
            print(f"Warning: could not read phrase file {p!r}: {exc}", file=sys.stderr)
    combined = " ".join(text_parts)

    counts: Counter = Counter()
    for w in words:
        total = 0
        for variant in plural_variants(w):
            pattern = r"\b" + re.escape(variant) + r"\b"
            total += len(re.findall(pattern, combined))
        counts[w] = total
    return counts


# ── Main window ───────────────────────────────────────────────────────────────
class WordMonitor(QMainWindow):
    def __init__(self, word_paths: list[str], phrase_paths: list[str]):
        super().__init__()
        self.word_paths   = word_paths
        self.phrase_paths = phrase_paths

        self.words: list[str]     = []
        self.counts: Counter      = Counter()
        self.colour_on: bool      = True
        self.active_filter: str   = FILTER_ALL
        self.frequent_threshold   = 3          # configurable

        self._build_ui()
        self._setup_watcher()
        self._reload()

    # ── UI construction ───────────────────────────────────────────────────────
    def _build_ui(self):
        self.setWindowTitle("Word Coverage Monitor")
        self.resize(480, 680)
        self._apply_stylesheet()

        # ── Toolbar ──────────────────────────────────────────────────────────
        tb = QToolBar("Controls")
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { spacing: 6px; padding: 4px 8px; }")
        self.addToolBar(tb)

        # Colour toggle
        self.colour_toggle = QCheckBox("Colour")
        self.colour_toggle.setChecked(True)
        self.colour_toggle.setToolTip("Toggle colour coding on/off")
        self.colour_toggle.stateChanged.connect(self._on_colour_toggle)
        tb.addWidget(self.colour_toggle)

        tb.addSeparator()

        # Threshold spinner
        tb.addWidget(QLabel("Frequent ≥ "))
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(1, 9999)
        self.threshold_spin.setValue(self.frequent_threshold)
        self.threshold_spin.setFixedWidth(64)
        self.threshold_spin.setToolTip("Minimum occurrences to be considered 'frequently used'")
        self.threshold_spin.valueChanged.connect(self._on_threshold_changed)
        tb.addWidget(self.threshold_spin)

        tb.addSeparator()

        # Filter actions in toolbar (quick-access)
        for label, filt in [
            ("All", FILTER_ALL),
            ("Unused", FILTER_UNUSED),
            ("Used ≥1", FILTER_ONCE),
            (f"Frequent", FILTER_FREQUENT),
        ]:
            act = QAction(label, self)
            act.setCheckable(True)
            act.setData(filt)
            act.triggered.connect(lambda checked, f=filt: self._set_filter(f))
            tb.addAction(act)

        self._toolbar_filter_actions = [
            a for a in tb.actions() if a.isCheckable()
        ]
        self._toolbar_filter_actions[0].setChecked(True)

        # ── Legend / live counts ──────────────────────────────────────────────
        legend_bar = QWidget()
        legend_bar.setObjectName("legendBar")
        lh = QHBoxLayout(legend_bar)
        lh.setContentsMargins(10, 5, 10, 5)
        lh.setSpacing(0)

        self._count_labels: dict[str, QLabel] = {}   # category → count label

        entries = [
            (CLR_UNUSED,   FILTER_UNUSED,   "Unused"),
            (CLR_ONCE,     FILTER_ONCE,     "Used ≥ 1×"),
            (CLR_FREQUENT, FILTER_FREQUENT, "Frequent"),
        ]
        for i, (colour, key, text) in enumerate(entries):
            if i > 0:
                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.VLine)
                sep.setStyleSheet(f"color: {CLR_BORDER.name()};")
                lh.addWidget(sep)
                lh.addSpacing(12)

            dot = QLabel("●")
            dot.setStyleSheet(f"color: {colour.name()}; font-size: 15px;")
            lh.addWidget(dot)
            lh.addSpacing(4)

            lbl = QLabel(text)
            lbl.setStyleSheet(f"color: #6e7681; font-size: 12px;")
            lh.addWidget(lbl)
            lh.addSpacing(4)

            count_lbl = QLabel("0")
            count_lbl.setStyleSheet(
                f"color: {colour.name()}; font-size: 12px; font-weight: bold;"
            )
            lh.addWidget(count_lbl)
            lh.addSpacing(12)
            self._count_labels[key] = count_lbl

        # Total
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {CLR_BORDER.name()};")
        lh.addWidget(sep)
        lh.addSpacing(12)
        total_title = QLabel("Total")
        total_title.setStyleSheet("color: #6e7681; font-size: 12px;")
        lh.addWidget(total_title)
        lh.addSpacing(4)
        self._total_label = QLabel("0")
        self._total_label.setStyleSheet(
            f"color: {CLR_FG.name()}; font-size: 12px; font-weight: bold;"
        )
        lh.addWidget(self._total_label)

        lh.addStretch()
        self.legend = legend_bar

        # ── Word list ─────────────────────────────────────────────────────────
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        self.list_widget.setFont(QFont("Menlo, Consolas, monospace", 13))
        self.list_widget.setStyleSheet(self._list_style())

        # ── Layout ────────────────────────────────────────────────────────────
        central = QWidget()
        vl = QVBoxLayout(central)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        vl.addWidget(legend_bar)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {CLR_BORDER.name()};")
        vl.addWidget(sep)
        vl.addWidget(self.list_widget)
        self.setCentralWidget(central)

        # ── Status bar ───────────────────────────────────────────────────────
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.setStyleSheet(
            f"QStatusBar {{ background: {CLR_BG_ALT.name()}; color: #6e7681; "
            f"font-size: 11px; padding: 2px 8px; border-top: 1px solid {CLR_BORDER.name()}; }}"
        )

    def _apply_stylesheet(self):
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{
                background-color: {CLR_BG.name()};
                color: {CLR_FG.name()};
            }}
            QToolBar {{
                background-color: {CLR_BG_ALT.name()};
                border-bottom: 1px solid {CLR_BORDER.name()};
                color: {CLR_FG.name()};
            }}
            QToolBar QLabel {{
                color: {CLR_FG.name()};
                font-size: 12px;
            }}
            QCheckBox {{
                color: {CLR_FG.name()};
                font-size: 12px;
                spacing: 5px;
            }}
            QCheckBox::indicator {{
                width: 14px; height: 14px;
                border: 1px solid #c8c8c8;
                border-radius: 3px;
                background: {CLR_BG.name()};
            }}
            QCheckBox::indicator:checked {{
                background: #0078d4;
                border-color: #0078d4;
            }}
            QSpinBox {{
                background: {CLR_BG.name()};
                color: {CLR_FG.name()};
                border: 1px solid #c8c8c8;
                border-radius: 4px;
                padding: 2px 4px;
                font-size: 12px;
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                background: {CLR_BG_ALT.name()};
                border: none;
            }}
            QToolButton {{
                color: {CLR_FG.name()};
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 3px 8px;
                font-size: 12px;
            }}
            QToolButton:hover {{
                background: #e8e8e8;
                border-color: #c8c8c8;
            }}
            QToolButton:checked {{
                background: #dbeafe;
                border-color: #0078d4;
                color: #0058a3;
                font-weight: bold;
            }}
            #legendBar {{
                background: {CLR_BG_ALT.name()};
            }}
            QMenu {{
                background: {CLR_BG.name()};
                color: {CLR_FG.name()};
                border: 1px solid {CLR_BORDER.name()};
                border-radius: 6px;
                padding: 4px;
                font-size: 13px;
            }}
            QMenu::item {{
                padding: 5px 28px 5px 12px;
                border-radius: 4px;
            }}
            QMenu::item:selected {{
                background: #dbeafe;
                color: #0058a3;
            }}
            QMenu::item:checked {{
                color: #0078d4;
                font-weight: bold;
            }}
            QMenu::separator {{
                height: 1px;
                background: {CLR_BORDER.name()};
                margin: 4px 8px;
            }}
        """)

    def _list_style(self) -> str:
        return f"""
            QListWidget {{
                background: {CLR_BG.name()};
                border: none;
                outline: none;
                font-family: 'Arial', 'Menlo', 'Consolas', 'Courier New', monospace;
                font-weight: bold;
                font-size: 13px;
            }}
            QListWidget::item {{
                padding: 5px 12px;
                border-bottom: 1px solid {CLR_BORDER.name()};
            }}
            QListWidget::item:selected {{
                background: #dbeafe;
            }}
            QListWidget::item:hover {{
                background: {CLR_BG_ALT.name()};
            }}
        """

    # ── File watching ─────────────────────────────────────────────────────────
    def _setup_watcher(self):
        self.watcher = QFileSystemWatcher()
        for p in self.phrase_paths + self.word_paths:
            if Path(p).exists():
                self.watcher.addPath(p)
        self.watcher.fileChanged.connect(self._on_file_changed)

        # Debounce timer — wait 300 ms after last change before reloading
        self._debounce = QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._reload)

    def _on_file_changed(self, path: str):
        # Re-add path in case the editor did an atomic save (delete + recreate)
        if path not in self.watcher.files():
            QTimer.singleShot(100, lambda: self.watcher.addPath(path))
        self._debounce.start()

    # ── Data loading ──────────────────────────────────────────────────────────
    def _reload(self):
        self.words  = load_words(self.word_paths)
        self.counts = count_word_usage(self.words, self.phrase_paths)
        self._refresh_list()

    def _refresh_list(self):
        self.list_widget.clear()
        threshold = self.frequent_threshold

        shown = 0
        for word in self.words:
            n = self.counts[word]

            # Determine category
            if n == 0:
                category = FILTER_UNUSED
            elif n < threshold:
                category = FILTER_ONCE
            else:
                category = FILTER_FREQUENT

            # Apply filter
            if self.active_filter != FILTER_ALL and self.active_filter != category:
                continue

            item = QListWidgetItem(f"  {word}  ({n})")
            if self.colour_on:
                colour = {
                    FILTER_UNUSED:   CLR_UNUSED,
                    FILTER_ONCE:     CLR_ONCE,
                    FILTER_FREQUENT: CLR_FREQUENT,
                }[category]
            else:
                colour = CLR_DEFAULT

            item.setForeground(QBrush(colour))
            item.setData(Qt.ItemDataRole.UserRole, word)
            self.list_widget.addItem(item)
            shown += 1

        total   = len(self.words)
        unused  = sum(1 for w in self.words if self.counts[w] == 0)
        once    = sum(1 for w in self.words if 0 < self.counts[w] < threshold)
        freq    = sum(1 for w in self.words if self.counts[w] >= threshold)

        # Update live legend counts
        self._count_labels[FILTER_UNUSED].setText(str(unused))
        self._count_labels[FILTER_ONCE].setText(str(once))
        self._count_labels[FILTER_FREQUENT].setText(str(freq))
        self._total_label.setText(str(total))

        self.status.showMessage(
            f"Showing {shown} of {total} words   |   "
            f"Unused: {unused}   Used ≥1: {once}   Frequent: {freq}   "
            f"(threshold ≥ {threshold})"
        )

    # ── Context menu ──────────────────────────────────────────────────────────
    def _show_context_menu(self, pos):
        menu = QMenu(self)
        menu.addSection("Filter")

        filter_options = [
            ("Show All",            FILTER_ALL),
            ("Show Unused",         FILTER_UNUSED),
            ("Show Used ≥ 1×",      FILTER_ONCE),
            (f"Show Frequent (≥ {self.frequent_threshold}×)", FILTER_FREQUENT),
        ]
        for label, filt in filter_options:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.active_filter == filt)
            act.triggered.connect(lambda checked, f=filt: self._set_filter(f))

        menu.addSeparator()
        menu.addSection("Display")

        colour_act = menu.addAction("Colour Coding")
        colour_act.setCheckable(True)
        colour_act.setChecked(self.colour_on)
        colour_act.triggered.connect(self._toggle_colour)

        menu.addSeparator()
        reload_act = menu.addAction("↺  Reload Now")
        reload_act.triggered.connect(self._reload)

        menu.exec(self.list_widget.mapToGlobal(pos))

    # ── Slots ─────────────────────────────────────────────────────────────────
    def _set_filter(self, filt: str):
        self.active_filter = filt
        # Sync toolbar action checked states
        for act in self._toolbar_filter_actions:
            act.setChecked(act.data() == filt)
        self._refresh_list()

    def _toggle_colour(self):
        self.colour_on = not self.colour_on
        self.colour_toggle.blockSignals(True)
        self.colour_toggle.setChecked(self.colour_on)
        self.colour_toggle.blockSignals(False)
        self._refresh_list()

    def _on_colour_toggle(self, state):
        self.colour_on = bool(state)
        self._refresh_list()

    def _on_threshold_changed(self, value: int):
        self.frequent_threshold = value
        self._refresh_list()


# ── Entry point ───────────────────────────────────────────────────────────────
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Monitor word usage across phrase files with live colour coding."
    )
    p.add_argument("--wordlists",   nargs="+", required=True, metavar="FILE",
                   help="Word list file(s) — one word per line")
    p.add_argument("--phrases", nargs="+", required=True, metavar="FILE",
                   help="Phrase/text file(s) to monitor")
    return p.parse_args()


def main():
    args = parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("Word Coverage Monitor")
    app.setStyle("Fusion")   # consistent cross-platform look before our stylesheet

    window = WordMonitor(word_paths=args.wordlists, phrase_paths=args.phrases)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
