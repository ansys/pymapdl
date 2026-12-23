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

"""``pymapdl doctor`` sub-command implementation."""

import contextlib
import glob
import io
import os
import socket
import sys
import tempfile
from typing import List, NamedTuple, Optional

import click

from ansys.mapdl.core.launcher.config import (
    resolve_exec_file,
    resolve_port,
    resolve_version,
)
from ansys.mapdl.core.launcher.errors import ConfigurationError
from ansys.mapdl.core.launcher.network import check_port_status
from ansys.mapdl.core.licensing import LIC_FILE_ENVAR

# FlexNet port used when a license entry gives only ``@host``.
_DEFAULT_LICENSE_PORT = 1055
_LICENSE_TIMEOUT = 3


class DoctorCheck(NamedTuple):
    """Result of one ``pymapdl doctor`` check.

    Parameters
    ----------
    name : str
        Short name of the check.
    ok : bool
        Whether the check passed.
    detail : str
        What was found.
    hint : str, default: ""
        How to fix a failed check.
    warning : bool, default: False
        Whether a passed check still needs attention. Warnings do not change
        the exit code.
    """

    name: str
    ok: bool
    detail: str
    hint: str = ""
    warning: bool = False


def doctor(
    exec_file: Optional[str] = None,
    port: Optional[int] = None,
    run_location: Optional[str] = None,
) -> List[DoctorCheck]:
    """Check why MAPDL might fail to launch, without launching it.

    The executable, its version and the port are resolved by the same
    functions that :func:`launch_mapdl() <ansys.mapdl.core.launcher.launch_mapdl>`
    uses.

    Parameters
    ----------
    exec_file : str, optional
        Path to the MAPDL executable. When ``None``, the launcher rules apply:
        the ``PYMAPDL_MAPDL_EXEC`` environment variable, then the latest
        installed version.
    port : int, optional
        Port to check. When ``None``, the ``PYMAPDL_PORT`` environment variable
        or ``50052``.
    run_location : str, optional
        MAPDL working directory. When ``None``, the system temporary directory
        is checked.

    Returns
    -------
    list of DoctorCheck
        One result per check: executable, port, run folder, lock files and
        license server.

    Examples
    --------
    >>> from ansys.mapdl.core.cli.doctor import doctor
    >>> [check.name for check in doctor() if not check.ok]
    []

    """
    return [
        _check_exec_file(exec_file),
        _check_port(port),
        _check_run_location(run_location),
        _check_lock_files(run_location),
        _check_license_server(),
    ]


def _check_exec_file(exec_file: Optional[str]) -> DoctorCheck:
    """Check that the MAPDL executable is found and read its version."""
    # Auto-detection may prompt for a path; doctor must not wait for input.
    stdin, sys.stdin = sys.stdin, io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            path = resolve_exec_file(exec_file, None, start_instance=True)
    except ConfigurationError as err:
        return DoctorCheck(
            "Executable",
            False,
            str(err),
            "Pass --exec-file or set the PYMAPDL_MAPDL_EXEC environment variable.",
        )
    finally:
        sys.stdin = stdin
    version = resolve_version(None, path)
    return DoctorCheck("Executable", True, f"{path} (version {version or 'unknown'})")


def _check_port(port: Optional[int]) -> DoctorCheck:
    """Check that the port is free and report the process using it otherwise."""
    try:
        port = resolve_port(port)
    except ConfigurationError as err:
        return DoctorCheck("Port", False, str(err), "Pass a port between 1 and 65535.")

    status = check_port_status(port)
    if status.available:
        return DoctorCheck("Port", True, f"{port} is free")

    if status.process is None:
        owner = "an unknown process"
    else:
        owner = f"process {status.process.name()} (PID {status.process.pid})"
    return DoctorCheck(
        "Port",
        False,
        f"{port} is used by {owner}",
        f"Stop it with 'pymapdl stop --port {port}' or pass another --port.",
    )


def _check_run_location(run_location: Optional[str]) -> DoctorCheck:
    """Check that a file can be created in the run folder."""
    folder = run_location or tempfile.gettempdir()
    target = folder
    # The launcher creates a missing folder, so check its first existing parent.
    while target and not os.path.isdir(target):
        parent = os.path.dirname(target)
        if parent == target:
            break
        target = parent

    try:
        with tempfile.TemporaryFile(dir=target):
            pass
    except OSError as err:
        return DoctorCheck(
            "Run folder",
            False,
            f"{folder} is not writable: {err}",
            "Pass a writable --run-location.",
        )
    return DoctorCheck("Run folder", True, f"{folder} is writable")


