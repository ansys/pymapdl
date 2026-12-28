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

import gc
import io
from queue import Queue
import subprocess
import sys
import textwrap
import threading
import time
from unittest.mock import MagicMock, Mock, patch
import weakref

from ansys.api.mapdl.v0 import mapdl_pb2 as pb_types
from grpc._channel import _InactiveRpcError
import pytest

from ansys.mapdl.core import _progress
from ansys.mapdl.core._mapdl_grpc.connection import _close_grpc_channels_at_exit
from ansys.mapdl.core._mapdl_grpc.health import IS_ALIVE_CHANNEL_SETTLE_TIMEOUT_S
from ansys.mapdl.core._progress import CommandMonitor
from ansys.mapdl.core.errors import MapdlExitedError
from ansys.mapdl.core.mapdl_core import _MapdlCore
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc, MapdlRuntimeError
from conftest import requires
import grpc


def _make_mock_mapdl():
    """Return a MagicMock that carries the real instance attributes needed by
    the process-teardown family of methods.

    Calling ``MapdlGrpc.<method>(mock, ...)`` runs the real method body with
    the mock as ``self``.
    """
    m = MagicMock(spec=MapdlGrpc)
    m._process_close_lock = threading.Lock()
    m._log = MagicMock()
    m._stdout_thread = None
    m._stderr_thread = None
    m._startup_stdout_thread = None
    m._mapdl_process = None
    m._channel = None
    m._connectivity_callback = None
    return m


def _make_mock_process(poll_return=None):
    """Return a mock subprocess.Popen with open, closable stdout/stderr."""
    proc = MagicMock(spec=subprocess.Popen)
    proc.poll.return_value = poll_return
    proc.stdout = Mock()
    proc.stdout.closed = False
    proc.stderr = Mock()
    proc.stderr.closed = False
    proc._stdout_file_handle = None
    return proc


class TestIsAlive:
    """Unit tests for the gRPC liveness check."""

    @staticmethod
    def _make_liveness_mock(channel_state):
        mock = _make_mock_mapdl()
        mock.channel_state = channel_state
        mock._exited = False
        mock.busy = False
        mock._exiting = False
        mock._stub = MagicMock()
        return mock

    def test_connecting_channel_that_settles_probes_version(self):
        """A connecting channel that becomes ready is probed normally."""
        mock = self._make_liveness_mock("CONNECTING")
        mock._channel_settles.return_value = True
        mock._ctrl_raw.return_value = "VERSION"

        assert MapdlGrpc.is_alive.fget(mock) is True

        mock._channel_settles.assert_called_once_with(IS_ALIVE_CHANNEL_SETTLE_TIMEOUT_S)
        mock._ctrl_raw.assert_called_once_with("VERSION")

    def test_connecting_channel_that_stalls_skips_version_probe(self):
        """A connecting channel that never becomes ready issues no RPC."""
        mock = self._make_liveness_mock("CONNECTING")
        mock._channel_settles.return_value = False

        assert MapdlGrpc.is_alive.fget(mock) is False

        mock._ctrl_raw.assert_not_called()

    def test_ready_channel_does_not_wait_for_settling(self):
        """A ready channel is probed without waiting on connectivity."""
        mock = self._make_liveness_mock("READY")
        mock._ctrl_raw.return_value = "VERSION"

        assert MapdlGrpc.is_alive.fget(mock) is True

        mock._channel_settles.assert_not_called()

    @pytest.mark.parametrize("channel_state", ["TRANSIENT_FAILURE", "SHUTDOWN"])
    def test_dead_channel_states_skip_version_probe(self, channel_state):
        """Confirmed dead channel states return false without an RPC."""
        mock = self._make_liveness_mock(channel_state)

        assert MapdlGrpc.is_alive.fget(mock) is False

        mock._ctrl_raw.assert_not_called()

    def test_exited_probe_failure_is_logged(self):
        """A failed probe on an exited instance leaves a diagnostic log."""
        mock = self._make_liveness_mock("READY")

        def fail_after_exit(*args, **kwargs):
            mock._exited = True
            raise RuntimeError("probe failed")

        mock._ctrl_raw.side_effect = fail_after_exit

        assert MapdlGrpc.is_alive.fget(mock) is False

        mock._log.debug.assert_called_once()
        assert "retrieving version failed" in mock._log.debug.call_args.args[0]

    def test_unexpected_probe_failure_is_warned(self):
        """An unexpected probe failure is visible at the default log level."""
        mock = self._make_liveness_mock("READY")
        mock._ctrl_raw.side_effect = RuntimeError("probe failed")

        assert MapdlGrpc.is_alive.fget(mock) is False

        mock._log.warning.assert_called_once()
        assert "retrieving version failed" in mock._log.warning.call_args.args[0]


class TestChannelSettles:
    """Unit tests for the connectivity-based readiness wait."""

    def test_returns_true_and_cancels_future(self):
        """A channel reaching ``READY`` reports success and releases its future."""
        mock = _make_mock_mapdl()
        future = Mock()

        with patch("grpc.channel_ready_future", return_value=future) as ready_future:
            assert MapdlGrpc._channel_settles(mock, 5.0) is True

        ready_future.assert_called_once_with(mock._channel)
        future.result.assert_called_once_with(timeout=5.0)
        future.cancel.assert_called_once()

    def test_returns_false_and_cancels_future_on_timeout(self):
        """A stalled channel reports failure and releases its future."""
        import concurrent.futures

        mock = _make_mock_mapdl()
        future = Mock()
        future.result.side_effect = concurrent.futures.TimeoutError()

        with patch("grpc.channel_ready_future", return_value=future):
            assert MapdlGrpc._channel_settles(mock, 0.01) is False

        future.cancel.assert_called_once()


def test_gc_cleanup_releases_local_process_without_server_rpc():
    """An unavailable server must not prevent GC from releasing its process."""
    client = _make_mock_mapdl()
    client._exited = False
    client._exiting = True
    client._local = True
    client._mapdl_on_hpc = False
    client._remote_instance = None
    client.transport_mode = "insecure"
    client._exit_mapdl.side_effect = AssertionError("RPC unavailable during GC")

    MapdlGrpc._release_resources(client, cleanup_loggers=False)

    client._close_process.assert_called_once()
    assert client._exited is True


