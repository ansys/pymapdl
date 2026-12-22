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

"""Process management for MAPDL launcher.

Functions for launching MAPDL processes, monitoring their status,
and managing their lifecycle.
"""

from collections import deque
import os
from queue import Empty, Queue
import shlex
import subprocess  # nosec B404
import threading
import time
from typing import IO, Callable, Dict, List, Optional, Tuple, Union
import warnings

from ansys.mapdl.core import LOG
from ansys.mapdl.core.errors import (
    IncorrectMPIConfigurationError,
    LockFileException,
    MapdlDidNotStart,
    NotAvailableLicenses,
)
from ansys.mapdl.core.licensing import ALLOWABLE_LICENSES

from .environment import is_wsl
from .models import LaunchConfig, LaunchMode, ProcessInfo


def check_process_is_alive(
    process: subprocess.Popen[bytes], run_location: str = ""
) -> None:
    """Check that a subprocess is still running, raising if it has exited.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        The subprocess handle to check.
    run_location : str, optional
        Working directory for the process (used in error context only).

    Returns
    -------
    None

    Raises
    ------
    MapdlDidNotStart
        If ``process.poll()`` returns a non-``None`` value, indicating the
        process has already terminated.

    Examples
    --------
    Verify a running process is still alive:

    >>> from ansys.mapdl.core.launcher.process import check_process_is_alive
    >>> check_process_is_alive(my_process)  # raises MapdlDidNotStart if dead
    """
    if process.poll() is not None:
        message = "MAPDL process died."
        if run_location:
            message += f" Run location: {run_location}"
        raise MapdlDidNotStart(message)


def launch_mapdl_process(config: LaunchConfig, env_vars: Dict[str, str]) -> ProcessInfo:
    """Launch MAPDL process locally and wait for it to be ready.

    Creates the subprocess with proper I/O handling, sets up monitoring,
    and waits for the process to reach a ready state (indicated by creation
    of error file and/or gRPC server ready message).

    Parameters
    ----------
    config : LaunchConfig
        Complete launch configuration with executable path, working directory,
        resource settings, etc.
    env_vars : Dict[str, str]
        Environment variables to pass to the MAPDL process

    Returns
    -------
    ProcessInfo
        Process information containing process handle, PID, connection port and IP

    Raises
    ------
    MapdlDidNotStart
        If process fails to start, exits unexpectedly, or doesn't reach
        ready state within timeout

    Examples
    --------
    Launch MAPDL locally:

    >>> from ansys.mapdl.core.launcher.models import LaunchConfig
    >>> from ansys.mapdl.core.launcher.process import launch_mapdl_process
    >>> from ansys.mapdl.core.launcher.environment import prepare_environment
    >>> config = LaunchConfig(...)
    >>> env_config = prepare_environment(config)
    >>> process_info = launch_mapdl_process(config, env_config.variables)
    >>> print(f"MAPDL running with PID: {process_info.pid}")

    Notes
    -----
    - Creates temporary input file on Windows (.__tmp__.inp, .__tmp__.out)
    - Monitors stdout on Linux (posix) systems for gRPC server ready message
    - Waits for error file (.err) creation to confirm startup
    - Uses background thread to monitor stdout without blocking
    - On Windows, MAPDL runs in batch mode with temporary input/output files
    """
    # Handle stale lock file before launching
    _handle_lock_file(config)

    # Generate command
    cmd = _generate_launch_command(config)

    # Create temp input file (Windows only)
    if os.name == "nt" and not config.launch_on_hpc:
        _create_temp_input_file(config.run_location)

    # Launch process
    process = _start_subprocess(
        cmd=cmd,
        cwd=config.run_location,
        env=env_vars,
        output_file=config.mapdl_output,
    )

    # Wait for ready
    wait_for_process_ready(
        process=process,
        run_location=config.run_location,
        timeout=config.timeout,
        cmd=cmd,
        output_file=config.mapdl_output,
    )

    return ProcessInfo(
        process=process,
        port=config.port,
        ip=config.ip,
        pid=process.pid if process else None,
    )


