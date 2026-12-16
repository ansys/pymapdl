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

"""Shared testing module"""

from collections import namedtuple
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Dict, List

import psutil

from ansys.mapdl.core import LOG, Mapdl
from ansys.mapdl.core.errors import MapdlConnectionError
from ansys.mapdl.core.launcher import launch_mapdl, launch_mapdl_process
from ansys.mapdl.core.launcher.environment import is_ubuntu as _is_ubuntu
from ansys.mapdl.core.launcher.network import _is_mapdl_process as is_ansys_process

PROCESS_OK_STATUS = [
    psutil.STATUS_RUNNING,  #
    psutil.STATUS_SLEEPING,  #
    psutil.STATUS_DISK_SLEEP,
    psutil.STATUS_DEAD,
    psutil.STATUS_PARKED,  # (Linux)
    psutil.STATUS_IDLE,  # (Linux, macOS, FreeBSD)
]

Node = namedtuple("Node", ["number", "x", "y", "z", "thx", "thy", "thz"])
Element = namedtuple(
    "Element",
    [
        "number",
        "material",
        "type",
        "real_const",
        "coord_system",
        "section",
        "node_numbers",
    ],
)


# Set if on local
def is_on_local():
    if os.environ.get("ON_LOCAL"):
        return os.environ.get("ON_LOCAL").lower() == "true"

    if os.environ.get("ON_REMOTE"):
        return os.environ.get("ON_REMOTE").lower() == "true"

    if os.environ.get("PYMAPDL_START_INSTANCE"):
        return (
            os.environ.get("PYMAPDL_START_INSTANCE").lower() != "false"
        )  # default is false

    from ansys.tools.common.path import find_mapdl

    _, rver = find_mapdl()

    if rver:
        return True
    else:
        return False


# Set if on CI
def is_on_ci():
    return os.environ.get("ON_CI", "").lower() == "true"


# Set if on ubuntu
def is_on_ubuntu():
    envvar = os.environ.get("ON_UBUNTU")

    if envvar is not None:
        return envvar.lower() == "true"

    return _is_ubuntu()


def has_grpc():
    envvar = os.environ.get("HAS_GRPC")

    if envvar is not None:
        return envvar.lower().strip() == "true"

    if testing_minimal():
        return True

    try:
        from ansys.tools.common.path import find_mapdl
    except ModuleNotFoundError:
        return True

    _, rver = find_mapdl()

    if rver:
        rver = int(rver * 10)
        return int(rver) >= 211
    else:
        return True  # In remote mode, assume gRPC by default.


def has_dpf():
    return bool(os.environ.get("HAS_DPF", "false").lower() == "true")


def is_smp():
    return os.environ.get("DISTRIBUTED_MODE", "smp").lower().strip() == "smp"


def support_plotting():
    envvar = os.environ.get("SUPPORT_PLOTTING")

    if envvar is not None:
        return envvar.lower().strip() == "true"

    if testing_minimal():
        return False

    try:
        import pyvista

        return pyvista.system_supports_plotting()

    except ModuleNotFoundError:
        return False


def testing_minimal():
    return os.environ.get("TESTING_MINIMAL", "NO").upper().strip() in ["YES", "TRUE"]


def debug_testing() -> bool:
    if "PYMAPDL_DEBUG_TESTING" in os.environ:
        debug_testing = os.environ["PYMAPDL_DEBUG_TESTING"]

        if debug_testing.lower() in ["true", "false", "yes", "no"]:
            return debug_testing.lower() in ["true", "yes"]
        else:
            return debug_testing

    else:
        return False


def testing_dpf_backend() -> bool:
    return os.environ.get("TEST_DPF_BACKEND", "NO").upper().strip() in ["YES", "TRUE"]