def _inactive_rpc_error(code):
    return grpc._channel._InactiveRpcError(
        grpc._channel._RPCState((), None, None, code, "")
    )


@pytest.mark.parametrize(
    "code, refused",
    [(grpc.StatusCode.UNIMPLEMENTED, True), (grpc.StatusCode.UNAVAILABLE, False)],
)
def test_ctrl_exit_raises_only_when_refused(code, refused):
    """A dropped connection means MAPDL exited; UNIMPLEMENTED means it refused (#4879)."""
    client = _make_mock_mapdl()
    client._stub = MagicMock()
    client._stub.Ctrl.side_effect = _inactive_rpc_error(code)
    client._ctrl_exit = lambda *args: MapdlGrpc._ctrl_exit(client, *args)

    if refused:
        with pytest.raises(grpc.RpcError):
            MapdlGrpc._ctrl_raw(client, "EXIT")
    else:
        assert MapdlGrpc._ctrl_raw(client, "EXIT") is None


def test_remote_release_warns_when_exit_fails():
    client = _make_mock_mapdl()
    client._exited = False
    client._local = False
    client._mapdl_on_hpc = False
    client._remote_instance = None
    client.transport_mode = "insecure"
    client._exit_mapdl.side_effect = _inactive_rpc_error(grpc.StatusCode.UNIMPLEMENTED)

    with pytest.warns(UserWarning, match="MAPDL may still be running"):
        MapdlGrpc._release_resources(client)

    assert client._exited is True


def test_get_float(mapdl):
    response = pb_types.GetResponse(type=1, dval=123.456)

    with patch.object(mapdl, "_stub", autospec=True) as mock_stub:
        mock_stub.Get.return_value = response
        result = mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)
        assert result == 123.456


def test_get_string(mapdl):
    response = pb_types.GetResponse(type=2, sval="test_string")

    with patch.object(mapdl, "_stub", autospec=True) as mock_stub:
        mock_stub.Get.return_value = response
        result = mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)
        assert result == "test_string"


def test_get_fallback(mapdl):
    response = pb_types.GetResponse(type=0)

    with (
        patch.object(mapdl, "_stub", autospec=True) as mock_stub,
        patch.object(mapdl, "run") as mock_run,
    ):
        mock_run.return_value = "VALUE= 789.012"
        mock_stub.Get.return_value = response

        result = mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)
        assert result == 789.012


def test_get_fallback_string(mapdl):
    response = pb_types.GetResponse(type=0)

    with (
        patch.object(mapdl, "_stub", autospec=True) as mock_stub,
        patch.object(mapdl, "run") as mock_run,
    ):
        mock_run.return_value = "VALUE= test_value"
        mock_stub.Get.return_value = response

        result = mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)
        assert result == "test_value"


def test_get_lock(mapdl):
    previous_get_lock = mapdl._get_lock
    try:
        mapdl._get_lock = True

        with pytest.raises(MapdlRuntimeError):
            mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1, timeout=0.5)
    finally:
        mapdl._get_lock = previous_get_lock


def test_get_invalid_response_type(mapdl):
    response = pb_types.GetResponse(type=3)

    with patch.object(mapdl, "_stub", autospec=True) as mock_stub:
        mock_stub.Get.return_value = response

        with pytest.raises(MapdlRuntimeError):
            mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)


def test_get_non_interactive_mode(mapdl):
    previous_store_commands = mapdl._store_commands
    try:
        mapdl._store_commands = True

        with pytest.raises(MapdlRuntimeError):
            mapdl._get(entity="NODE", entnum="1", item1="U", it1num=1)
    finally:
        mapdl._store_commands = previous_store_commands


def test_cdread_all_resolves_both_archive_files():
    """CDREAD ALL prepares both the CDB and IGES archive paths."""
    mock_mapdl = MagicMock(spec=MapdlGrpc)
    mock_mapdl._get_file_name.side_effect = lambda fname, ext, default: (
        f"{fname}.{ext or default}"
    )
    mock_mapdl._get_file_path.side_effect = lambda fname, progress_bar: fname

    MapdlGrpc.cdread(mock_mapdl, "all", "model", "cdb")

    assert mock_mapdl._get_file_name.call_count == 2
    assert mock_mapdl._get_file_name.call_args_list[0].args == (
        "model",
        "cdb",
        "cdb",
    )
    assert mock_mapdl._get_file_name.call_args_list[1].args == (
        "model",
        "",
        "iges",
    )
    mock_mapdl.input.assert_called_once_with(
        "model.cdb",
        verbose=False,
        progress_bar=False,
        orig_cmd="CDREAD",
        cd_read_option="ALL",
        fnamei="model.iges",
    )


def test_cdread_all_accepts_explicit_iges_archive():
    """CDREAD ALL accepts an independently named IGES archive."""
    mock_mapdl = MagicMock(spec=MapdlGrpc)
    mock_mapdl._get_file_name.side_effect = lambda fname, ext, default: (
        f"{fname}.{ext or default}"
    )
    mock_mapdl._get_file_path.side_effect = lambda fname, progress_bar: fname

    MapdlGrpc.cdread(
        mock_mapdl,
        "ALL",
        "model",
        "cdb",
        fnamei="geometry",
        exti="iges",
    )

    mock_mapdl.input.assert_called_once_with(
        "model.cdb",
        verbose=False,
        progress_bar=False,
        orig_cmd="CDREAD",
        cd_read_option="ALL",
        fnamei="geometry.iges",
    )


def test_cdread_rejects_unknown_option():
    """CDREAD continues to reject unsupported options."""
    mock_mapdl = MagicMock(spec=MapdlGrpc)

    with pytest.raises(ValueError, match='Option "UNKNOWN" is not supported'):
        MapdlGrpc.cdread(mock_mapdl, "unknown", "model", "cdb")