def _handle_lock_file(config: LaunchConfig) -> None:
    """Check for and handle a stale MAPDL lock file before launch.

    MAPDL creates a ``<jobname>.lock`` file in the run directory while it is
    running.  If MAPDL exits abnormally the file is left on disk and blocks a
    subsequent launch on the same ``run_location`` / ``jobname`` combination.

    When ``config.override`` is :class:`True` the lock file is removed so the
    new launch can proceed.  When ``config.override`` is :class:`False` a
    :class:`~ansys.mapdl.core.errors.LockFileException` is raised.

    Parameters
    ----------
    config : LaunchConfig
        Launch configuration providing ``run_location``, ``jobname``, and
        ``override``.

    Returns
    -------
    None

    Raises
    ------
    LockFileException
        If the lock file exists and ``override=False``, or if ``override=True``
        but the file cannot be removed (e.g. due to a permission error).

    Examples
    --------
    >>> config = LaunchConfig(run_location="/tmp/ansys", jobname="file",
    ...                       override=True, ...)
    >>> _handle_lock_file(config)   # removes /tmp/ansys/file.lock if present

    Notes
    -----
    - No-op when ``run_location`` is not set
    - No-op when the lock file does not exist
    """
    if not config.run_location:
        return

    lockfile = os.path.join(config.run_location, config.jobname + ".lock")
    if not os.path.isfile(lockfile):
        return

    if config.override:
        try:
            os.remove(lockfile)
            LOG.debug(f"Removed lock file '{lockfile}'.")
        except PermissionError as exc:
            raise LockFileException(
                f"Unable to remove lock file '{lockfile}'. "
                f"Another MAPDL instance may still be running at '{config.run_location}'."
            ) from exc
        except FileNotFoundError:
            # The file disappear between the isfile check and the remove call, which means
            # another process may have just started and removed it.
            # In this case, we can ignore the error.
            LOG.debug(f"Lock file '{lockfile}' disappeared before it could be removed.")
    else:
        raise LockFileException(
            f'\nLock file exists for jobname "{config.jobname}" '
            f'at\n"{lockfile}"\n\n'
            f"Set override=True to remove it automatically, or delete it manually."
        )


def wait_for_process_ready(
    process: subprocess.Popen[bytes],
    run_location: str,
    timeout: int,
    cmd: List[str],
    output_file: Optional[str] = None,
) -> None:
    """Wait for MAPDL process to reach ready state.

    Monitors multiple indicators to ensure MAPDL is fully initialized:
    1. Verifies process is still alive
    2. Waits for run_location directory to be ready (network drive support)
    3. Checks for error file creation in run_location
    4. (Linux only) Validates gRPC server listening message in stdout

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Running subprocess handle
    run_location : str
        MAPDL working directory path
    timeout : int
        Maximum wait time in seconds
    cmd : List[str]
        Command used to launch process (for error messages)
    output_file : str, optional
        File that receives the MAPDL stdout and stderr, if any. It is named
        in the error message instead of the captured output.

    Returns
    -------
    None

    Raises
    ------
    MapdlDidNotStart
        If process dies, timeout is exceeded, or error file not created

    Examples
    --------
    Wait for process ready (typically called by launch_mapdl_process):

    >>> from ansys.mapdl.core.launcher.process import wait_for_process_ready
    >>> import subprocess
    >>> process = subprocess.Popen(...)
    >>> wait_for_process_ready(process, "/tmp/mapdl", timeout=60, cmd=cmd)

    Notes
    -----
    - Called automatically by launch_mapdl_process()
    - Checks directory ready to handle network drive delays
    - On Linux non-WSL: monitors stdout for gRPC server message
    - Raises immediately if process exits unexpectedly
    """
    LOG.debug("Checking MAPDL process startup")

    # Set up stdout monitoring
    stdout_queue, stdout_monitor_thread = _monitor_stdout(process.stdout)
    process._startup_stdout_thread = stdout_monitor_thread  # type: ignore[attr-defined]

    def check_alive(stdout_read: str = "") -> None:
        exit_code = process.poll()
        if exit_code is not None:
            raise _startup_failure(
                process,
                exit_code,
                cmd,
                run_location,
                output_file,
                stdout_read + _read_exited_std(stdout_queue, stdout_monitor_thread),
            )

    check_alive()

    # Wait for the directory to be ready (handles potential delays in file system availability)
    _wait_directory_ready(run_location, timeout, check_alive)

    # Check error file created
    _wait_for_error_file(run_location, timeout, check_alive)

    # Linux: Check gRPC server message
    if os.name == "posix" and not is_wsl() and stdout_queue is not None:
        _check_grpc_server_ready(stdout_queue, timeout, check_alive)

    LOG.info("MAPDL successfully started")


