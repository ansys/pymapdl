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

import os
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil
import pytest

from common import (
    free_mapdl_port,
    handle_dead_mapdl,
    mapdl_process_is_dead,
    relaunch_dead_mapdl,
)

# A child that listens on a port, then sleeps: like an MPI worker that
# survived MAPDL and still holds the gRPC port.
_LISTENER = (
    "import socket, sys, time\n"
    "s = socket.socket()\n"
    "s.bind(('127.0.0.1', int(sys.argv[1])))\n"
    "s.listen()\n"
    "print('ready', flush=True)\n"
    "time.sleep(60)\n"
)


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def leftover_on_port(tmp_path):
    """A process outside the run dir that keeps a port listening."""
    port = _free_port()
    # '_base_executable': a venv 'python.exe' on Windows is a stub that runs
    # the real interpreter as a child, which would hold the socket instead.
    proc = subprocess.Popen(
        [sys._base_executable, "-c", _LISTENER, str(port)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
    )
    assert proc.stdout.readline().strip() == b"ready"
    yield port, proc
    if proc.poll() is None:
        proc.kill()
    proc.wait()


@pytest.fixture
def run_dir(tmp_path):
    (tmp_path / "file.err").write_text("err text")
    (tmp_path / "file.out").write_text("out text")
    return tmp_path


@pytest.fixture(scope="module")
def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()  # reaped, so the pid no longer exists
    return proc.pid


def fake_mapdl(run_dir, pid):
    # Client flags say "dead" on purpose: only the OS process must decide.
    # No 'directory': reading it on a dead MAPDL would query the server.
    return SimpleNamespace(exited=True, is_alive=False, _pids=[pid], _path=str(run_dir))


class FakeRelaunch:
    def __init__(self):
        self.calls = []

    def __call__(self, mapdl, test_name):
        self.calls.append(test_name)


def test_process_check_ignores_client_flags(run_dir, dead_pid):
    assert not mapdl_process_is_dead(fake_mapdl(run_dir, os.getpid()))
    assert mapdl_process_is_dead(fake_mapdl(run_dir, dead_pid))


def test_unknown_pids_are_not_dead(run_dir):
    assert not mapdl_process_is_dead(fake_mapdl(run_dir, None))


def test_alive_process_does_nothing_even_if_client_looks_exited(run_dir):
    """A test that mocks 'is_alive' or calls 'exit()' must not count as a death."""
    relaunch = FakeRelaunch()
    state = {}

    msg = handle_dead_mapdl(fake_mapdl(run_dir, os.getpid()), "t::a", state, relaunch)

    assert msg is None
    assert relaunch.calls == []
    assert not list(run_dir.glob("crash-*"))


def test_first_death_saves_files_and_relaunches_once(run_dir, dead_pid):
    relaunch = FakeRelaunch()
    state = {}

    msg = handle_dead_mapdl(fake_mapdl(run_dir, dead_pid), "t::a", state, relaunch)

    assert msg == "MAPDL died after t::a; relaunched (1/1 this session)"
    assert relaunch.calls == ["t::a"]
    assert (run_dir / "crash-1" / "file.err").read_text() == "err text"
    assert (run_dir / "crash-1" / "file.out").read_text() == "out text"


def test_second_death_saves_files_and_does_not_relaunch(run_dir, dead_pid):
    relaunch = FakeRelaunch()
    state = {}
    handle_dead_mapdl(fake_mapdl(run_dir, dead_pid), "t::a", state, relaunch)

    msg = handle_dead_mapdl(fake_mapdl(run_dir, dead_pid), "t::b", state, relaunch)

    assert msg == (
        f"MAPDL died again after t::b; not relaunching (PIDs [{dead_pid}] are gone)"
    )
    assert relaunch.calls == ["t::a"]
    assert (run_dir / "crash-2" / "file.err").read_text() == "err text"
    assert (run_dir / "crash-2" / "file.out").read_text() == "out text"


def test_relaunch_tracks_the_server_started_after_the_launcher_returns(run_dir):
    """On Linux the launched PID is a wrapper; the real server appears later."""
    mapdl = Mock(_port=_free_port(), _path=str(run_dir))
    wrapper_pid = 999_999_999  # gone by the time we look, like a finished wrapper
    server = []

    def start_server_on_reconnect():
        server.append(
            subprocess.Popen(
                [sys._base_executable, "-c", "import time; time.sleep(30)"],
                cwd=run_dir,
            )
        )

    mapdl.reconnect_to_mapdl.side_effect = start_server_on_reconnect
    with patch(
        "common.launch_mapdl_process",
        return_value=("127.0.0.1", mapdl._port, wrapper_pid),
    ) as launch:
        try:
            pids = relaunch_dead_mapdl(mapdl, "t::a")
        finally:
            for proc in server:
                proc.kill()
                proc.wait()

    assert launch.call_args.kwargs["port"] == mapdl._port
    assert launch.call_args.kwargs["run_location"] == mapdl._path
    mapdl._close_grpc_channel.assert_called_once_with()
    mapdl.reconnect_to_mapdl.assert_called_once_with()
    assert mapdl._mapdl_process is None
    assert server[0].pid in pids
    assert mapdl._pids == pids
    # Old '.err' files are removed so the launcher waits for the new MAPDL.
    assert not list(run_dir.glob("*.err"))


def test_relaunch_kills_a_leftover_holding_the_port_before_launching(
    run_dir, leftover_on_port
):
    """A surviving MAPDL child keeps the port: the launcher would refuse it."""
    port, leftover = leftover_on_port
    mapdl = Mock(_port=port, _path=str(run_dir))
    seen_at_launch = {}

    def launch(**kwargs):
        seen_at_launch["leftover_running"] = leftover.poll() is None
        seen_at_launch["port_bindable"] = _port_bindable(port)
        return ("127.0.0.1", port, os.getpid())

    with patch("common.launch_mapdl_process", side_effect=launch):
        relaunch_dead_mapdl(mapdl, "t::a")

    assert seen_at_launch == {"leftover_running": False, "port_bindable": True}


def test_free_mapdl_port_kills_processes_left_in_the_run_dir(run_dir):
    leftover = subprocess.Popen(
        [sys._base_executable, "-c", "import time; time.sleep(60)"], cwd=run_dir
    )
    try:
        _wait_for_cwd(leftover.pid, run_dir)
        free_mapdl_port(_free_port(), run_dir, timeout=10)
        assert leftover.wait(timeout=10) is not None
    finally:
        if leftover.poll() is None:
            leftover.kill()
            leftover.wait()


def test_free_mapdl_port_names_the_blocker_when_it_cannot_be_freed(
    run_dir, leftover_on_port
):
    port, leftover = leftover_on_port
    with (
        patch("common._kill_tree"),  # simulate a process we are not allowed to kill
        pytest.raises(RuntimeError, match=rf"Port {port} is still used by PID"),
    ):
        free_mapdl_port(port, run_dir, timeout=1)
    assert leftover.poll() is None


def test_free_mapdl_port_never_kills_the_current_process(run_dir):
    with patch("common._kill_tree") as kill:
        free_mapdl_port(_free_port(), run_dir, timeout=1)
    killed = [call.args[0].pid for call in kill.call_args_list]
    assert os.getpid() not in killed


def _port_bindable(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _wait_for_cwd(pid, path, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if os.path.samefile(psutil.Process(pid).cwd(), path):
                return
        except (psutil.Error, OSError):
            pass
        time.sleep(0.1)
    raise AssertionError(f"PID {pid} never reported cwd {path}")