def test_create_process_stds_queue_reuses_startup_stderr_reader():
    """The client keeps the launcher's stderr reader instead of adding a second one."""
    mock = _make_mock_mapdl()
    proc = _make_mock_process()
    proc.stdout = None
    proc._startup_stderr_queue = Queue()
    proc._startup_stderr_thread = Mock()

    with patch("ansys.mapdl.core.launcher._create_queue_for_std") as create_queue:
        create_queue.return_value = (None, None)
        MapdlGrpc._create_process_stds_queue(mock, proc)

    assert mock._stderr_queue is proc._startup_stderr_queue
    assert mock._stderr_thread is proc._startup_stderr_thread
    create_queue.assert_called_once_with(None)


class TestCloseProcessPipes:
    """Tests for MapdlGrpc._close_process_pipes."""

    def test_closes_open_stdout_and_stderr(self):
        """Open stdout and stderr PIPE handles are both closed."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()

        MapdlGrpc._close_process_pipes(mock, proc)

        proc.stdout.close.assert_called_once()
        proc.stderr.close.assert_called_once()

    def test_skips_already_closed_streams(self):
        """Already-closed streams are not closed again."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()
        proc.stdout.closed = True
        proc.stderr.closed = True

        MapdlGrpc._close_process_pipes(mock, proc)

        proc.stdout.close.assert_not_called()
        proc.stderr.close.assert_not_called()

    def test_skips_none_streams(self):
        """None stdout/stderr (e.g. file redirect) do not raise."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()
        proc.stdout = None
        proc.stderr = None

        MapdlGrpc._close_process_pipes(mock, proc)  # must not raise

    def test_oserror_is_logged_not_raised(self):
        """An OSError on close is logged at debug level and not re-raised."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()
        proc.stdout.close.side_effect = OSError("broken pipe")

        MapdlGrpc._close_process_pipes(mock, proc)  # must not raise

        mock._log.debug.assert_called()

    def test_closes_stdout_file_handle(self):
        """The _stdout_file_handle redirect is closed and nulled out."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()
        fh = Mock()
        fh.closed = False
        proc._stdout_file_handle = fh

        MapdlGrpc._close_process_pipes(mock, proc)

        fh.close.assert_called_once()
        assert proc._stdout_file_handle is None

    def test_skips_already_closed_file_handle(self):
        """An already-closed _stdout_file_handle is not closed again."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process()
        fh = Mock()
        fh.closed = True
        proc._stdout_file_handle = fh

        MapdlGrpc._close_process_pipes(mock, proc)

        fh.close.assert_not_called()


class TestTerminateProcess:
    """Tests for MapdlGrpc._terminate_process."""

    def test_terminate_called_when_process_running(self):
        """SIGTERM is sent when the process is still alive (poll() is None)."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process(poll_return=None)

        MapdlGrpc._terminate_process(mock, proc)

        proc.terminate.assert_called_once()

    def test_terminate_skipped_when_process_already_exited(self):
        """SIGTERM is not sent when the process has already exited."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process(poll_return=0)

        MapdlGrpc._terminate_process(mock, proc)

        proc.terminate.assert_not_called()

    def test_pipes_are_closed(self):
        """_close_process_pipes is called to close the pipes."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process(poll_return=None)
        mock._close_process_pipes = Mock()

        MapdlGrpc._terminate_process(mock, proc)

        mock._close_process_pipes.assert_called_once_with(proc)

    def test_sigkill_sent_on_timeout(self):
        """SIGKILL is sent when the process does not exit within 2 s."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process(poll_return=None)
        proc.wait.side_effect = [
            subprocess.TimeoutExpired(cmd="mapdl", timeout=2),
            None,
        ]

        MapdlGrpc._terminate_process(mock, proc)

        proc.kill.assert_called_once()

    def test_logs_debug_when_sigkill_also_times_out(self):
        """A debug message is logged when SIGKILL wait also times out."""
        mock = _make_mock_mapdl()
        proc = _make_mock_process(poll_return=None)
        proc.wait.side_effect = [
            subprocess.TimeoutExpired(cmd="mapdl", timeout=2),
            subprocess.TimeoutExpired(cmd="mapdl", timeout=2),
        ]

        MapdlGrpc._terminate_process(mock, proc)

        mock._log.debug.assert_called()


class TestJoinPipeDrainerThreads:
    """Tests for MapdlGrpc._join_pipe_drainer_threads."""

    def test_joins_all_alive_threads(self):
        """All three drainer threads are joined when alive."""
        mock = _make_mock_mapdl()
        for attr in ("_stdout_thread", "_stderr_thread", "_startup_stdout_thread"):
            t = MagicMock(spec=threading.Thread)
            t.is_alive.return_value = True
            setattr(mock, attr, t)

        MapdlGrpc._join_pipe_drainer_threads(mock)

        for attr in ("_stdout_thread", "_stderr_thread", "_startup_stdout_thread"):
            getattr(mock, attr).join.assert_called_once_with(timeout=2)

    def test_skips_none_threads(self):
        """None thread references are silently skipped."""
        mock = _make_mock_mapdl()
        # All three remain None

        MapdlGrpc._join_pipe_drainer_threads(mock)  # must not raise

    def test_skips_dead_threads(self):
        """Threads that are not alive are not joined."""
        mock = _make_mock_mapdl()
        t = MagicMock(spec=threading.Thread)
        t.is_alive.return_value = False
        mock._stdout_thread = t

        MapdlGrpc._join_pipe_drainer_threads(mock)

        t.join.assert_not_called()

    def test_logs_debug_when_thread_does_not_exit(self):
        """A debug message is logged when a thread is still alive after join."""
        mock = _make_mock_mapdl()
        t = MagicMock(spec=threading.Thread)
        t.is_alive.side_effect = [True, True]  # alive before AND after join
        t.name = "_stdout_thread"
        mock._stdout_thread = t

        MapdlGrpc._join_pipe_drainer_threads(mock)

        mock._log.debug.assert_called()

    def test_exiting_suppresses_logging_when_thread_does_not_exit(self):
        """``exiting=True`` suppresses the "did not exit in time" debug log."""
        mock = _make_mock_mapdl()
        t = MagicMock(spec=threading.Thread)
        t.is_alive.side_effect = [True, True]  # alive before AND after join
        t.name = "_stdout_thread"
        mock._stdout_thread = t

        MapdlGrpc._join_pipe_drainer_threads(mock, exiting=True)

        t.join.assert_called_once_with(timeout=2)
        mock._log.debug.assert_not_called()