def _read_exited_std(queue: Optional[Queue], thread: Optional[threading.Thread]) -> str:
    """Return what an exited process wrote to a std queue, waiting at most 1 s."""
    if queue is None or thread is None:
        return ""
    thread.join(timeout=1)
    lines = []
    while not queue.empty():
        line = queue.get_nowait()
        lines.append(line.decode(errors="replace") if isinstance(line, bytes) else line)
    return "".join(lines)


def _startup_failure(
    process: subprocess.Popen[bytes],
    exit_code: int,
    cmd: List[str],
    run_location: str,
    output_file: Optional[str],
    stdout: str,
) -> MapdlDidNotStart:
    """Build the error for a MAPDL process that exited during startup."""
    msg = (
        f"MAPDL process died during startup with exit code {exit_code}."
        f"\nRun location: {run_location}"
        f"\nCommand line used: {' '.join(cmd)}"
    )
    if output_file:
        msg += f"\nMAPDL output was written to: {output_file}"
    stderr = _read_exited_std(*_create_queue_for_std(process.stderr))
    error = _classify_failure(msg, stdout + stderr)
    error.stdout = "\n".join(stdout.splitlines()[-50:])
    error.stderr = "\n".join(stderr.splitlines()[-50:])
    return error


def _exited_process_failure(
    config: LaunchConfig, process_info: ProcessInfo
) -> Optional[MapdlDidNotStart]:
    """Return the classified error of a local gRPC MAPDL process that has exited, else ``None``."""
    process = process_info.process
    if process is None or config.launch_on_hpc or config.mode != LaunchMode.GRPC:
        return None
    exit_code = process.poll()
    if exit_code is None:
        return None
    msg = (
        f"MAPDL process died before the client connected, with exit code {exit_code}."
        f"\nRun location: {config.run_location}"
    )
    output = ""
    names = [".__tmp__.out", f"{config.jobname}0.err", f"{config.jobname}.err"]
    paths = [os.path.join(config.run_location, name) for name in names]
    for path in paths + [config.mapdl_output or ""]:
        if os.path.isfile(path) and os.path.getsize(path):
            tail: deque[str] = deque(maxlen=50)
            with open(path, errors="replace") as file:
                for line in file:
                    tail.append(line)
                    if any(hint[0] in line for hint in _STARTUP_FAILURE_HINTS):
                        output += line
            msg += f"\n\nLast lines of {path}:\n{''.join(tail)}"
    return _classify_failure(msg, output)


def _classify_failure(msg: str, output: str) -> MapdlDidNotStart:
    """Return the startup error matching a known failure in ``output``."""
    for marker, specific_class, hint in _STARTUP_FAILURE_HINTS:
        if marker in output:
            return specific_class(f"{msg}\n\n{hint}")
    return MapdlDidNotStart(msg)


_STARTUP_FAILURE_HINTS: List[Tuple[str, type[MapdlDidNotStart], str]] = [
    (
        "ANSYS license not available",
        NotAvailableLicenses,
        "The ANSYS license is not available. "
        "Please ensure that you have a valid license and that the license server is running.\n"
        "For more information visit: "
        "https://mapdl.docs.pyansys.com/version/stable/user_guide/troubleshoot.html#licensing-issues",
    ),
    (
        "mpirun: command not found",
        IncorrectMPIConfigurationError,
        "The 'mpirun' command was not found. "
        "Please ensure that MPI is installed and configured correctly.\n"
        "If you are using a cluster, ensure that the MPI environment is set up properly.\n"
        "If you are using a local machine, ensure that MPI is installed and the "
        "'mpirun' command is available in your PATH.\n"
        "Additionally, make sure that the selected MPI is compatible with your CPU architecture.\n"
        "For more information visit: "
        "https://mapdl.docs.pyansys.com/version/stable/user_guide/troubleshoot.html#launching-issues",
    ),
]


