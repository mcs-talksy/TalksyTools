
"""
wordlist_matcher.py

Match one or more word list files against one or more phrases files and output
a CSV with columns: source_wordlist, word, count.

Multi-word entries (e.g. "ice cream") are matched as a phrase first.
If a phrase match is found, its component words are NOT counted separately.
If no phrase match is found, each component word is matched individually.

In exact mode (default), each entry is automatically matched against common
plural and singular variants, so "cat" counts "cats" and vice-versa, and
"sitting room" counts "sitting rooms". The word list entry is always used as
the key in the output — variants are only used during matching.

Usage:
    python wordlist_matcher.py [options] --wordlists LIST1.txt LIST2.txt ... --phrases FILE1.txt FILE2.txt ...

Options:
    --wordlists     One or more word list files (one entry per line)
    --phrases       One or more text files containing phrases/sentences (one per line)
    --mode          Matching mode: 'exact' or 'lemma' (default: exact)

Examples:
    # Single phrases file
    python wordlist_matcher.py --wordlists starters.txt movers.txt --phrases my_phrases.txt

    # Multiple phrases files combined
    python wordlist_matcher.py --wordlists a2_key.txt --phrases en_summary.txt es_summary.txt

"""

import argparse
import csv
import re
import sys
from pathlib import Path
from collections import defaultdict


# ---------------------------------------------------------------------------
# Optional lemmatisation support (requires nltk)
# ---------------------------------------------------------------------------

def get_lemmatizer():
    """Return an NLTK WordNetLemmatizer, or None if nltk is not available."""
    try:
        import nltk
        # Download required data quietly if not already present
        for resource in ("wordnet", "omw-1.4", "averaged_perceptron_tagger_eng"):
            try:
                nltk.data.find(f"corpora/{resource}" if resource != "averaged_perceptron_tagger_eng" else f"taggers/{resource}")
            except LookupError:
                print(f"  Downloading NLTK resource: {resource} ...")
                nltk.download(resource, quiet=True)
        from nltk.stem import WordNetLemmatizer
        from nltk.corpus import wordnet
        return WordNetLemmatizer(), wordnet
    except ImportError:
        return None, None


def get_wordnet_pos(treebank_tag, wordnet):
    """Map a Penn Treebank POS tag to a WordNet POS tag."""
    if treebank_tag.startswith("J"):
        return wordnet.ADJ
    elif treebank_tag.startswith("V"):
        return wordnet.VERB
    elif treebank_tag.startswith("R"):
        return wordnet.ADV
    else:
        return wordnet.NOUN


def lemmatize_word(word, lemmatizer, wordnet):
    """Return the lemma of a single word (noun fallback)."""
    if lemmatizer is None:
        return word.lower()
    return lemmatizer.lemmatize(word.lower(), wordnet.NOUN)


def lemmatize_tokens(tokens, lemmatizer, wordnet):
    """Return lemmatized versions of a token list using POS-aware lemmatisation."""
    if lemmatizer is None:
        return [t.lower() for t in tokens]
    try:
        import nltk
        tagged = nltk.pos_tag(tokens)
        return [
            lemmatizer.lemmatize(word.lower(), get_wordnet_pos(tag, wordnet))
            for word, tag in tagged
        ]
    except Exception:
        return [lemmatize_word(t, lemmatizer, wordnet) for t in tokens]


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------

def load_wordlist(path: Path) -> list[str]:
    """
    Load a word list file. Returns a list of non-empty, stripped entries
    preserving original casing (lowercased for matching later).
    """
    entries = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            entry = line.strip()
            if entry:
                entries.append(entry)
    return entries


def load_phrases(path: Path) -> list[str]:
    """Load a single phrases file, one phrase per line."""
    with open(path, encoding="utf-8") as fh:
        return [line.strip() for line in fh if line.strip()]


def load_all_phrases(paths: list[Path]) -> tuple[list[str], int]:
    """
    Load and concatenate phrases from one or more files.
    Returns (phrases, number_of_files_loaded).
    """
    all_phrases: list[str] = []
    loaded = 0
    for path in paths:
        if not path.exists():
            print(f"WARNING: Phrases file not found, skipping: {path}", file=sys.stderr)
            continue
        phrases = load_phrases(path)
        print(f"  {path.name}: {len(phrases)} phrases")
        all_phrases.extend(phrases)
        loaded += 1
    return all_phrases, loaded


# ---------------------------------------------------------------------------
# Tokenisation
# ---------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    """Split text into alphabetic tokens (lowercased)."""
    return re.findall(r"[a-zA-Z]+", text.lower())


# ---------------------------------------------------------------------------
# Plural / singular variant generation
# ---------------------------------------------------------------------------

def plural_variants(entry: str) -> set[str]:
    """Return common plural/singular variants for a word or phrase.

    For multi-word entries only the last token is inflected, so
    "sitting room" also matches "sitting rooms" and vice-versa.

    Rules (singular -> plural, first match wins):
      ends in s/x/z/ch/sh  -> add 'es'      (bus->buses, watch->watches)
      consonant + y         -> replace 'ies' (party->parties)
      ends in f/fe          -> replace 'ves' (leaf->leaves, knife->knives)
      otherwise             -> add 's'       (cat->cats)

    Reverse rules (plural -> singular):
      -ies  -> -y            (parties->party)
      -ves  -> -f / -fe      (leaves->leaf, knives->knife)
      -es   -> strip es / s  (buses->bus, homes->home)
      -s    -> strip s       (cats->cat)
    """
    variants: set[str] = {entry}

    # Inflect only the last token of multi-word entries
    tokens = entry.rsplit(" ", 1)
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