class TestKillProcess:
    """Tests for MapdlGrpc._kill_process (orchestrator)."""

    def test_no_op_when_no_process(self):
        """_kill_process is a no-op when _mapdl_process is None."""
        mock = _make_mock_mapdl()
        mock._terminate_process = Mock()

        MapdlGrpc._kill_process(mock)

        mock._terminate_process.assert_not_called()

    def test_terminates_when_process_set(self):
        """_terminate_process is called; joining is deferred to _close_process."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = _make_mock_process()
        mock._terminate_process = Mock()

        MapdlGrpc._kill_process(mock)

        mock._terminate_process.assert_called_once_with(mock._mapdl_process)

    def test_lock_prevents_concurrent_double_teardown(self):
        """Concurrent calls serialize: the second waits for the first."""
        mock = _make_mock_mapdl()
        call_log = []
        t1_started = threading.Event()
        release_t1 = threading.Event()

        def slow_terminate(proc):
            call_log.append("start")
            t1_started.set()
            # t1 holds _process_close_lock for the whole call, so t2 is
            # guaranteed to block on it until release_t1 is set below,
            # regardless of scheduling — no arbitrary sleep needed.
            release_t1.wait(timeout=2)
            call_log.append("end")

        mock._terminate_process = slow_terminate
        mock._mapdl_process = _make_mock_process()

        t1 = threading.Thread(target=MapdlGrpc._kill_process, args=(mock,))
        t2 = threading.Thread(target=MapdlGrpc._kill_process, args=(mock,))
        t1.start()
        assert t1_started.wait(timeout=2)

        t2.start()
        release_t1.set()

        t1.join(timeout=2)
        t2.join(timeout=2)

        # The two "start"/"end" pairs must not interleave
        assert call_log == ["start", "end", "start", "end"]


class TestGetProcessExitSignal:
    """Tests for MapdlGrpc._get_process_exit_signal."""

    def test_no_process_handle(self):
        """Returns None when no process handle is stored."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = None

        assert MapdlGrpc._get_process_exit_signal(mock) is None

    def test_handle_without_poll(self):
        """Returns None when the handle has no 'poll' method (e.g. a bare
        psutil.Process from a remote/heuristic match)."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = object()

        assert MapdlGrpc._get_process_exit_signal(mock) is None

    def test_process_still_running(self):
        """Returns None when poll() reports the process is still alive."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = _make_mock_process(poll_return=None)

        assert MapdlGrpc._get_process_exit_signal(mock) is None

    def test_process_exited_normally(self):
        """Returns None for a non-negative (non-signal) return code."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = _make_mock_process(poll_return=0)

        assert MapdlGrpc._get_process_exit_signal(mock) is None

    def test_process_killed_by_sigkill(self):
        """Returns 9 (SIGKILL) when poll() reports -9."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = _make_mock_process(poll_return=-9)

        assert MapdlGrpc._get_process_exit_signal(mock) == 9

    def test_process_killed_by_other_signal(self):
        """Returns the signal number for any other negative return code."""
        mock = _make_mock_mapdl()
        mock._mapdl_process = _make_mock_process(poll_return=-11)  # SIGSEGV

        assert MapdlGrpc._get_process_exit_signal(mock) == 11


class TestRunExitedGuard:
    """The liveness guards live in ``_run``, ahead of ``self._busy = True``."""

    @staticmethod
    def _mock_for_run(channel_state="READY", exited=False):
        mock = _make_mock_mapdl()
        mock._mute = False
        mock._channel = Mock()
        mock.channel_state = channel_state
        mock.exited = exited
        mock._exited = exited
        mock._busy = False
        return mock

    @pytest.mark.parametrize("state", ["SHUTDOWN", "TRANSIENT_FAILURE"])
    def test_raises_on_fatal_channel_state(self, state):
        """A dead channel marks the instance exited and raises."""
        mock = self._mock_for_run(channel_state=state)

        with pytest.raises(MapdlExitedError, match=state):
            MapdlGrpc._run(mock, "/PREP7")

        assert mock._exited is True
        mock._send_command.assert_not_called()

    @pytest.mark.parametrize("state", ["IDLE", "READY", "CONNECTING"])
    def test_non_terminal_channel_state_is_not_fatal(self, state):
        """'CONNECTING' is a normal transient and must not kill the instance."""
        mock = self._mock_for_run(channel_state=state)
        mock._send_command.return_value = "OK"

        assert MapdlGrpc._run(mock, "/PREP7") == "OK"
        assert mock._exited is False

    def test_raises_when_already_exited(self):
        """An exited instance refuses to run commands."""
        mock = self._mock_for_run(exited=True)

        with pytest.raises(MapdlExitedError):
            MapdlGrpc._run(mock, "/PREP7")

        mock._send_command.assert_not_called()

    def test_guard_does_not_issue_an_rpc_per_command(self):
        """The guard reads the cached channel state, it does not call '_ctrl'."""
        mock = self._mock_for_run()
        mock._send_command.return_value = "OK"

        MapdlGrpc._run(mock, "/PREP7")

        mock._ctrl.assert_not_called()
        mock.is_alive.assert_not_called()

    def test_busy_is_cleared_when_the_command_raises(self):
        """'_busy' must not stay latched, or the guard is disabled forever."""
        mock = self._mock_for_run()
        mock._send_command.side_effect = MapdlRuntimeError("boom")

        with pytest.raises(MapdlRuntimeError):
            MapdlGrpc._run(mock, "/PREP7")

        assert mock._busy is False


class TestSendCommand:
    """``_send_command`` no longer carries a guard; it just sends."""

    def test_sends_the_command(self):
        """The command reaches the stub and the response is returned."""
        mock = _make_mock_mapdl()
        mock._exited = False
        mock._stub = MagicMock()
        resp = MagicMock()
        resp.response = "OK"
        mock._stub.SendCommand.future.return_value.result.return_value = resp

        result = MapdlGrpc._send_command(mock, "/PREP7")

        assert result == "OK"
        mock._stub.SendCommand.future.assert_called_once()