def _generate_launch_command(config: LaunchConfig) -> List[str]:
    """Generate MAPDL launch command from configuration.

    Constructs the complete command line for launching MAPDL including
    executable path, job name, processor count, port, RAM, switches, and
    platform-specific options.

    Parameters
    ----------
    config : LaunchConfig
        Launch configuration

    Returns
    -------
    List[str]
        Command components as list of strings (ready for subprocess)

    Raises
    ------
    None

    Examples
    --------
    Generate launch command:

    >>> from ansys.mapdl.core.launcher.models import LaunchConfig
    >>> from ansys.mapdl.core.launcher.process import _generate_launch_command
    >>> config = LaunchConfig(
    ...     exec_file="/usr/ansys/bin/mapdl",
    ...     jobname="job1",
    ...     nproc=4,
    ...     port=50052
    ... )
    >>> cmd = _generate_launch_command(config)
    >>> ' '.join(cmd)
    '/usr/ansys/bin/mapdl -j job1 -np 4 -port 50052 -grpc'

    Notes
    -----
    - Internal utility function
    - Always includes -grpc flag
    - Includes Windows-specific temp file arguments
    - Command is logged at DEBUG level
    """
    cmd = [config.exec_file]

    # Core arguments
    cmd.extend(["-j", config.jobname])
    cmd.extend(["-np", str(config.nproc)])
    cmd.extend(["-port", str(config.port)])
    cmd.append("-grpc")

    # Add transport mode flag when explicitly configured
    if config.transport_mode is not None:
        cmd.extend(["-transport", config.transport_mode.value])

    # Resource arguments
    if config.ram:
        cmd.extend(["-m", str(config.ram)])

    # License type
    if config.license_type:
        cmd.extend(["-p", _license_name(str(config.license_type))])

    # Additional switches
    if config.additional_switches:
        cmd.extend(shlex.split(config.additional_switches))

    # Windows-specific temp file arguments
    if os.name == "nt":
        cmd.extend(["-b", "-i", ".__tmp__.inp", "-o", ".__tmp__.out"])

    LOG.debug(f"Generated MAPDL command: {' '.join(cmd)}")
    return cmd


def _license_name(license_type: str) -> str:
    """Map a License Type description such as ``"enterprise solver"`` to its license name."""
    name = license_type.lower().strip()
    if "preppost" in name:
        return "preppost"
    if "enterprise" in name:
        return "meba" if "solver" in name else "ansys"
    if "premium" in name:
        return "mech_2"
    if "pro" in name:
        return "mech_1"
    if name not in ALLOWABLE_LICENSES:
        warnings.warn(
            f"The 'license_type' value ('{name}') is not a recognized license name "
            "or has been deprecated. PyMAPDL still sends it to MAPDL. "
            f"Recognized license names: {', '.join(ALLOWABLE_LICENSES)}",
            UserWarning,
            stacklevel=2,
        )
    return name


def _start_subprocess(
    cmd: List[str],
    cwd: str,
    env: Dict[str, str],
    output_file: Optional[str],
) -> subprocess.Popen[bytes]:
    """Start subprocess with proper I/O handling and environment.

    Creates subprocess with specified working directory, environment,
    and output redirection. Sets up stdin as DEVNULL and properly
    configures stdout/stderr handling.

    Parameters
    ----------
    cmd : List[str]
        Command to execute as list of strings
    cwd : str
        Working directory for subprocess
    env : Dict[str, str]
        Environment variables for subprocess
    output_file : Optional[str]
        Path to file for stdout/stderr redirection, or None for PIPE

    Returns
    -------
    subprocess.Popen[bytes]
        Running subprocess handle

    Raises
    ------
    FileNotFoundError
        If executable not found
    OSError
        If cannot start process (permission, etc.)

    Examples
    --------
    Start subprocess:

    >>> from ansys.mapdl.core.launcher.process import _start_subprocess
    >>> cmd = ["/usr/ansys/bin/mapdl", "-j", "job1", "-np", "4"]
    >>> process = _start_subprocess(
    ...     cmd=cmd,
    ...     cwd="/tmp/mapdl",
    ...     env={...},
    ...     output_file=None
    ... )

    Notes
    -----
    - Internal utility function
    - Disables shell for security (no shell injection possible)
    - STDIN is DEVNULL (subprocess cannot receive input)
    - Command is logged at INFO level
    - Process PID is logged at DEBUG level
    """
    # Set up output redirection
    stdout_arg: Union[int, IO[bytes]]
    stderr_arg: int

    stdout_file_handle: Optional[IO[bytes]] = None
    if output_file:
        stdout_file_handle = open(output_file, "wb", 0)
        stdout_arg = stdout_file_handle
        stderr_arg = subprocess.STDOUT
    else:
        stdout_arg = subprocess.PIPE
        stderr_arg = subprocess.PIPE

    LOG.info(
        "\n============\n"
        "Running MAPDL instance\n"
        f"Location: {cwd}\n"
        f"Command: {' '.join(cmd)}\n"
        "============"
    )

    # Launch process
    try:
        process = subprocess.Popen(
            cmd,
            shell=False,  # Security: avoid shell injection  # nosec B603
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=stdout_arg,
            stderr=stderr_arg,
            env=env,
        )
    except Exception:
        if stdout_file_handle is not None:
            try:
                stdout_file_handle.close()
            except OSError:
                # Preserve the original Popen failure even if closing the
                # handle itself raises (e.g. a flush/IO error).
                pass
        raise

    # Keep a reference to the output file so _kill_process can close it
    # explicitly.  When stdout=PIPE, process.stdout is the pipe; when
    # stdout is a file Popen does not expose it, so we store it here.
    process._stdout_file_handle = stdout_file_handle  # type: ignore[attr-defined]

    LOG.debug(f"MAPDL process started with PID: {process.pid}")
    return process