def is_float(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def is_just_floats(s: str, delimiter=None):
    if delimiter is None:
        entries = s.split()
    else:
        entries = s.split(delimiter)
    if not entries:
        return False
    for entry in entries:
        if not is_float(entry.strip()):
            return False
    return True


def get_details_of_nodes(mapdl_) -> Dict[int, Node]:
    string = mapdl_.nlist("ALL")
    rows = string.split("\n")
    nodes = {}
    for row in rows:
        if is_just_floats(row):
            row_values = [v for v in row.split(" ") if v != ""]
            node = int(row_values[0])
            nodes[node] = Node(node, *[float(rv) for rv in row_values[1:]])
    return nodes


def get_details_of_elements(mapdl_) -> Dict[int, Node]:
    string = mapdl_.elist("ALL")
    # string = string.split(' ELEM ')[1]
    # string = string.split('\n', 1)[1]
    rows = string.split("\n")
    elements = {}
    for row in rows:
        if is_just_floats(row):
            row_values = [v for v in row.split(" ") if v != ""]
            args = [int(rv) for rv in row_values[:6]]
            # todo: Node numbers can go over multiple lines, which makes
            #  parsing them properly a real pain. So for now I'll leave
            #  this as is and work on a better version in the future
            if len(args) == 6:
                elements[args[0]] = Element(*args, node_numbers=None)  # type: ignore
    return elements


def log_start_test(mapdl: Mapdl, test_name: str) -> None:
    """Print the current test to the MAPDL log file and console output."""
    # To see it also in MAPDL terminal output
    if len(test_name) > 75:
        # terminal output is limited to 75 characters
        test_name_ = test_name.split("::")
        if len(test_name_) > 2:
            types_ = ["File path", "Test class", "Method"]
        else:
            types_ = ["File path", "Test function"]

        mapdl.com("Running test in:", mute=True)

        for type_, name_ in zip(types_, test_name_):
            mapdl.com(f"    {type_}: {name_}", mute=True)

    else:
        mapdl.com(f"Running test: {test_name}", mute=True)


def log_end_test(mapdl: Mapdl, test_name: str) -> None:
    mapdl.com("!", mute=True)
    mapdl.com(f"! End of test: {test_name.split('::')[1]}"[:639], mute=True)
    mapdl.com("!", mute=True)


def restart_mapdl(mapdl: Mapdl, test_name: str = "") -> Mapdl:
    """Restart MAPDL after a failed test"""
    from conftest import ON_LOCAL

    def is_exited(mapdl: Mapdl):
        return not mapdl.is_alive

    LOG.debug("Checking if MAPDL is exited...")
    if mapdl.exited or is_exited(mapdl):

        if ON_LOCAL:
            # First we try to reconnect
            try:
                LOG.debug("Reconnecting to MAPDL...")
                mapdl.reconnect_to_mapdl(timeout=5)
                assert mapdl.finish()

                LOG.debug("Reconnected to MAPDL successfully.")
                return mapdl

            except MapdlConnectionError as e:
                LOG.warning(
                    f"Failed to reconnect to MAPDL... Attempting to relaunch MAPDL.\n{str(e)}"
                )

            # Killing the instance (just in case)
            try:

                LOG.debug("Exiting MAPDL...")
                mapdl.exit(force=True)
            except Exception as e:
                LOG.warning(f"Failed to exit MAPDL: {str(e)}")

            # Relaunching MAPDL
            LOG.debug("Relaunching MAPDL...")
            new_mapdl = launch_mapdl(
                port=mapdl._port,
                override=True,
                run_location=mapdl._path,
                cleanup_on_exit=mapdl._cleanup,
                license_server_check=False,
                timeout=10,
            )
            LOG.info("MAPDL died during testing, relaunched.")

            LOG.debug("Closing old channel...")
            new_mapdl.channel.close()  # close the old channel
            del new_mapdl  # delete the old mapdl instance

            # Restoring the configuration
            mapdl._exited = False

        else:
            # In remote mode, we just try to reconnect
            LOG.debug("Remote MAPDL is exited, trying to reconnect...")
            mapdl.reconnect_to_mapdl(timeout=10)

        assert mapdl.finish()
        assert mapdl.prep7()

        LOG.info("Successfully relaunched/re-connected to MAPDL")

    return mapdl


def _processes_in(run_dir: Path) -> List[int]:
    """PIDs of live processes whose working directory is ``run_dir``."""
    pids = []
    for proc in psutil.process_iter(["pid", "cwd"]):
        try:
            if proc.info["cwd"] and Path(proc.info["cwd"]).resolve() == run_dir:
                pids.append(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return pids


def _listeners_on(port: int) -> List[psutil.Process]:
    """Processes with a listening socket on ``port``."""
    found = []
    for proc in psutil.process_iter():
        try:
            if any(
                conn.laddr and conn.laddr.port == port and conn.status == "LISTEN"
                for conn in proc.net_connections(kind="inet")
            ):
                found.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


def _kill_tree(proc: psutil.Process) -> None:
    try:
        family = [*proc.children(recursive=True), proc]
    except psutil.NoSuchProcess:
        return
    for member in family:
        try:
            member.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(family, timeout=10)


def free_mapdl_port(port: int, run_dir: Path, timeout: float = 30) -> None:
    """Kill what is left of a dead MAPDL so ``port`` can be reused.

    A crash, or a kill of only the tracked PIDs, can leave MAPDL children (MPI
    workers) that still listen on the gRPC port, and the launcher then refuses
    the port. Kills processes listening on ``port`` or running in ``run_dir``,
    never this Python process or its parents, then waits for the port.
    """
    me = psutil.Process()
    spared = {me.pid, *(parent.pid for parent in me.parents())}
    run_dir = Path(run_dir).resolve()

    deadline = time.time() + timeout
    while True:
        blockers = [p for p in _listeners_on(port) if p.pid not in spared]
        leftovers = blockers + [
            psutil.Process(pid) for pid in _processes_in(run_dir) if pid not in spared
        ]
        if not blockers and not leftovers:
            return
        if time.time() > deadline:
            if not blockers:
                return  # the port is free; stuck processes in run_dir don't matter
            details = "; ".join(
                f"{p.pid} {p.name()} {' '.join(p.cmdline())[:200]}" for p in blockers
            )
            raise RuntimeError(f"Port {port} is still used by PID {details}")
        for proc in leftovers:
            _kill_tree(proc)
        time.sleep(0.5)


def relaunch_dead_mapdl(mapdl: Mapdl, test_name: str = "") -> List[int]:
    """Start MAPDL again on the same port and directory, then reconnect ``mapdl``.

    Keeps the shared session object, so every test still holds a valid client.
    Returns the PIDs now tracked for the new MAPDL.
    """
    run_dir = Path(mapdl._path).resolve()
    mapdl._close_grpc_channel()
    free_mapdl_port(mapdl._port, run_dir)

    # The launcher treats any '.err' file as "MAPDL started": drop the old ones
    # ('handle_dead_mapdl' already copied them) so it waits for the new MAPDL.
    for old_err in run_dir.glob("*.err"):
        old_err.unlink()

    # Same launch arguments as the 'mapdl' session fixture. Additional switches
    # come from 'PYMAPDL_ADDITIONAL_SWITCHES' in both launchers.
    _, _, pid = launch_mapdl_process(
        port=mapdl._port,
        run_location=mapdl._path,
        override=True,
        license_server_check=False,
        timeout=50,
        # Nobody drains the PIPEs of this process: write to a file so a full
        # stderr PIPE cannot block MAPDL. A '.out' file in the run dir is also
        # saved by 'handle_dead_mapdl' on a second death.
        mapdl_output=str(run_dir / "relaunch.out"),
    )

    # The old Popen handle is dead: drop it so the connection monitor and
    # 'exit()' do not act on it.
    mapdl._mapdl_process = None
    mapdl._pids = [pid]
    mapdl.reconnect_to_mapdl()

    # Only now is the real MAPDL surely running: on Linux the launched PID is a
    # wrapper script whose child is the server, so track everything in the run dir.
    mapdl._pids = sorted({pid, *_processes_in(run_dir)})
    LOG.info(f"MAPDL died after {test_name}; relaunched as PIDs {mapdl._pids}.")
    return mapdl._pids


def mapdl_process_is_dead(mapdl) -> bool:
    """Tell whether every cached MAPDL process is gone.

    Uses the OS, not ``mapdl.exited`` or ``mapdl.is_alive``: tests mock those
    and call ``exit()``, which closes the client side but leaves MAPDL running.
    With no cached PID there is nothing to check, so MAPDL counts as alive.
    """
    pids = [pid for pid in (mapdl._pids or []) if pid]
    if not pids:
        return False
    for pid in pids:
        try:
            if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                return False
        except psutil.NoSuchProcess:
            continue
    return True


def handle_dead_mapdl(mapdl, previous_test, state, relaunch=relaunch_dead_mapdl):
    """Save crash files and relaunch a dead MAPDL at most once per session.

    Returns the setup-failure message, or ``None`` when MAPDL is alive.
    ``state`` is a dict owned by the caller that lives for the whole session.
    """
    if not mapdl_process_is_dead(mapdl):
        return None

    state["deaths"] = state.get("deaths", 0) + 1
    # Cached path: 'mapdl.directory' would query the dead server.
    run_dir = Path(mapdl._path)
    crash_dir = run_dir / f"crash-{state['deaths']}"
    crash_dir.mkdir(exist_ok=True)
    for pattern in ("*.err", "*.out"):
        for file in run_dir.glob(pattern):
            shutil.copy2(file, crash_dir)

    if state.get("relaunched"):
        return (
            f"MAPDL died again after {previous_test}; not relaunching "
            f"(PIDs {mapdl._pids} are gone)"
        )

    # Set first: a relaunch that raises still uses the one try.
    state["relaunched"] = True
    relaunch(mapdl, previous_test)
    return f"MAPDL died after {previous_test}; relaunched (1/1 this session)"


def make_sure_not_instances_are_left_open(valid_ports: List) -> None:
    """Make sure we leave no MAPDL running behind"""

    if is_on_local():
        for proc in psutil.process_iter():
            try:
                if (
                    psutil.pid_exists(proc.pid)
                    and proc.status() in PROCESS_OK_STATUS
                    and is_ansys_process(proc)
                ):
                    cmdline = proc.cmdline()
                    port = int(cmdline[cmdline.index("-port") + 1])

                    if port not in valid_ports:
                        subprocess.run(["pymapdl", "stop", "--port", f"{port}"])
                        time.sleep(1)
            except psutil.NoSuchProcess:
                continue