def _variant_pattern(entry: str) -> re.Pattern:
    """Compile a regex matching any plural/singular variant of entry at word boundaries.
    Alternatives are sorted longest-first so greedier matches win."""
    alts = sorted(plural_variants(entry), key=len, reverse=True)
    inner = "|".join(
        r"\s+".join(re.escape(tok) for tok in v.split())
        for v in alts
    )
    return re.compile(r"\b(?:" + inner + r")\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Counting logic
# ---------------------------------------------------------------------------

def count_matches_exact(entries: list[str], phrases: list[str]) -> dict[str, int]:
    """
    Count matches using case-insensitive matching with automatic plural/singular
    variant expansion (exact mode).

    For each entry a regex is compiled that matches the entry itself plus all
    common inflected forms (e.g. "cat" also matches "cats", "party" matches
    "parties", "sitting room" matches "sitting rooms").

    Strategy for multi-word entries:
      1. Try to match any variant of the full phrase in each line.
      2. Consume matched character spans so component single words are not
         double-counted within the same match.

    Single-word entries are matched as whole words (word-boundary aware).
    """
    counts = defaultdict(int)

    # Separate multi-word and single-word entries
    multi  = [e for e in entries if len(e.split()) > 1]
    single = [e for e in entries if len(e.split()) == 1]

    # Pre-compile variant-aware patterns for every entry
    single_patterns = {e: _variant_pattern(e) for e in single}
    multi_patterns  = {e: _variant_pattern(e) for e in multi}

    for phrase in phrases:
        phrase_lower = phrase.lower()

        # --- Multi-word pass ---
        # Track character positions consumed by phrase matches so individual
        # words within them are not double-counted.
        consumed_spans: list[tuple[int, int]] = []
        for entry, pattern in multi_patterns.items():
            for m in pattern.finditer(phrase_lower):
                counts[entry] += 1
                consumed_spans.append((m.start(), m.end()))

        # Build a version of the phrase with matched spans blanked out
        if consumed_spans:
            chars = list(phrase_lower)
            for start, end in consumed_spans:
                for i in range(start, end):
                    chars[i] = " "
            remaining = "".join(chars)
        else:
            remaining = phrase_lower

        # --- Single-word pass (on remaining text) ---
        for entry, pattern in single_patterns.items():
            counts[entry] += len(pattern.findall(remaining))

    return counts


def count_matches_lemma(entries: list[str], phrases: list[str]) -> dict[str, int]:
    """
    Count matches using lemmatised matching.

    Entry lemmas are computed once. Phrase tokens are lemmatised per phrase.
    Multi-word entries are matched as consecutive lemma sequences.
    """
    lemmatizer, wordnet = get_lemmatizer()
    if lemmatizer is None:
        print(
            "WARNING: nltk is not installed. Falling back to exact matching.\n"
            "         Install with: pip install nltk",
            file=sys.stderr,
        )
        return count_matches_exact(entries, phrases)

    counts = defaultdict(int)

    # Lemmatize each entry
    entry_lemmas: dict[str, list[str]] = {}
    for entry in entries:
        words = re.findall(r"[a-zA-Z]+", entry.lower())
        entry_lemmas[entry] = [lemmatize_word(w, lemmatizer, wordnet) for w in words]

    multi = [e for e in entries if len(entry_lemmas[e]) > 1]
    single = [e for e in entries if len(entry_lemmas[e]) == 1]

    for phrase in phrases:
        raw_tokens = re.findall(r"[a-zA-Z]+", phrase)
        lemma_tokens = lemmatize_tokens(raw_tokens, lemmatizer, wordnet)

        # Track which token positions are consumed by multi-word matches
        consumed: set[int] = set()

        # --- Multi-word pass ---
        for entry in multi:
            target = entry_lemmas[entry]
            tlen = len(target)
            for i in range(len(lemma_tokens) - tlen + 1):
                if lemma_tokens[i : i + tlen] == target:
                    counts[entry] += 1
                    consumed.update(range(i, i + tlen))

        # --- Single-word pass ---
        for entry in single:
            target_lemma = entry_lemmas[entry][0]
            for i, lemma in enumerate(lemma_tokens):
                if i not in consumed and lemma == target_lemma:
                    counts[entry] += 1

    return counts


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Match word lists against a phrases file and output a CSV.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--wordlists", nargs="+", required=True, metavar="FILE",
        help="One or more word list files (one entry per line).",
    )
    parser.add_argument(
        "--phrases", nargs="+", required=True, metavar="FILE",
        help="One or more text files with phrases to search (one per line).",
    )
    parser.add_argument(
        "--mode", choices=["exact", "lemma"], default="exact",
        help="Matching mode: 'exact' (default) or 'lemma' (requires nltk).",
    )

    args = parser.parse_args()

    phrases_paths = [Path(p) for p in args.phrases]
    print(f"Loading phrases from {len(phrases_paths)} file(s):")
    phrases, files_loaded = load_all_phrases(phrases_paths)
    if not phrases:
        sys.exit("ERROR: No phrases loaded — check your input files.")
    print(f"  {len(phrases)} phrases total from {files_loaded} file(s).")

    count_fn = count_matches_lemma if args.mode == "lemma" else count_matches_exact
    print(f"Matching mode: {args.mode}")

    rows = []

    for wl_path_str in args.wordlists:
        wl_path = Path(wl_path_str)
        if not wl_path.exists():
            print(f"WARNING: Word list file not found, skipping: {wl_path}", file=sys.stderr)
            continue

        entries = load_wordlist(wl_path)
        counts = count_fn(entries, phrases)

        for entry in entries:
            count = counts.get(entry, 0)
            rows.append({
                "source_wordlist": wl_path.name,
                "word": entry,
                "count": count,
            })

        writer = csv.DictWriter(sys.stdout, fieldnames=["source_wordlist", "word", "count"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

if __name__ == "__main__":
    main()