def _create_temp_input_file(run_location: str) -> None:
    """Create temporary input file for Windows MAPDL batch mode.

    Creates a minimal APDL input file (.__tmp__.inp) containing just
    FINISH command. This is required for Windows MAPDL batch execution.

    Parameters
    ----------
    run_location : str
        MAPDL working directory where temp file will be created

    Returns
    -------
    None

    Raises
    ------
    OSError
        If file cannot be created or written

    Examples
    --------
    Create temp input file:

    >>> from ansys.mapdl.core.launcher.process import _create_temp_input_file
    >>> _create_temp_input_file("/tmp/mapdl")

    Notes
    -----
    - Internal utility for Windows only
    - Creates .__tmp__.inp with FINISH\\r\\n
    - Called automatically by launch_mapdl_process on Windows
    - File is removed by MAPDL after processing
    """
    tmp_inp_path = os.path.join(run_location, ".__tmp__.inp")
    with open(tmp_inp_path, "w") as f:
        f.write("FINISH\r\n")
    LOG.debug(f"Created temporary input file: {tmp_inp_path}")


def _monitor_stdout(
    stdout: Optional[object],
) -> Tuple[Optional[Queue], Optional[threading.Thread]]:
    """Set up background thread to monitor subprocess stdout.

    Starts a daemon thread that reads lines from subprocess stdout and
    puts them into a thread-safe queue for asynchronous processing.
    Returns immediately without blocking.

    Parameters
    ----------
    stdout : Optional[object]
        Subprocess stdout stream from Popen

    Returns
    -------
    tuple[Optional[Queue], Optional[threading.Thread]]
        Queue for reading stdout lines and the daemon thread doing the
        reading, or ``(None, None)`` if stdout is not available.

    Raises
    ------
    None

    Examples
    --------
    Monitor subprocess stdout:

    >>> from ansys.mapdl.core.launcher.process import _monitor_stdout
    >>> import subprocess
    >>> process = subprocess.Popen(..., stdout=subprocess.PIPE)
    >>> stdout_queue, stdout_thread = _monitor_stdout(process.stdout)
    >>> if stdout_queue:
    ...     line = stdout_queue.get(timeout=1)

    Notes
    -----
    - Internal utility function
    - Runs in background daemon thread (won't block process exit)
    - Returns ``(None, None)`` if stdout cannot be monitored
    - Thread closes stdout when end-of-stream reached
    - Gracefully handles process termination
    """
    if not stdout:
        return None, None

    queue: Queue = Queue()

    def reader():
        """Background reader thread."""
        try:
            for line in iter(stdout.readline, b""):  # type: ignore
                queue.put(line)
            stdout.close()  # type: ignore
        except (ValueError, AttributeError):
            # Process terminated
            pass

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    return queue, thread