def _check_lock_files(run_location: Optional[str]) -> DoctorCheck:
    """Look for lock files left by a crashed MAPDL in the run folder."""
    if not run_location:
        return DoctorCheck(
            "Lock files", True, "none (the launcher uses a new temporary folder)"
        )

    locks = sorted(glob.glob(os.path.join(run_location, "*.lock")))
    if not locks:
        return DoctorCheck("Lock files", True, "none")
    return DoctorCheck(
        "Lock files",
        False,
        "found " + ", ".join(locks),
        "Stop the MAPDL using this folder, or delete the files if it crashed.",
    )


def _check_license_server() -> DoctorCheck:
    """Check that the license servers in the license variable answer."""
    value = os.environ.get(LIC_FILE_ENVAR, "").strip()
    if not value:
        # MAPDL also reads ansyslmd.ini, which PyMAPDL does not parse.
        return DoctorCheck(
            "License server",
            True,
            f"{LIC_FILE_ENVAR} is not set, so no server is checked",
            "MAPDL may still find a server in ansyslmd.ini. If it does not, "
            f"set {LIC_FILE_ENVAR} to <port>@<host>, for example 1055@licserver.",
            warning=True,
        )

    tried = []
    for entry in filter(None, value.split(os.pathsep)):
        if "@" not in entry:
            if os.path.isfile(entry):
                return DoctorCheck("License server", True, f"license file {entry}")
            tried.append(f"{entry} (no such file)")
            continue

        port_text, host = entry.split("@", 1)
        try:
            lic_port = int(port_text) if port_text else _DEFAULT_LICENSE_PORT
            with socket.create_connection((host, lic_port), _LICENSE_TIMEOUT):
                return DoctorCheck("License server", True, f"{entry} answers")
        except (OSError, ValueError) as err:
            tried.append(f"{entry} ({err})")

    return DoctorCheck(
        "License server",
        False,
        "no server answers: " + "; ".join(tried),
        "Check the host and port, your network or VPN, and that the server runs.",
    )


def _marks(encoding: Optional[str]) -> tuple[str, str, str]:
    """Return the pass, fail and warning marks the output stream can encode."""
    try:
        "✓✗".encode(encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return "OK", "FAIL", "WARN"
    return "✓", "✗", "!"


@click.command(
    short_help="Check why MAPDL might fail to launch, without launching it.",
    help="""Check the MAPDL executable, the port, the run folder, lock files and the license server.

Exits with 1 when any check fails. Warnings do not change the exit code.

\b
Examples:
  pymapdl doctor
  pymapdl doctor --exec-file /ansys_inc/v261/ansys/bin/ansys261 --port 50053
""",
)
@click.option(
    "--exec-file",
    "--exec_file",
    "exec_file",
    default=None,
    type=str,
    help="Path to the MAPDL executable. Defaults to the one the launcher finds.",
)
@click.option(
    "--port",
    default=None,
    type=int,
    help="Port to check. Defaults to PYMAPDL_PORT or 50052.",
)
@click.option(
    "--run-location",
    "--run_location",
    "run_location",
    default=None,
    type=str,
    help="MAPDL working directory. Defaults to the temporary directory.",
)
def doctor_cli(
    exec_file: Optional[str], port: Optional[int], run_location: Optional[str]
) -> None:
    """Print one line per check and exit with 1 when any check fails.

    Parameters
    ----------
    exec_file : str, optional
        Path to the MAPDL executable.
    port : int, optional
        Port to check.
    run_location : str, optional
        MAPDL working directory.
    """
    from ansys.mapdl.core.cli.helpers import silence_logging

    silence_logging()

    ok_mark, fail_mark, warn_mark = _marks(sys.stdout.encoding)
    checks = doctor(exec_file=exec_file, port=port, run_location=run_location)
    for check in checks:
        if not check.ok:
            mark, color = fail_mark, "red"
        elif check.warning:
            mark, color = warn_mark, "yellow"
        else:
            mark, color = ok_mark, "green"
        click.echo(f"{click.style(mark, fg=color)} {check.name}: {check.detail}")
        if not check.ok or check.warning:
            click.echo(f"    Hint: {check.hint}")

    if not all(check.ok for check in checks):
        sys.exit(1)