class TestCloseGrpcChannel:
    """Tests for MapdlGrpc._close_grpc_channel."""

    def test_closes_channel_and_nulls_reference(self):
        """The channel's close() is called and _channel is set to None."""
        mock = _make_mock_mapdl()
        channel = Mock()
        mock._channel = channel

        MapdlGrpc._close_grpc_channel(mock)

        channel.close.assert_called_once()
        assert mock._channel is None

    def test_noop_when_channel_is_none(self):
        """No error when _channel is already None."""
        mock = _make_mock_mapdl()
        mock._channel = None

        MapdlGrpc._close_grpc_channel(mock)  # must not raise

    def test_idempotent_second_call(self):
        """Calling twice is safe — second call is a no-op."""
        mock = _make_mock_mapdl()
        channel = Mock()
        mock._channel = channel

        MapdlGrpc._close_grpc_channel(mock)
        MapdlGrpc._close_grpc_channel(mock)

        channel.close.assert_called_once()

    def test_exception_on_close_is_logged_not_raised(self):
        """An exception from channel.close() is logged, not re-raised."""
        mock = _make_mock_mapdl()
        channel = Mock()
        channel.close.side_effect = RuntimeError("channel already gone")
        mock._channel = channel

        MapdlGrpc._close_grpc_channel(mock)  # must not raise

        mock._log.debug.assert_called()
        assert mock._channel is None

    def test_unsubscribes_callback_before_closing(self):
        """The connectivity callback is removed before the channel is closed."""
        mock = _make_mock_mapdl()
        channel = Mock()
        callback = lambda connectivity: None  # noqa: E731
        mock._channel = channel
        mock._connectivity_callback = callback

        MapdlGrpc._close_grpc_channel(mock)

        channel.unsubscribe.assert_called_once_with(callback)
        channel.close.assert_called_once()
        assert mock._connectivity_callback is None
        # Enforce ordering: unsubscribe() must happen strictly before close(),
        # so a regression that swaps the order is caught even though both
        # methods are still called exactly once.
        method_names = [call[0] for call in channel.mock_calls]
        assert method_names.index("unsubscribe") < method_names.index("close")

    def test_unsubscribe_failure_does_not_prevent_close(self):
        """A failing unsubscribe() is logged and close() still runs."""
        mock = _make_mock_mapdl()
        channel = Mock()
        channel.unsubscribe.side_effect = RuntimeError("not subscribed")
        mock._channel = channel
        mock._connectivity_callback = lambda connectivity: None  # noqa: E731

        MapdlGrpc._close_grpc_channel(mock)  # must not raise

        channel.close.assert_called_once()

    def test_exiting_suppresses_close_error_logging(self):
        """``exiting=True`` suppresses debug logging, even on close() failure."""
        mock = _make_mock_mapdl()
        channel = Mock()
        channel.close.side_effect = RuntimeError("channel already gone")
        mock._channel = channel

        MapdlGrpc._close_grpc_channel(mock, exiting=True)  # must not raise

        mock._log.debug.assert_not_called()
        assert mock._channel is None

    def test_exiting_suppresses_unsubscribe_error_logging(self):
        """``exiting=True`` also suppresses logging of unsubscribe() failures."""
        mock = _make_mock_mapdl()
        channel = Mock()
        channel.unsubscribe.side_effect = RuntimeError("not subscribed")
        mock._channel = channel
        mock._connectivity_callback = lambda connectivity: None  # noqa: E731

        MapdlGrpc._close_grpc_channel(mock, exiting=True)  # must not raise

        mock._log.debug.assert_not_called()
        channel.close.assert_called_once()


class TestConnectivityCallbackDoesNotLeakInstance:
    """The gRPC poll thread must not keep the MapdlGrpc instance alive.

    The callback registered by ``_subscribe_to_channel`` is held by gRPC for as
    long as the subscription lasts.  A strong reference to ``self`` there makes
    the instance uncollectable, so ``__del__`` never runs and the channel is
    never closed.
    """

    def test_callback_holds_only_a_weak_reference(self):
        """The instance is garbage-collected even while the callback lives on."""

        class _Dummy:
            """Minimal stand-in exposing what _subscribe_to_channel touches."""

            def __init__(self, channel):
                self._log = MagicMock()
                self._channel = channel
                self._channel_state = None
                self._connectivity_callback = None

            _subscribe_to_channel = MapdlGrpc._subscribe_to_channel

        channel = Mock()
        dummy = _Dummy(channel)
        dummy._subscribe_to_channel()

        # gRPC keeps the callback alive; emulate that.
        callback = channel.subscribe.call_args[0][0]
        ref = weakref.ref(dummy)

        del dummy
        gc.collect()

        assert ref() is None, "the connectivity callback leaked the instance"

        # A callback firing after collection must not raise.
        callback("READY")

    def test_callback_updates_state_while_instance_is_alive(self):
        """The weak reference still forwards updates for a live instance."""

        class _Dummy:
            def __init__(self, channel):
                self._log = MagicMock()
                self._channel = channel
                self._channel_state = None
                self._connectivity_callback = None

            _subscribe_to_channel = MapdlGrpc._subscribe_to_channel

        channel = Mock()
        dummy = _Dummy(channel)
        dummy._subscribe_to_channel()

        callback = channel.subscribe.call_args[0][0]
        callback("READY")

        assert dummy._channel_state == "READY"
        assert dummy._connectivity_callback is callback


def test_interpreter_exits_when_open_channel_is_collected_at_shutdown():
    """An instance with an open, subscribed channel must not hang Python exit (#4910).

    ``__del__`` runs during interpreter finalization, when the gRPC
    ``_poll_connectivity`` daemon thread can no longer run. Closing the
    channel there waits for that thread forever.
    """
    script = textwrap.dedent("""
        import gc, logging, threading, time
        import grpc
        from ansys.mapdl.core.mapdl_grpc import MapdlGrpc

        mapdl = MapdlGrpc.__new__(MapdlGrpc)  # no MAPDL needed
        mapdl._log = logging.getLogger("test-4910")
        mapdl._current_call = None
        mapdl._current_call_lock = threading.Lock()
        mapdl._channel = grpc.insecure_channel("127.0.0.1:1")
        mapdl._exited = True
        mapdl._subscribe_to_channel()
        time.sleep(1)  # let the poll thread start watching the channel
        # Pending cyclic garbage: only the GC run during finalization frees it.
        mapdl._self = mapdl
        gc.disable()
        del mapdl
        """)
    subprocess.run([sys.executable, "-c", script], timeout=60, check=True)  # nosec B603