def _wait_directory_ready(
    run_location: str, timeout: int, check_alive: Callable[[], None] = lambda: None
) -> None:
    """Wait until ``run_location`` exists, failing early if the process exits."""
    sleep_time = 0.1
    iterations = int(timeout / sleep_time)

    for _ in range(iterations):
        if os.path.isdir(run_location):
            LOG.debug(f"Run location directory is ready: {run_location}")
            return
        check_alive()
        time.sleep(sleep_time)

    raise MapdlDidNotStart(
        f"MAPDL failed to start within {timeout} seconds. "
        f"Run location directory not ready: {run_location}"
    )


def _wait_for_error_file(
    run_location: str, timeout: int, check_alive: Callable[[], None] = lambda: None
) -> None:
    """Wait until MAPDL creates a ``.err`` file, failing early if the process exits."""
    sleep_time = 0.1
    iterations = int(timeout / sleep_time)

    for _ in range(iterations):
        try:
            files = os.listdir(run_location)
            has_err = any(".err" in filename for filename in files)
            if has_err:
                LOG.debug("MAPDL error file found - startup confirmed")
                return
        except OSError as e:
            LOG.debug(f"Error checking directory: {e}")

        check_alive()
        time.sleep(sleep_time)

    raise MapdlDidNotStart(
        f"MAPDL failed to start within {timeout} seconds. "
        f"No error file (.err) generated in working directory: {run_location}"
    )


def _check_grpc_server_ready(
    stdout_queue: Queue,
    timeout: int,
    check_alive: Callable[[str], None] = lambda output: None,
) -> None:
    """Wait for the gRPC server banner in stdout, failing early if the process exits."""
    start_time = time.time()
    output = ""

    LOG.debug("Checking for gRPC server ready message in stdout")

    while time.time() < (start_time + timeout):
        try:
            line = stdout_queue.get(timeout=0.1)
            if isinstance(line, bytes):
                output += line.decode("utf-8", errors="ignore")
            elif isinstance(line, str):
                output += line
        except Empty:
            # No new stdout available within the short timeout; this is expected during polling.
            pass

        # Check for server ready message
        if "GRPC SERVER" in output and "Server listening on" in output:
            LOG.debug("MAPDL gRPC server confirmed ready")
            return

        check_alive(output)

    raise MapdlDidNotStart(
        f"MAPDL gRPC server did not start within {timeout} seconds. "
        f"Server message not found in stdout."
    )


class QueueWithStorage(Queue):
    """A queue that stores all items permanently.

    This queue is used to read and retain MAPDL process stdout/stderr lines.
    """

    _storage: list = []

    def get(
        self: "QueueWithStorage", block: bool = True, timeout: Optional[float] = None
    ):
        """Get an item from the queue."""
        item = super().get(block=block, timeout=timeout)
        self._storage.append(item)
        return item

    @property
    def storage(self) -> list:
        """Get the storage of the queue."""
        return self._storage

    @property
    def storage_text(self) -> str:
        """Get the storage of the queue as a string."""
        return "".join(
            [
                (
                    item.decode(encoding="utf-8", errors="replace")
                    if isinstance(item, bytes)
                    else str(item)
                )
                for item in self.storage
            ]
        )


def _create_queue_for_std(
    std: Optional[IO[bytes]],
) -> Tuple[Optional[QueueWithStorage], Optional[threading.Thread]]:
    """Create a queue and thread to drain a process PIPE stream.

    Parameters
    ----------
    std : IO[bytes] or None
        A readable binary stream (e.g. ``process.stdout``). If ``None``,
        returns ``(None, None)``.

    Returns
    -------
    tuple[QueueWithStorage | None, threading.Thread | None]
        The queue holding each line read and the daemon thread doing the
        reading, or ``(None, None)`` when ``std`` is falsy.
    """
    if not std:
        LOG.debug("No STDOUT. Not checking MAPDL this way.")
        return None, None

    def enqueue_output(out: IO[bytes], queue: QueueWithStorage) -> None:
        try:
            for line in iter(out.readline, b""):
                queue.put(line)
            out.close()
        except ValueError:
            # When killing main process, a ValueError may be raised:
            # ValueError: PyMemoryView_FromBuffer(): info -> buf must not be NULL
            pass

    q: QueueWithStorage = QueueWithStorage()
    t: threading.Thread = threading.Thread(target=enqueue_output, args=(std, q))
    t.daemon = True
    t.start()
    return q, t
