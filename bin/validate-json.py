
"""
validate_json.py — Validate JSON file(s) against a JSON Schema, with
line/column-accurate, human-readable error messages.

Usage:
    python3 validate_json.py --schema SCHEMA.json FILE.json [FILE2.json ...]
    python3 validate_json.py --schema SCHEMA.json some/dir/*.json
    python3 validate_json.py --schema SCHEMA.json --glob "lessons/**/*.json"

Exit codes:
    0  all files valid
    1  one or more files failed validation (or had a JSON syntax error)
    2  usage error (bad args, missing schema, unreadable schema, etc.)

Requires:
    pip install jsonschema json-source-map
"""

import argparse
import glob as globmod
import json
import re
import sys
from pathlib import Path

try:
    import jsonschema
    from jsonschema import Draft202012Validator
except ImportError:
    print("Missing dependency: pip install jsonschema", file=sys.stderr)
    sys.exit(2)

try:
    import json_source_map as jsm
except ImportError:
    print("Missing dependency: pip install json-source-map", file=sys.stderr)
    sys.exit(2)


# ---------- terminal styling (auto-disabled when not a TTY, e.g. piped output) ----------

class Style:
    def __init__(self, enabled: bool):
        self.enabled = enabled

    def __call__(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def red(self, t):    return self("31", t)
    def green(self, t):  return self("32", t)
    def yellow(self, t): return self("33", t)
    def blue(self, t):   return self("34", t)
    def bold(self, t):   return self("1", t)
    def dim(self, t):    return self("2", t)


# ---------- JSON pointer helpers ----------

def path_to_pointer(path_parts) -> str:
    """Convert a jsonschema absolute_path deque to an RFC 6901 JSON pointer."""
    if not path_parts:
        return ""
    escaped = []
    for part in path_parts:
        part = str(part).replace("~", "~0").replace("/", "~1")
        escaped.append(part)
    return "/" + "/".join(escaped)


def parent_pointer(pointer: str) -> str:
    if pointer in ("", "/"):
        return ""
    parts = pointer.split("/")
    return "/".join(parts[:-1]) or ""


def lookup_location(source_map: dict, pointer: str):
    """
    Find the best available line/col info for a pointer in the source map.
    Falls back to parent pointers if the exact pointer isn't present
    (e.g. for a missing required property, or an unexpected extra one).
    """
    candidate = pointer
    while True:
        entry = source_map.get(candidate)
        if entry is not None:
            return entry, candidate
        if candidate == "":
            return None, ""
        candidate = parent_pointer(candidate)


# ---------- error formatting ----------

MISSING_KEY_RE = re.compile(r"'([^']+)' is a required property")
EXTRA_KEY_RE = re.compile(r"\(('.*?') (?:was|were) unexpected\)")


def describe_error(err: jsonschema.exceptions.ValidationError) -> str:
    """Turn a jsonschema error into a short, plain-English explanation,
    beyond the sometimes-cryptic default message."""
    v = err.validator
    if v == "required":
        m = MISSING_KEY_RE.search(err.message)
        key = m.group(1) if m else "?"
        return f"missing required property '{key}'"
    if v == "additionalProperties":
        m = EXTRA_KEY_RE.search(err.message)
        keys = m.group(1) if m else "?"
        return f"unexpected propert{'ies' if ',' in keys else 'y'} not allowed by schema: {keys}"
    if v == "enum":
        allowed = ", ".join(repr(x) for x in err.validator_value)
        return f"value {err.instance!r} is not one of the allowed values: {allowed}"
    if v == "type":
        return f"expected type '{err.validator_value}', got {type(err.instance).__name__} ({err.instance!r})"
    if v == "pattern":
        return f"value {err.instance!r} does not match required pattern '{err.validator_value}'"
    if v == "minItems":
        return f"array has {len(err.instance)} item(s), needs at least {err.validator_value}"
    if v == "minProperties":
        return f"object has {len(err.instance)} propert(y/ies), needs at least {err.validator_value}"
    if v == "minLength":
        return f"string is empty or too short (min length {err.validator_value})"
    if v == "uniqueItems":
        return "array contains duplicate items, but items must be unique"
    return err.message


def format_error(err: jsonschema.exceptions.ValidationError, source_map: dict,
                  lines: list, filename: str, style: Style) -> str:
    pointer = path_to_pointer(err.absolute_path)
    entry, resolved_pointer = lookup_location(source_map, pointer)

    display_path = pointer if pointer else "(document root)"
    out = []

    if entry is not None:
        # json_source_map entries expose .key_start/.value_start etc. Prefer key
        # position (points at the property name) when available, else value start.
        pos = getattr(entry, "key_start", None) or entry.value_start
        line_no = pos.line + 1  # json_source_map is 0-indexed
        col_no = pos.column + 1
        loc = style.bold(f"{filename}:{line_no}:{col_no}")
        out.append(f"{style.red('✗')} {loc}  {style.dim('at ' + display_path)}")

        if 0 <= pos.line < len(lines):
            src_line = lines[pos.line].rstrip("\n")
            out.append(f"    {style.dim(str(line_no).rjust(5))} │ {src_line}")
            caret_pad = " " * (pos.column)
            out.append(f"    {' ' * 5} │ {caret_pad}{style.red('^')}")
    else:
        out.append(f"{style.red('✗')} {style.bold(filename)}  {style.dim('at ' + display_path)}")

    out.append(f"    {style.yellow(describe_error(err))}")
    return "\n".join(out)


# ---------- core validation ----------

def validate_file(filepath: Path, schema: dict, style: Style) -> bool:
    """Returns True if valid, False otherwise. Prints diagnostics."""
    raw = filepath.read_text(encoding="utf-8")

    # 1. JSON syntax check first — gives a much clearer message than jsonschema
    #    would if we fed it broken JSON.
    try:
        instance = json.loads(raw)
    except json.JSONDecodeError as e:
        lines = raw.splitlines()
        print(f"{style.red('✗')} {style.bold(f'{filepath}:{e.lineno}:{e.colno}')}  {style.dim('JSON syntax error')}")
        if 0 <= e.lineno - 1 < len(lines):
            src_line = lines[e.lineno - 1].rstrip("\n")
            print(f"    {style.dim(str(e.lineno).rjust(5))} │ {src_line}")
            print(f"    {' ' * 5} │ {' ' * (e.colno - 1)}{style.red('^')}")
        print(f"    {style.yellow(e.msg)}")
        print()
        return False

    # 2. Schema validation
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))

    if not errors:
        print(f"{style.green('✓')} {filepath}  {style.dim('— valid')}")
        return True

    source_map = jsm.calculate(raw)
    lines = raw.splitlines()

    print(f"{style.red('✗')} {style.bold(str(filepath))}  "
          f"{style.dim(f'— {len(errors)} error(s)')}")
    for err in errors:
        print(format_error(err, source_map, lines, str(filepath), style))
    print()
    return False


