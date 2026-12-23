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

"""Tests for ``pymapdl doctor``. No MAPDL is needed."""

import os
from unittest.mock import MagicMock, patch

import pytest

from ansys.mapdl.core.launcher.models import PortStatus
from conftest import requires

pytestmark = requires("click")

DOCTOR = "ansys.mapdl.core.cli.doctor"


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Make every check pass; a test then breaks one piece."""
    exec_file = tmp_path / "ansys261.exe"
    exec_file.write_text("")
    for var in ("PYMAPDL_PORT", "PYMAPDL_MAPDL_EXEC", "PYMAPDL_MAPDL_VERSION"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANSYSLMD_LICENSE_FILE", "1055@licserver")
    with (
        patch(f"{DOCTOR}.resolve_version", return_value=261),
        patch(
            f"{DOCTOR}.check_port_status",
            side_effect=lambda port: PortStatus(port, True, False, None),
        ) as port_status,
        patch(f"{DOCTOR}.socket.create_connection") as connect,
    ):
        yield MagicMock(
            exec_file=str(exec_file),
            folder=tmp_path,
            port_status=port_status,
            connect=connect,
            monkeypatch=monkeypatch,
        )


def run(*args):
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    return CliRunner().invoke(main, ["doctor", *args])


def test_all_checks_pass(env):
    env.monkeypatch.setenv("PYMAPDL_PORT", "50300")
    result = run("--exec-file", env.exec_file, "--run-location", str(env.folder))

    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        f"✓ Executable: {env.exec_file} (version 261)",
        "✓ Port: 50300 is free",
        f"✓ Run folder: {env.folder} is writable",
        "✓ Lock files: none",
        "✓ License server: 1055@licserver answers",
    ]
    env.port_status.assert_called_once_with(50300)
    env.connect.assert_called_once_with(("licserver", 1055), 3)


def test_auto_detection_never_prompts(env):
    def prompt(version=None):
        return input("Enter the location of Ansys MAPDL: ")

    with patch("ansys.tools.common.path.get_mapdl_path", side_effect=prompt):
        result = run()

    assert result.exit_code == 1
    assert "Enter the location" not in result.output
    assert "✗ Executable: Failed to auto-detect MAPDL executable" in result.output


def test_port_used_by_process(env):
    proc = MagicMock(pid=1234)
    proc.name.return_value = "ANSYS261.exe"
    env.port_status.side_effect = lambda port: PortStatus(port, False, True, proc)

    result = run("--exec-file", env.exec_file, "--port", "50300")

    assert result.exit_code == 1
    assert "✗ Port: 50300 is used by process ANSYS261.exe (PID 1234)" in result.output
    assert "Hint: Stop it with 'pymapdl stop --port 50300'" in result.output


def test_run_folder_not_writable(env):
    with patch(f"{DOCTOR}.tempfile.TemporaryFile", side_effect=PermissionError("no")):
        result = run("--exec-file", env.exec_file, "--run-location", str(env.folder))

    assert result.exit_code == 1
    assert f"✗ Run folder: {env.folder} is not writable: no" in result.output
    assert "Hint: Pass a writable --run-location." in result.output


def test_missing_run_folder_checks_parent(env):
    missing = env.folder / "a" / "b"
    result = run("--exec-file", env.exec_file, "--run-location", str(missing))

    assert result.exit_code == 0, result.output
    assert f"✓ Run folder: {missing} is writable" in result.output
    assert not missing.exists()


def test_leftover_lock_files(env):
    (env.folder / "file.lock").write_text("")
    (env.folder / "other.lock").write_text("")
    result = run("--exec-file", env.exec_file, "--run-location", str(env.folder))

    assert result.exit_code == 1
    locks = [str(env.folder / "file.lock"), str(env.folder / "other.lock")]
    assert f"✗ Lock files: found {', '.join(locks)}" in result.output
    assert "Hint: Stop the MAPDL using this folder" in result.output


@pytest.mark.parametrize(
    "value, expected, exit_code",
    [
        (
            "1055@licserver",
            "✗ License server: no server answers: 1055@licserver (no)",
            1,
        ),
        ("1055@down" + os.pathsep + "@up", "✓ License server: @up answers", 0),
        ("nofile" + os.pathsep + "x@down", "nofile (no such file); x@down (invalid", 1),
    ],
)
def test_license_server(env, value, expected, exit_code):
    env.monkeypatch.setenv("ANSYSLMD_LICENSE_FILE", value)
    env.connect.side_effect = [OSError("no"), MagicMock()]

    result = run("--exec-file", env.exec_file)

    assert expected in result.output
    assert result.exit_code == exit_code


def test_license_file_entry(env):
    lic = env.folder / "license.lic"
    lic.write_text("")
    env.monkeypatch.setenv("ANSYSLMD_LICENSE_FILE", str(lic))
    result = run("--exec-file", env.exec_file)

    assert result.exit_code == 0, result.output
    assert f"✓ License server: license file {lic}" in result.output


def test_license_variable_unset_is_a_warning(env):
    env.monkeypatch.delenv("ANSYSLMD_LICENSE_FILE")
    result = run("--exec-file", env.exec_file)

    assert result.exit_code == 0, result.output
    assert "! License server: ANSYSLMD_LICENSE_FILE is not set" in result.output
    assert "Hint: MAPDL may still find a server in ansyslmd.ini" in result.output
    env.connect.assert_not_called()


def test_all_failures_listed(env):
    env.monkeypatch.delenv("ANSYSLMD_LICENSE_FILE")
    env.port_status.side_effect = lambda port: PortStatus(port, False, False, None)
    (env.folder / "file.lock").write_text("")

    bogus = str(env.folder / "nope.exe")
    result = run("--exec-file", bogus, "--run-location", str(env.folder))

    assert result.exit_code == 1
    assert f'✗ Executable: Invalid MAPDL executable at "{bogus}"' in result.output
    assert "Hint: Pass --exec-file or set the PYMAPDL_MAPDL_EXEC" in result.output
    assert result.output.count("✗") == 3
    assert result.output.count("Hint:") == 4
    assert "! License server" in result.output
    assert "✓ Run folder" in result.output
    assert "used by an unknown process" in result.output


@pytest.mark.parametrize(
    "encoding, expected",
    [
        ("utf-8", ("✓", "✗", "!")),
        ("cp1252", ("OK", "FAIL", "WARN")),
        (None, ("OK", "FAIL", "WARN")),
    ],
)
def test_marks_fall_back_to_ascii(encoding, expected):
    from ansys.mapdl.core.cli.doctor import _marks

    assert _marks(encoding) == expected
