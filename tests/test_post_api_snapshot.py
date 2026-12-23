# Copyright (C) 2016 - 2026 ANSYS, Inc. and/or its affiliates.
# Copyright (C) 2016 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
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

"""Check that the public ``PostProcessing`` API matches a stored snapshot.

The snapshot holds the signature and docstring of every public method and
property. To regenerate it after an intended API change, run::

    python tests/test_post_api_snapshot.py
"""

import difflib
import inspect
import json
from pathlib import Path

from ansys.mapdl.core.post import PostProcessing

SNAPSHOT = Path(__file__).parent / "test_files" / "post_api_snapshot.json"


def public_api() -> dict:
    """Return the kind, signature and docstring of each public member."""
    api = {}
    for name in sorted(dir(PostProcessing)):
        if name.startswith("_"):
            continue
        member = inspect.getattr_static(PostProcessing, name)
        is_property = isinstance(member, property)
        func = member.fget if is_property else member
        api[name] = {
            "kind": "property" if is_property else "method",
            "signature": str(inspect.signature(func)),
            # cleandoc: Python 3.13+ strips docstring indentation at compile time, 3.12 does not.
            "doc": inspect.cleandoc(member.__doc__ or "").split("\n"),
        }
    return api


def test_public_api_matches_snapshot():
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    current = public_api()
    assert sorted(current) == sorted(expected), "Public member names changed"

    errors = []
    for name, exp in expected.items():
        cur = current[name]
        if cur["kind"] != exp["kind"]:
            errors.append(f"'{name}': kind {exp['kind']} -> {cur['kind']}")
        if cur["signature"] != exp["signature"]:
            errors.append(
                f"'{name}': signature {exp['signature']} -> {cur['signature']}"
            )
        diff = difflib.unified_diff(
            exp["doc"], cur["doc"], "snapshot", "current", lineterm=""
        )
        diff = "\n".join(diff)
        if diff:
            errors.append(f"'{name}': docstring changed:\n{diff}")
    assert not errors, "\n\n".join(errors)


if __name__ == "__main__":
    SNAPSHOT.write_text(
        json.dumps(public_api(), indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Wrote {SNAPSHOT}")