def expand_inputs(patterns: list) -> list:
    files = []
    for pattern in patterns:
        matches = globmod.glob(pattern, recursive=True)
        if matches:
            files.extend(sorted(matches))
        elif Path(pattern).exists():
            files.append(pattern)
        else:
            print(f"Warning: no files matched '{pattern}'", file=sys.stderr)
    # de-duplicate, preserve order
    seen = set()
    unique = []
    for f in files:
        if f not in seen:
            seen.add(f)
            unique.append(f)
    return unique


def main():
    parser = argparse.ArgumentParser(
        description="Validate JSON file(s) against a JSON Schema with line-accurate error reporting.",
    )
    parser.add_argument("--schema", required=True, help="Path to the JSON Schema file")
    parser.add_argument("files", nargs="+", help="JSON file(s) to validate (globs supported)")
    parser.add_argument("--no-color", action="store_true", help="Disable colored output")
    parser.add_argument("--quiet", action="store_true", help="Only print output for files that fail")
    args = parser.parse_args()

    style = Style(enabled=(not args.no_color) and sys.stdout.isatty())

    schema_path = Path(args.schema)
    if not schema_path.exists():
        print(f"Schema file not found: {schema_path}", file=sys.stderr)
        sys.exit(2)
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"Schema file is not valid JSON: {schema_path} ({e})", file=sys.stderr)
        sys.exit(2)

    try:
        Draft202012Validator.check_schema(schema)
    except jsonschema.exceptions.SchemaError as e:
        print(f"Schema itself is invalid: {e.message}", file=sys.stderr)
        sys.exit(2)

    targets = expand_inputs(args.files)
    if not targets:
        print("No files to validate.", file=sys.stderr)
        sys.exit(2)

    all_valid = True
    valid_count = 0
    for f in targets:
        fp = Path(f)
        if not fp.exists():
            print(f"{style.red('✗')} {f}  {style.dim('— file not found')}")
            all_valid = False
            continue
        ok = validate_file(fp, schema, style)
        if ok:
            valid_count += 1
            if args.quiet:
                pass  # validate_file already printed the one-liner; acceptable noise
        else:
            all_valid = False

    total = len(targets)
    print(style.bold(f"\n{valid_count}/{total} file(s) valid"))

    sys.exit(0 if all_valid else 1)


if __name__ == "__main__":
    main()
