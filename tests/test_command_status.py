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

"""Command Status: the name and elapsed time of long commands."""

import io
import time
from unittest.mock import MagicMock, Mock

import pytest

from ansys.mapdl.core import _progress
from ansys.mapdl.core._progress import CommandMonitor
from ansys.mapdl.core.mapdl_core import _MapdlCore
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc
from conftest import requires

FAST = {"delay": 0.05, "refresh": 0.02}


def grpc_mock(progress=True):
    """A ``MapdlGrpc`` stand-in with a mocked stub."""
    mock = MagicMock(spec=MapdlGrpc)
    mock._log = MagicMock()
    mock._apdl_log = None
    mock.exited = False
    mock._channel = None
    mock._mute = False
    mock._progress_for_call.return_value = progress
    mock._get_time_step_stream.return_value = 500
    mock._stub = MagicMock()
    return mock


def with_real_scope(mock):
    """Give a mock the real per-call ``progress`` scope of ``Mapdl``."""
    mock._progress = False
    mock._progress_call = None
    mock._progress_scope = lambda progress: _MapdlCore._progress_scope(mock, progress)
    mock._progress_for_call = lambda: _MapdlCore._progress_for_call(mock)
    return mock


class TestCommandMonitor:
    def test_prints_nothing_for_a_short_command(self):
        stream = io.StringIO()
        with CommandMonitor("/PREP7", stream=stream):
            pass

        assert stream.getvalue() == ""

    @requires("tqdm")
    def test_shows_command_name_and_elapsed_time(self):
        stream = io.StringIO()
        with CommandMonitor("VMESH,ALL", stream=stream, **FAST):
            time.sleep(0.3)

        shown = stream.getvalue()
        assert "VMESH,ALL: running [00:00]" in shown
        assert "%" not in shown

    def test_label_drops_trailing_commas(self):
        assert CommandMonitor("LSSOLVE,1,2,").label == "LSSOLVE,1,2"
        assert CommandMonitor("SOLVE,").label == "SOLVE"

    def test_falls_back_to_text_without_tqdm(self, monkeypatch):
        monkeypatch.setattr(_progress, "_tqdm", None)
        stream = io.StringIO()
        with CommandMonitor("VMESH,ALL", stream=stream, **FAST):
            time.sleep(0.3)

        assert "\rVMESH,ALL: running      0 s" in stream.getvalue()

    def test_writes_to_stderr_only(self, capsys):
        with CommandMonitor("VMESH,ALL", **FAST):
            time.sleep(0.3)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert "VMESH,ALL" in captured.err

    @requires("tqdm")
    def test_elapsed_time_counts_from_the_start_of_the_command(self):
        """The line appears after the delay but still shows the full elapsed time."""
        stream = io.StringIO()
        with CommandMonitor("VMESH,ALL", stream=stream, delay=1.1, refresh=0.05):
            time.sleep(1.3)

        assert "[00:01]" in stream.getvalue()
        assert "[00:00]" not in stream.getvalue()

    @pytest.mark.parametrize("has_tqdm", [True, False])
    def test_ends_the_status_line(self, monkeypatch, has_tqdm):
        """Output printed after the command starts on a new line."""
        if not has_tqdm:
            monkeypatch.setattr(_progress, "_tqdm", None)
        stream = io.StringIO()
        with CommandMonitor("VMESH,ALL", stream=stream, **FAST):
            time.sleep(0.2)

        assert stream.getvalue().endswith("\n")

    def test_stops_drawing_when_the_command_raises(self):
        stream = io.StringIO()
        with pytest.raises(RuntimeError, match="solve failed"):
            with CommandMonitor("SOLVE", stream=stream, **FAST):
                time.sleep(0.3)
                raise RuntimeError("solve failed")

        shown = stream.getvalue()
        time.sleep(0.2)
        assert stream.getvalue() == shown