def test_atexit_hook_closes_every_instance_even_if_one_fails():
    """One instance failing to close must not leave the others open at exit."""
    failing = MagicMock(spec=MapdlGrpc)
    failing._close_grpc_channel.side_effect = RuntimeError("channel already broken")
    healthy = MagicMock(spec=MapdlGrpc)

    instances = {id(failing): failing, id(healthy): healthy}
    with patch(
        "ansys.mapdl.core._mapdl_grpc.connection._SUBSCRIBED_INSTANCES", instances
    ):
        _close_grpc_channels_at_exit()

    failing._close_grpc_channel.assert_called_once_with(exiting=True)
    healthy._close_grpc_channel.assert_called_once_with(exiting=True)


def test_unhashable_subclass_is_subscribed_and_closed_at_exit():
    """A subclass with ``__hash__ = None`` must still register and close at exit."""

    class _UnhashableMapdl(MapdlGrpc):
        def __eq__(self, other):
            return self is other

    assert _UnhashableMapdl.__hash__ is None

    mapdl = _UnhashableMapdl.__new__(_UnhashableMapdl)  # no MAPDL needed
    mapdl._log = MagicMock()
    channel = Mock()
    mapdl._channel = channel

    with patch(
        "ansys.mapdl.core._mapdl_grpc.connection._SUBSCRIBED_INSTANCES",
        weakref.WeakValueDictionary(),
    ):
        mapdl._subscribe_to_channel()
        channel.subscribe.assert_called_once()
        callback = channel.subscribe.call_args[0][0]

        _close_grpc_channels_at_exit()

    channel.unsubscribe.assert_called_once_with(callback)
    channel.close.assert_called_once()
    assert mapdl._channel is None


class TestConnectivityCancelsInFlightCall:
    """The connectivity callback cancels a call once the channel is confirmed
    dead, instead of leaving it to hang until MAPDL eventually answers."""

    class _Dummy:
        """Minimal stand-in exposing what the connectivity callback touches."""

        def __init__(self, channel):
            self._log = MagicMock()
            self._channel = channel
            self._channel_state = None
            self._connectivity_callback = None
            self._current_call = None
            self._current_call_lock = threading.Lock()

        _subscribe_to_channel = MapdlGrpc._subscribe_to_channel
        _cancel_call_if_pending = MapdlGrpc._cancel_call_if_pending

    def test_cancels_call_when_channel_becomes_transient_failure(self):
        """A pending call is cancelled once the channel goes unhealthy."""
        channel = Mock()
        dummy = self._Dummy(channel)
        dummy._subscribe_to_channel()
        callback = channel.subscribe.call_args[0][0]

        call = Mock()
        call.done.return_value = False
        dummy._current_call = call

        callback(grpc.ChannelConnectivity.TRANSIENT_FAILURE)

        call.cancel.assert_called_once()

    def test_cancels_call_when_channel_shuts_down(self):
        """A pending call is cancelled once the channel shuts down."""
        channel = Mock()
        dummy = self._Dummy(channel)
        dummy._subscribe_to_channel()
        callback = channel.subscribe.call_args[0][0]

        call = Mock()
        call.done.return_value = False
        dummy._current_call = call

        callback(grpc.ChannelConnectivity.SHUTDOWN)

        call.cancel.assert_called_once()

    def test_does_not_cancel_on_ready(self):
        """A healthy transition must not touch any tracked call."""
        channel = Mock()
        dummy = self._Dummy(channel)
        dummy._subscribe_to_channel()
        callback = channel.subscribe.call_args[0][0]

        call = Mock()
        call.done.return_value = False
        dummy._current_call = call

        callback(grpc.ChannelConnectivity.READY)

        call.cancel.assert_not_called()

    def test_does_not_cancel_an_already_completed_call(self):
        """A call that already finished must not be cancelled."""
        channel = Mock()
        dummy = self._Dummy(channel)
        dummy._subscribe_to_channel()
        callback = channel.subscribe.call_args[0][0]

        call = Mock()
        call.done.return_value = True
        dummy._current_call = call

        callback(grpc.ChannelConnectivity.TRANSIENT_FAILURE)

        call.cancel.assert_not_called()

    def test_no_error_when_no_call_is_in_flight(self):
        """The callback must not raise when nothing is currently tracked."""
        channel = Mock()
        dummy = self._Dummy(channel)
        dummy._subscribe_to_channel()
        callback = channel.subscribe.call_args[0][0]

        callback(grpc.ChannelConnectivity.TRANSIENT_FAILURE)  # must not raise


class TestTrackCallAndUntrackCall:
    """``_track_call``/``_untrack_call`` are the only two places allowed to
    mutate '_current_call', both funnelling through '_current_call_lock'."""

    class _Dummy:
        """Minimal stand-in exposing what these methods touch."""

        def __init__(self):
            self._current_call = None
            self._current_call_lock = threading.Lock()

        _track_call = MapdlGrpc._track_call
        _untrack_call = MapdlGrpc._untrack_call

    def test_track_call_records_the_call(self):
        """Tracking a call exposes it as '_current_call'."""
        dummy = self._Dummy()
        call = Mock()

        dummy._track_call(call)

        assert dummy._current_call is call

    def test_untrack_call_clears_its_own_call(self):
        """Untracking the currently tracked call clears it."""
        dummy = self._Dummy()
        call = Mock()
        dummy._track_call(call)

        dummy._untrack_call(call)

        assert dummy._current_call is None

    def test_untrack_call_does_not_clear_a_newer_call(self):
        """A newer call tracked by a concurrent invocation is not cleared by
        an older one being untracked afterwards."""
        dummy = self._Dummy()
        call_a = Mock()
        call_b = Mock()
        dummy._track_call(call_a)

        # Simulate a second, concurrent call replacing the tracked call
        # before the first one is untracked.
        dummy._track_call(call_b)
        dummy._untrack_call(call_a)

        assert dummy._current_call is call_b


