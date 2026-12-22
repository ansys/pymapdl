# Copyright (C) 2016 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Freeze remaining source comments and check ADR pointers."""

import argparse
from collections import Counter
import io
import json
from pathlib import Path
import re
import sys
import tokenize

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "src" / "ansys" / "mapdl" / "core"
BASELINE = ROOT / ".ci" / "no_comments_baseline.json"  # ADR-0022
ADR_DIR = ROOT / "docs" / "adr"
ALLOWED = re.compile(
    r"#(:|\s*(?:noqa\b|flake8:\s*noqa\b|type:\s*ignore\b|mypy:|pragma:|fmt:|"
    r"nosec\b|isort:|numpydoc ignore\b|codespell\b|ruff:\s*noqa\b))"
)
ADR_POINTER = re.compile(r"# ADR-([0-9]{4})")


def _comments(source: str):
    if source.startswith("#!"):
        source = source.partition("\n")[2]
    if source.startswith("# Copyright "):
        header, end, body = source.partition("\n# SOFTWARE.")
        if end and "# SPDX-License-Identifier: MIT" in header:
            source = body
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and not ALLOWED.match(token.string):
            yield token.string.rstrip()


def scan() -> tuple[dict[str, list[str]], list[str]]:
    """Collect frozen comments and report dangling or ambiguous pointers."""
    records = Counter(
        path.name[:4] for path in ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md")
    )
    frozen = {}
    errors = []
    for path in sorted(SCOPE.rglob("*.py")):
        if path.is_relative_to(SCOPE / "_commands"):
            continue
        name = path.relative_to(ROOT).as_posix()
        comments = []
        for comment in _comments(path.read_text(encoding="utf-8")):
            if match := ADR_POINTER.fullmatch(comment):
                if records[match[1]] != 1:
                    errors.append(
                        f"{name}: {comment} must resolve to one file in docs/adr/"
                    )
            else:
                comments.append(comment)
        if comments:
            frozen[name] = sorted(comments)
    return frozen, errors


def main(argv: list[str] | None = None) -> int:
    """Check the baseline or remove entries for deleted comments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="Drop obsolete entries.")
    args = parser.parse_args(argv)
    current, errors = scan()
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    for path, comments in current.items():
        for comment in Counter(comments) - Counter(baseline.get(path, [])):
            errors.append(f"{path}: new comment {comment!r}. See docs/adr/README.md.")
    if errors:
        print("\n".join(errors))
        return 1
    if current != baseline:
        if not args.update:
            print("Drop obsolete entries: python .ci/check_no_comments.py --update")
            return 1
        BASELINE.write_bytes((json.dumps(current, indent=2) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
