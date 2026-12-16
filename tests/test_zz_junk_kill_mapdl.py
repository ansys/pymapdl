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

"""JUNK, never merge: kill MAPDL once to prove the suite relaunches it."""

import time
import warnings

import psutil
import pytest

from conftest import ON_LOCAL, START_INSTANCE

_killed = False


@pytest.mark.skipif(
    not (START_INSTANCE and ON_LOCAL), reason="Only when the suite owns MAPDL"
)
def test_kill_mapdl_once(mapdl):
    global _killed
    if _killed:
        pytest.skip("MAPDL was already killed once in this session")
    _killed = True

    procs = [psutil.Process(pid) for pid in mapdl._pids if psutil.pid_exists(pid)]
    assert procs, f"no live MAPDL pid in {mapdl._pids}"
    # Kill only the tracked PIDs: a crash can leave MPI workers behind too,
    # and the relaunch must cope with them. Print them so the log shows it.
    for proc in procs:
        proc.kill()
    psutil.wait_procs(procs, timeout=30)

    deadline = time.time() + 30
    while mapdl.is_alive and time.time() < deadline:
        time.sleep(1)
    assert not mapdl.is_alive, "MAPDL still looks alive after SIGKILL"

    survivors = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            on_port = any(
                conn.laddr and conn.laddr.port == mapdl._port
                for conn in proc.net_connections(kind="inet")
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if on_port:
            survivors.append(
                f"{proc.info['pid']} {proc.info['name']} "
                f"{' '.join(proc.info['cmdline'] or [])[:150]}"
            )
    # A warning, not print(): it shows in the summary even when the test passes.
    warnings.warn(
        f"JUNK: killed {mapdl._pids}; still on port {mapdl._port}: {survivors}"
    )