class TestWatchedCall:
    """``_watched_call`` tracks and releases the in-flight call."""

    class _Dummy:
        """Minimal stand-in exposing what '_watched_call' touches."""

        def __init__(self):
            self._current_call = None
            self._current_call_lock = threading.Lock()

        _track_call = MapdlGrpc._track_call
        _untrack_call = MapdlGrpc._untrack_call
        _watched_call = MapdlGrpc._watched_call

    def test_tracks_call_and_clears_it_afterwards(self):
        """The call is exposed as '_current_call' only while inside the
        context manager."""
        dummy = self._Dummy()

        call = Mock()
        with dummy._watched_call(call) as tracked:
            assert tracked is call
            assert dummy._current_call is call

        assert dummy._current_call is None

    def test_clears_only_its_own_call(self):
        """A newer call tracked by a concurrent invocation is not cleared."""
        dummy = self._Dummy()

        call_a = Mock()
        call_b = Mock()
        with dummy._watched_call(call_a):
            # Simulate a second, concurrent call replacing the tracked call
            # before the first one's context manager exits.
            dummy._current_call = call_b

        assert dummy._current_call is call_b


class TestCtrlExitHardTimeout:
    """``_ctrl("exit")`` must not hang when gRPC ignores its own deadline."""

    class _Dummy:
        def __init__(self, stub, local=True):
            self._log = MagicMock()
            self._stub = stub
            self._local = local

        _ctrl = MapdlGrpc._ctrl
        _ctrl_raw = MapdlGrpc._ctrl_raw
        _ctrl_exit = MapdlGrpc._ctrl_exit

    @pytest.mark.parametrize("finalizing", [False, True])
    def test_ignores_expected_grpc_error(self, finalizing):
        stub = Mock()
        stub.Ctrl.side_effect = _InactiveRpcError(MagicMock())
        dummy = self._Dummy(stub)

        with patch(
            "ansys.mapdl.core._mapdl_grpc.health.sys.is_finalizing",
            return_value=finalizing,
        ):
            dummy._ctrl("exit")

        stub.Ctrl.assert_called_once()
        dummy._log.warning.assert_not_called()

    @pytest.mark.parametrize("finalizing", [False, True])
    def test_reraises_unexpected_errors(self, finalizing):
        stub = Mock()
        stub.Ctrl.side_effect = ValueError("boom")
        dummy = self._Dummy(stub)

        with (
            patch(
                "ansys.mapdl.core._mapdl_grpc.health.sys.is_finalizing",
                return_value=finalizing,
            ),
            pytest.raises(ValueError, match="boom"),
        ):
            dummy._ctrl("exit")

    @pytest.mark.parametrize(
        "local,expected",
        [(True, "process cleanup"), (False, "remote MAPDL server might still")],
    )
    def test_does_not_hang_when_the_call_never_returns(self, local, expected):
        release = threading.Event()
        stub = Mock()
        stub.Ctrl.side_effect = lambda *args, **kwargs: release.wait(30)
        dummy = self._Dummy(stub, local=local)

        try:
            with patch(
                "ansys.mapdl.core._mapdl_grpc.health.CTRL_EXIT_HARD_TIMEOUT_BUFFER_S",
                0.1,
            ):
                start = time.monotonic()
                dummy._ctrl("exit", timeout=0.1)
                elapsed = time.monotonic() - start
        finally:
            release.set()

        assert elapsed < 5
        dummy._log.warning.assert_called_once()
        assert expected in dummy._log.warning.call_args.args[-1]

    def test_does_not_start_a_thread_when_finalizing(self):
        stub = Mock()
        dummy = self._Dummy(stub)

        with (
            patch(
                "ansys.mapdl.core._mapdl_grpc.health.sys.is_finalizing",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core._mapdl_grpc.health.threading.Thread"
            ) as mock_thread,
        ):
            dummy._ctrl("exit")

        mock_thread.assert_not_called()
        stub.Ctrl.assert_called_once()


class TestExitMapdlRunsCloseProcessDespiteServerErrors:
    """``_exit_mapdl`` must still kill the process if asking it to exit fails."""

    @pytest.mark.parametrize("failing", ["_cache_pids", "_exit_mapdl_server"])
    def test_close_process_runs_when_a_previous_step_raises(self, failing):
        dummy = MagicMock(spec=MapdlGrpc)
        dummy._log = MagicMock()
        dummy._local = True
        getattr(dummy, failing).side_effect = RuntimeError("boom")

        MapdlGrpc._exit_mapdl(dummy, "/some/path")

        dummy._exit_mapdl_server.assert_called_once()
        dummy._close_process.assert_called_once()
        dummy._remove_lock_file.assert_called_once()

    def test_keeps_previous_pids_when_cache_pids_raises(self):
        dummy = MagicMock(spec=MapdlGrpc)
        dummy._log = MagicMock()
        dummy._local = True
        dummy._pids = [111, 222]

        def _failing_cache_pids():
            dummy._pids = []
            raise OSError("boom")

        dummy._cache_pids.side_effect = _failing_cache_pids

        MapdlGrpc._exit_mapdl(dummy, "/some/path")

        assert dummy._pids == [111, 222]
        dummy._close_process.assert_called_once()