class TestGrpcRouting:
    """``MapdlGrpc`` shows the status around the unary RPC it already uses."""

    def test_command_with_progress_shows_its_status(self, monkeypatch, capsys):
        monkeypatch.setattr(_progress, "DELAY_S", 0.05)
        mock = grpc_mock()
        mock._send_command.side_effect = lambda cmd, mute: time.sleep(0.3) or "solved"

        assert MapdlGrpc._run(mock, "SOLVE") == "solved"
        mock._send_command_stream.assert_not_called()
        captured = capsys.readouterr()
        assert "SOLVE: running" in captured.err
        assert captured.out == ""

    def test_progress_off_changes_nothing(self, monkeypatch, capsys):
        monkeypatch.setattr(_progress, "DELAY_S", 0.0)
        mock = grpc_mock(progress=False)
        mock._send_command.return_value = "solved"

        assert MapdlGrpc._run(mock, "SOLVE") == "solved"
        mock._send_command_stream.assert_not_called()
        assert capsys.readouterr().err == ""

    def test_input_file_with_progress_shows_its_status(self, monkeypatch, capsys):
        monkeypatch.setattr(_progress, "DELAY_S", 0.05)
        mock = grpc_mock()
        mock._get_file_path.return_value = "model.inp"
        mock._store_commands = False
        mock._local = False
        mock._download_as_raw.return_value = b"done"
        mock._stub.InputFileS.side_effect = lambda *a, **k: time.sleep(0.3) or []

        assert MapdlGrpc._stream_input(mock, "model.inp") == "done"
        assert "/INP model.inp: running" in capsys.readouterr().err

    def test_input_with_verbose_and_progress_raises(self):
        with pytest.raises(ValueError, match="verbose.*progress"):
            MapdlGrpc.input(grpc_mock(), "model.inp", verbose=True, progress=True)

    def test_input_applies_the_keyword_during_the_call(self):
        mock = with_real_scope(grpc_mock())
        mock._stream_input.side_effect = lambda *a, **k: mock._progress_for_call()

        assert MapdlGrpc.input(mock, "model.inp", progress=True) is True
        assert mock._progress_for_call() is False

    def test_verbose_wins_over_the_session_setting(self, monkeypatch, capsys):
        monkeypatch.setattr(_progress, "DELAY_S", 0.0)
        mock = grpc_mock(progress=True)
        mock._get_file_path.return_value = "model.inp"
        mock._store_commands = False
        mock._stub.InputFileS.return_value = [Mock(cmdout=[" *** TIME = 1.0"])]

        MapdlGrpc._stream_input(mock, "model.inp", verbose=True)

        captured = capsys.readouterr()
        assert "TIME = 1.0" in captured.out
        assert captured.err == ""

    @pytest.mark.parametrize(
        "stored, label",
        [
            (["LSSOLVE,1,2"], "LSSOLVE,1,2"),
            (["ET,1,SOLID185", "VMESH,ALL"], "non_interactive (2 commands)"),
        ],
    )
    def test_non_interactive_block_label(self, stored, label):
        mock = grpc_mock()
        mock._stored_commands = list(stored)
        mock._apdl_log = None
        mock._stream_input.return_value = "/INPUT FILE= tmp.inp  LINE=       0\n"
        mock._ignore_errors = True

        MapdlGrpc._flush_stored(mock)

        assert mock._stream_input.call_args.kwargs["progress_label"] == label

    def test_lssolve_applies_the_keyword_during_the_call(self):
        mock = with_real_scope(grpc_mock())
        seen = []
        mock.run.side_effect = lambda *a, **k: seen.append(mock._progress_for_call())

        MapdlGrpc.lssolve(mock, 1, 2, progress=True)

        assert seen == [True]
        assert "progress" not in mock.run.call_args.kwargs
        assert mock._progress_for_call() is False


class TestRunKeyword:
    @staticmethod
    def _core():
        core = object.__new__(_MapdlCore)
        core._exited = False
        core._store_commands = False
        core._stored_commands = []
        return core

    def test_verbose_and_progress_together_raise(self):
        with pytest.raises(ValueError, match="verbose.*progress"):
            self._core().run("SOLVE", verbose=True, progress=True)

    def test_run_applies_the_keyword_during_the_call(self, monkeypatch):
        core = self._core()
        seen = []
        monkeypatch.setattr(
            _MapdlCore,
            "_run",
            lambda self, *a, **k: seen.append(self._progress_for_call()) or "",
            raising=False,
        )
        monkeypatch.setattr(_MapdlCore, "_after_run", lambda self, cmd: None)
        monkeypatch.setattr(_MapdlCore, "_before_run", lambda self, cmd: None)
        core._apdl_log = None
        core._log = MagicMock()

        core.run("/PREP7", mute=True, progress=True)

        assert seen == [True]
        assert core._progress_for_call() is False

    def test_input_strings_applies_the_keyword_during_the_call(self, monkeypatch):
        core = self._core()
        seen = []
        monkeypatch.setattr(
            _MapdlCore,
            "_flush_stored",
            lambda self: seen.append(self._progress_for_call()),
            raising=False,
        )
        core._response = "done"
        monkeypatch.setattr(_MapdlCore, "_check_blocked_commands", lambda s, c: None)

        assert core.input_strings("/PREP7\nET,1,186", progress=True) == "done"
        assert seen == [True]

    def test_non_interactive_ignores_the_keyword(self):
        core = self._core()
        core._store_commands = True

        assert core.run("SOLVE", progress=True) is None
        assert core._stored_commands == ["SOLVE"]

    def test_call_progress_overrides_session_setting_only_during_the_call(self):
        core = self._core()

        with core._progress_scope(True):
            assert core._progress_for_call() is True
        assert core._progress_for_call() is False

        core.progress = True
        assert core.progress is True
        with core._progress_scope(None):
            assert core._progress_for_call() is True
        with core._progress_scope(False):
            assert core._progress_for_call() is False


@requires("grpc")
class TestLive:
    def test_command_shows_its_status_and_returns_the_same_text(
        self, mapdl, cleared, monkeypatch, capsys
    ):
        monkeypatch.setattr(_progress, "DELAY_S", 0.0)
        mapdl.prep7()

        with_progress = mapdl.run("ET,1,SOLID185", progress=True)
        err = capsys.readouterr().err
        without_progress = mapdl.run("ET,1,SOLID185")

        assert "ET,1,SOLID185: running" in err
        assert with_progress == without_progress
        assert capsys.readouterr().err == ""

    def test_session_setting_applies_to_every_command(
        self, mapdl, cleared, monkeypatch, capsys
    ):
        monkeypatch.setattr(_progress, "DELAY_S", 0.0)
        mapdl.progress = True
        try:
            mapdl.prep7()
        finally:
            mapdl.progress = False

        assert "/PREP7: running" in capsys.readouterr().err
