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


"""Offline tests for the shared testing helpers in ``tests/common.py``."""

from types import SimpleNamespace

import pytest

from common import handle_dead_mapdl


@pytest.fixture
def run_dir(tmp_path):
    (tmp_path / "file.err").write_text("err text")
    (tmp_path / "file.out").write_text("out text")
    return tmp_path


def fake_mapdl(run_dir, alive):
    # No 'directory': reading it on a dead MAPDL would query the server.
    return SimpleNamespace(exited=not alive, is_alive=alive, _path=str(run_dir))


class FakeRelaunch:
    def __init__(self):
        self.calls = []

    def __call__(self, mapdl, test_name):
        self.calls.append(test_name)


def test_alive_mapdl_does_nothing(run_dir):
    relaunch = FakeRelaunch()
    state = {}

    msg = handle_dead_mapdl(fake_mapdl(run_dir, True), "t::a", state, relaunch)

    assert msg is None
    assert relaunch.calls == []
    assert not list(run_dir.glob("crash-*"))


def test_first_death_saves_files_and_relaunches_once(run_dir):
    relaunch = FakeRelaunch()
    state = {}

    msg = handle_dead_mapdl(fake_mapdl(run_dir, False), "t::a", state, relaunch)

    assert msg == "MAPDL died after t::a; relaunched (1/1 this session)"
    assert relaunch.calls == ["t::a"]
    assert (run_dir / "crash-1" / "file.err").read_text() == "err text"
    assert (run_dir / "crash-1" / "file.out").read_text() == "out text"


def test_second_death_saves_files_and_does_not_relaunch(run_dir):
    relaunch = FakeRelaunch()
    state = {}
    handle_dead_mapdl(fake_mapdl(run_dir, False), "t::a", state, relaunch)

    msg = handle_dead_mapdl(fake_mapdl(run_dir, False), "t::b", state, relaunch)

    assert msg == "MAPDL died again after t::b; not relaunching"
    assert relaunch.calls == ["t::a"]
    assert (run_dir / "crash-2" / "file.err").read_text() == "err text"
    assert (run_dir / "crash-2" / "file.out").read_text() == "out text"
