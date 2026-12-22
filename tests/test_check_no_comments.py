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

"""Tests for the ``.ci/check_no_comments.py`` ratchet lint rule."""

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / ".ci" / "check_no_comments.py"
_spec = importlib.util.spec_from_file_location("check_no_comments", _SCRIPT)
assert _spec is not None and _spec.loader is not None
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


@pytest.mark.parametrize(
    "source,expected",
    [
        ("# narration\nx = 1  # trailing\n", ["# narration", "# trailing"]),
        ("import os  # noqa: F401\nx = 1  # type: ignore\n", []),
        ("#: Sphinx attribute doc\nx = 1\n", []),
        ("def f():  # numpydoc ignore=RT01\n    pass\n", []),
        ('s = "# not a comment"\n', []),
        ("# noqaish\n", ["# noqaish"]),
        ("#!/usr/bin/env python\nx = 1  #! note\n", ["#! note"]),
        ("# mypy: strict\n# flake8: noqa\n# ruff: noqa\n", []),
        (
            "# Copyright (C) 2026\n# SPDX-License-Identifier: MIT\n# SOFTWARE.\n# why\n",
            ["# why"],
        ),
    ],
)
def test_comments(source, expected):
    assert list(check._comments(source)) == expected


@pytest.fixture
def repo(tmp_path, monkeypatch):
    scope = tmp_path / "src" / "ansys" / "mapdl" / "core"
    (scope / "_commands").mkdir(parents=True)
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "SCOPE", scope)
    monkeypatch.setattr(check, "BASELINE", tmp_path / "baseline.json")
    monkeypatch.setattr(check, "ADR_DIR", tmp_path / "docs" / "adr")
    check.BASELINE.write_text("{}")
    return scope


def test_pointer_to_missing_adr_fails(repo, capsys):
    (check.ADR_DIR / "0004-keepalive.md").write_text("# Keepalive\n")
    mod = repo / "mod.py"
    mod.write_text("# ADR-0004\nx = 1  # ADR-0004\n")
    assert check.main([]) == 0
    duplicate = check.ADR_DIR / "0004-other.md"
    duplicate.touch()
    assert check.main([]) == 1
    duplicate.unlink()
    (check.ADR_DIR / "0004-keepalive.md").unlink()
    assert check.main(["--update"]) == 1
    assert "ADR-0004" in capsys.readouterr().out


@pytest.mark.parametrize("replacement", ["# new", "# one", "# ADR-0004: extra"])
def test_ratchet(repo, replacement):
    mod = repo / "mod.py"
    baseline = {"src/ansys/mapdl/core/mod.py": ["# one", "# two"]}
    check.BASELINE.write_text(json.dumps(baseline))
    mod.write_text("x = 1  # one\n# two\n")
    (repo / "_commands" / "gen.py").write_text("x = 1  # ignored\n")
    assert check.main([]) == 0

    mod.write_text(f"x = 1  # one\n{replacement}\n")
    assert check.main([]) == 1
    assert check.main(["--update"]) == 1
    assert json.loads(check.BASELINE.read_text()) == baseline

    mod.unlink()
    assert check.main([]) == 1
    assert check.main(["--update"]) == 0
    assert json.loads(check.BASELINE.read_text()) == {}
    assert check.main([]) == 0