class TestDisconnectButLeaveMapdlRunning:
    """``exit()`` always releases the client side, even when MAPDL survives.

    Closing a gRPC channel does not stop the MAPDL server, so the paths that
    deliberately leave MAPDL running must still release the channel and the
    PIPE-drainer threads, otherwise their daemon threads leak.
    """

    @staticmethod
    def _mock_for_exit(start_instance=True, launched=True):
        mock = _make_mock_mapdl()
        mock.exited = False
        mock._exited = False
        mock._exiting = False
        mock._path = ""
        mock._start_instance = start_instance
        mock._launched = launched
        return mock

    @pytest.mark.parametrize(
        "start_instance,launched", [(False, True), (True, False), (False, False)]
    )
    def test_disconnects_when_pymapdl_did_not_launch_mapdl(
        self, start_instance, launched
    ):
        """MAPDL is left running, but the channel is released."""
        mock = self._mock_for_exit(start_instance, launched)

        MapdlGrpc.exit(mock)

        mock._disconnect_but_leave_mapdl_running.assert_called_once()
        mock._release_resources.assert_not_called()

    def test_disconnects_when_building_the_gallery(self):
        """Each gallery example owns its instance, so the channel must close."""
        mock = self._mock_for_exit()

        with patch("ansys.mapdl.core.BUILDING_GALLERY", True):
            MapdlGrpc.exit(mock)

        mock._disconnect_but_leave_mapdl_running.assert_called_once()
        mock._release_resources.assert_not_called()

    def test_force_still_releases_everything(self):
        """force=True performs the full teardown instead."""
        mock = self._mock_for_exit(start_instance=False, launched=False)

        MapdlGrpc.exit(mock, force=True)

        mock._release_resources.assert_called_once()
        mock._disconnect_but_leave_mapdl_running.assert_not_called()

    def test_closes_channel_joins_threads_and_marks_exited(self):
        """The helper releases both resources and reports the instance dead."""
        mock = _make_mock_mapdl()
        mock._exited = False

        MapdlGrpc._disconnect_but_leave_mapdl_running(mock)

        mock._close_grpc_channel.assert_called_once()
        mock._join_pipe_drainer_threads.assert_called_once()
        assert mock._exited is True

    def test_a_failing_close_does_not_prevent_the_join(self):
        """Each step is independent so one failure cannot leak the other."""
        mock = _make_mock_mapdl()
        mock._exited = False
        mock._close_grpc_channel.side_effect = RuntimeError("boom")

        MapdlGrpc._disconnect_but_leave_mapdl_running(mock)

        mock._join_pipe_drainer_threads.assert_called_once()
        assert mock._exited is True

    def test_a_failing_join_is_logged_on_the_deterministic_path(self):
        """A failure joining the PIPE-drainer threads is logged when exiting=False.

        Complements ``test_a_failing_close_does_not_prevent_the_join``, which
        only exercises the channel-close failure branch: this covers the
        analogous failure branch for ``_join_pipe_drainer_threads``.
        """
        mock = _make_mock_mapdl()
        mock._exited = False
        mock._join_pipe_drainer_threads.side_effect = RuntimeError("boom")

        MapdlGrpc._disconnect_but_leave_mapdl_running(mock)

        mock._close_grpc_channel.assert_called_once()
        mock._log.debug.assert_called_once()
        assert mock._exited is True

    def test_exiting_is_forwarded_to_channel_close_and_thread_join(self):
        """``exiting=True`` is forwarded to both helper calls.

        Regression test for https://github.com/ansys/pymapdl/issues/4728:
        ``__del__``'s early-exit branch relies on this forwarding to suppress
        logging that is unreliable during interpreter shutdown.
        """
        mock = _make_mock_mapdl()
        mock._exited = False

        MapdlGrpc._disconnect_but_leave_mapdl_running(mock, exiting=True)

        mock._close_grpc_channel.assert_called_once_with(exiting=True)
        mock._join_pipe_drainer_threads.assert_called_once_with(exiting=True)
        assert mock._exited is True

    def test_exiting_suppresses_own_error_logging(self):
        """``exiting=True`` suppresses this method's own debug logging."""
        mock = _make_mock_mapdl()
        mock._exited = False
        mock._close_grpc_channel.side_effect = RuntimeError("boom")
        mock._join_pipe_drainer_threads.side_effect = RuntimeError("boom too")

        MapdlGrpc._disconnect_but_leave_mapdl_running(mock, exiting=True)

        mock._log.debug.assert_not_called()
        assert mock._exited is True

    def test_already_exited_still_releases_the_client_side(self):
        """A crashed instance flagged by an error handler must still be freed."""
        mock = self._mock_for_exit()
        mock.exited = True
        mock._exited = True

        MapdlGrpc.exit(mock)

        mock._disconnect_but_leave_mapdl_running.assert_called_once()
        mock._release_resources.assert_not_called()


class TestEnsureChannel:
    """A closed gRPC channel cannot be reopened; it must be rebuilt."""

    def test_rebuilds_and_resubscribes_when_the_channel_was_closed(self):
        """'_close_grpc_channel' clears '_channel', so reconnecting rebuilds it."""
        mock = _make_mock_mapdl()
        mock._channel = None
        mock._ip = "127.0.0.1"
        mock._port = 50052
        new_channel = Mock()
        mock._create_channel.return_value = new_channel

        MapdlGrpc._ensure_channel(mock)

        mock._create_channel.assert_called_once_with("127.0.0.1", 50052)
        assert mock._channel is new_channel
        mock._subscribe_to_channel.assert_called_once()

    def test_is_a_no_op_when_the_channel_is_still_open(self):
        """An open channel must never be replaced underneath a live session."""
        mock = _make_mock_mapdl()
        channel = Mock()
        mock._channel = channel

        MapdlGrpc._ensure_channel(mock)

        mock._create_channel.assert_not_called()
        mock._subscribe_to_channel.assert_not_called()
        assert mock._channel is channel

    def test_reconnect_rebuilds_the_channel_and_clears_exited(self):
        """'reconnect_to_mapdl' resurrects an instance released by 'exit()'."""
        mock = _make_mock_mapdl()
        mock._timeout = 5
        mock._exited = True

        MapdlGrpc.reconnect_to_mapdl(mock)

        mock._connect_to_mapdl.assert_called_once_with(5)
        assert mock._exited is False

    def test_connect_to_mapdl_ensures_the_channel_first(self):
        """The channel must exist before '_multi_connect' uses it."""
        mock = _make_mock_mapdl()

        MapdlGrpc._connect_to_mapdl(mock, timeout=5)

        mock._ensure_channel.assert_called_once()
        mock._multi_connect.assert_called_once_with(timeout=5)


# `MapdlGrpc.get_variable` now returns a `LazyArray` backed by a private,
# per-call parameter name instead of eagerly downloading through a shared
# "temp_var" parameter. See `tests/test_lazy_array.py` for its coverage
# (notably `test_get_variable_uses_distinct_private_parameters`).


# Command Status: the name and elapsed time of long commands.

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
