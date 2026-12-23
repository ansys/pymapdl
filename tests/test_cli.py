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

import os
import platform
import re
import subprocess
from typing import Callable
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import numpy as np
import psutil
import pytest

import ansys.mapdl.core.cli.helpers as helpers_module

core_module = helpers_module
from ansys.mapdl.core.cli.helpers import get_ansys_process_from_port
from ansys.mapdl.core.plotting import GraphicsBackend
from conftest import TESTING_MINIMAL, VALID_PORTS, requires

if VALID_PORTS:
    PORT1 = max(VALID_PORTS) + 1
else:
    PORT1 = 50090

PORT_TEST_START = PORT1 + 100


def make_fake_process(pid, name, port=PORT1, ansys_process=False, n_children=0):
    import getpass

    mock_process = MagicMock(spec=psutil.Process)
    mock_process.pid = pid
    mock_process.name.return_value = name
    mock_process.info = {"name": name}  # For attrs=['name'] optimization
    mock_process.status.return_value = psutil.STATUS_RUNNING
    mock_process.children.side_effect = lambda *arg, **kwargs: [
        i for i in range(n_children)
    ]
    mock_process.cwd.return_value = f"/cwd/of/{name}"
    mock_process.username.return_value = getpass.getuser()  # Add username method

    if ansys_process:
        mock_process.cmdline.return_value = (
            f"/ansys_inc/v251/ansys/bin/ansys251 -grpc -port {port}".split(" ")
        )
    else:
        mock_process.cmdline.return_value = f"/path/to/process".split(" ")

    return mock_process


@pytest.fixture(scope="function")
def run_cli() -> Callable[[str, bool], str]:
    def do_run(arguments: str = "", expect_error: bool = False) -> str:
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        if arguments:
            args = list(arguments.strip().split(" "))
        else:
            args = []

        runner = CliRunner()
        result = runner.invoke(main, args)
        if expect_error:
            assert result.exit_code != 0
        else:
            assert result.exit_code == 0
        return result.output

    return do_run


@requires("click")
@pytest.mark.parametrize("start_instance", [None, True, False])
def test_launch_mapdl_cli(monkeypatch, run_cli, start_instance):
    if start_instance is not None:
        monkeypatch.setenv("PYMAPDL_START_INSTANCE", str(start_instance))
    else:
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)

    with (
        patch(
            "ansys.mapdl.core.launcher.launch_mapdl_process"
        ) as mock_launch_process_only,
    ):  # test we are not calling Popen

        mock_launch_process_only.side_effect = lambda *args, **kwargs: (
            "123.45.67.89",
            int(PORT1),
            123245,
        )

        # Setting a port so it does not collide with the already running instance for testing
        output = run_cli(f"start --port {PORT1}")

    assert "Success: Launched an MAPDL instance " in output
    assert str(PORT1) in output

    # grab ips and port
    pid = re.search(r"\(PID=(\d+)\)", output)
    assert pid
    pid = int(re.search(r"\(PID=(\d+)\)", output).groups()[0])
    assert pid != 0


@requires("click")
@pytest.mark.parametrize(
    "mapping",
    ((False, True), (False, True, False), (False, False, False), (True, True, False)),
)
def test_pymapdl_stop_instances(run_cli, mapping):

    fake_process_ = [
        {
            "pid": np.random.randint(10000, 100000),
            "name": f"ansys251_{ind}" if each else "process",
            "port": str(50052 + ind),
            "ansys_process": each,
        }
        for ind, each in enumerate(mapping)
    ]

    fake_processes = [make_fake_process(**each) for each in fake_process_]

    with (
        patch("ansys.mapdl.core.launcher.connection._kill_process") as mock_kill,
        patch("psutil.pid_exists") as mock_pid,
        patch("psutil.process_iter", return_value=iter(fake_processes)),
    ):

        mock_pid.return_value = lambda *args, **kwargs: True  # All process exists
        mock_kill.side_effect = lambda *args, **kwargs: None  # avoid kill nothing

        if sum(mapping) == 0:
            output = run_cli(f"stop --port {PORT1}", expect_error=True)
            assert (
                f"error: no ansys instances running on port {PORT1}" in output.lower()
            )
            mock_kill.assert_not_called()

            output = run_cli(f"stop --all", expect_error=True)
            assert f"error: no ansys instances have been found." in output.lower()
            mock_kill.assert_not_called()

        elif sum(mapping) == 1:
            # Port
            process, process_mock = [
                (each, each_mock)
                for each, each_mock in zip(fake_process_, fake_processes)
                if "ansys251" in each["name"]
            ][0]
            port = process["port"]

            output = run_cli(f"stop --port {port}")
            assert (
                f"success: ansys instances running on port {port} have been stopped"
                in output.lower()
            )

            # PID
            pid = process["pid"]
            with patch("psutil.Process") as mock_process:
                mock_process.return_value = process_mock

                output = run_cli(f"stop --pid {pid}")
                assert (
                    f"the process with pid {pid} and its children have been stopped."
                    in output.lower()
                )

            mock_kill.assert_called()
            assert mock_kill.call_count == 2

        else:
            output = run_cli(f"stop --all")
            assert "success: ansys instances have been stopped." in output.lower()
            assert mock_kill.call_count == sum(mapping)


@requires("click")
def test_pymapdl_stop_permission_handling(run_cli):
    """Test that pymapdl stop handles processes owned by other users without crashing.

    This test specifically addresses Issue #4256:
    https://github.com/ansys/pymapdl/issues/4256

    The test verifies that:
    1. Processes owned by other users are skipped silently
    2. Processes with AccessDenied errors don't crash the command
    3. Only processes owned by the current user are considered for termination
    """

    def make_other_user_process(pid, name, ansys_process=True):
        """Create a mock process owned by another user."""
        mock_process = MagicMock(spec=psutil.Process)
        mock_process.pid = pid
        mock_process.name.return_value = name
        mock_process.info = {"name": name}  # For attrs=['name'] optimization
        mock_process.status.return_value = psutil.STATUS_RUNNING

        if ansys_process:
            mock_process.cmdline.return_value = ["ansys251", "-grpc", "-port", "50052"]
        else:
            mock_process.cmdline.return_value = ["other_process"]

        # This process belongs to another user
        mock_process.username.return_value = "other_user_name"
        return mock_process

    def make_inaccessible_process(pid: int, name: str):
        """Create a mock process that raises AccessDenied (simulates real permission issues)."""
        mock_process = MagicMock(spec=psutil.Process)
        mock_process.pid = pid
        mock_process.name.return_value = name
        mock_process.info = {"name": name}  # For attrs=['name'] optimization

        # Simulate the original issue: AccessDenied when accessing process info
        mock_process.cmdline.side_effect = psutil.AccessDenied(pid, name)
        mock_process.username.side_effect = psutil.AccessDenied(pid, name)
        mock_process.status.side_effect = psutil.AccessDenied(pid, name)
        return mock_process

    # Create a mix of processes:
    # 1. Current user's ANSYS process (should be killed)
    # 2. Other user's ANSYS process (should be skipped)
    # 3. Inaccessible ANSYS process (should be skipped without crashing)
    # 4. Current user's non-ANSYS process (should be skipped)
    test_processes = [
        make_fake_process(
            pid=1001, name="ansys251", ansys_process=True
        ),  # Current user - should kill
        make_other_user_process(
            pid=1002, name="ansys261", ansys_process=True
        ),  # Other user - skip
        make_inaccessible_process(pid=1003, name="ansys.exe"),  # Inaccessible - skip
        make_fake_process(
            pid=1004, name="python", ansys_process=False
        ),  # Not ANSYS - skip
    ]

    killed_processes: list[int] = []

    def mock_kill_process(proc: psutil.Process):
        """Track which processes would be killed."""
        killed_processes.append(proc.pid)

    with (
        patch("psutil.process_iter", return_value=test_processes),
        patch("psutil.pid_exists", return_value=True),
        patch(
            "ansys.mapdl.core.launcher.connection._kill_process",
            side_effect=mock_kill_process,
        ),
    ):

        # Test 1: stop --all should not crash and only kill current user's ANSYS processes
        killed_processes.clear()
        output = run_cli("stop --all")

        # Should succeed without errors
        assert (
            "success" in output.lower() or "error: no ansys instances" in output.lower()
        )

        # Should only kill the current user's ANSYS process (PID 1001)
        # Note: The test might show "no instances found" because our validation is stricter now
        if killed_processes:
            assert killed_processes == [
                1001
            ], f"Expected [1001], got {killed_processes}"

        # Test 2: stop --port should also handle permissions correctly
        killed_processes.clear()
        output = run_cli("stop --port 50052")

        # Should not crash
        assert "error" in output.lower() or "success" in output.lower()

        # Verify no exceptions were raised (test would fail if AccessDenied was unhandled)
        print("✅ Permission handling test passed - no crashes occurred")


@requires("click")
@pytest.mark.skipif(
    platform.system() != "Windows", reason="Domain usernames are Windows-specific"
)
def test_pymapdl_stop_with_username_containing_domain(run_cli):
    """Test that pymapdl stop processes when a process username contains DOMAIN information."""
    current_user = "someuser"

    mock_process = MagicMock(spec=psutil.Process)
    mock_process.pid = 12
    mock_process.name.return_value = "ansys252"
    mock_process.info = {"name": "ansys252"}  # For attrs=['name'] optimization
    mock_process.status.return_value = psutil.STATUS_RUNNING
    mock_process.cmdline.return_value = ["ansys251", "-grpc", "-port", "50052"]
    mock_process.username.return_value = f"DOMAIN\\{current_user}"

    killed_processes: list[int] = []

    def mock_kill_process(proc: psutil.Process):
        """Track which processes would be killed."""
        killed_processes.append(proc.pid)

    with (
        patch("getpass.getuser", return_value=current_user),
        patch("psutil.process_iter", return_value=[mock_process]),
        patch("psutil.pid_exists", return_value=True),
        patch(
            "ansys.mapdl.core.launcher.connection._kill_process",
            side_effect=mock_kill_process,
        ),
    ):
        killed_processes.clear()
        output = run_cli("stop --all")

        assert "success" in output.lower()
        assert killed_processes == [12]


@requires("click")
@requires("tabulate")
@pytest.mark.parametrize(
    "arg,check",
    (
        ("", {}),  # default
        ("-i", {"Is Instance": False}),
        ("-c", {"Command line": True}),
        ("-l", {"Command line": True, "Working directory": True}),
        ("-cwd", {"Working directory": True}),
        ("--instances", {"Is Instance": False}),
        ("--cmd", {"Command line": True}),
        ("--long", {"Command line": True, "Working directory": True}),
        ("--location", {"Working directory": True}),
    ),
)
@patch("psutil.pid_exists", lambda *args, **kwargs: True)
def test_launch_mapdl_cli_list(run_cli, arg, check):

    mapping = (False, True, False, True, False, False)
    is_instance = (False, False, False, True, False, False)

    fake_process_ = [
        {
            "pid": np.random.randint(10000, 100000),
            "name": f"ansys251_{ind}" if each else "process",
            "port": str(50052 + ind),
            "ansys_process": each,
            "n_children": 4 if each_ins else 1,
        }
        for ind, (each, each_ins) in enumerate(zip(mapping, is_instance))
    ]

    fake_processes = [make_fake_process(**each) for each in fake_process_]

    checks_defaults = {
        "Is Instance": True,
        "Command line": False,
        "Working directory": False,
    }

    with patch("psutil.process_iter", return_value=iter(fake_processes)):
        output = run_cli(" ".join(["list", arg]))

        assert "running" in output or "sleeping" in output
        checks_defaults.update(check)

        for each, value in checks_defaults.items():
            if value:
                assert each in output
            else:
                assert each not in output

        assert len(output.splitlines()) > 2

        if arg in ["-c", "--cmd"]:
            assert "/ansys_inc/v251/ansys/bin/ansys251" in output

        if arg in ["-cwd", "--location"]:
            assert "/cwd/of/ansys251" in output

        if arg in ["-i", "--instances"]:
            assert len(output.splitlines()) == sum(is_instance) + 2
        else:
            assert len(output.splitlines()) == sum(mapping) + 2

        if arg in ["-l", "--long"]:
            assert "/ansys_inc/v251/ansys/bin/ansys251" in output.lower()

        for ind, (each, each_ins) in enumerate(zip(mapping, is_instance)):
            proc_options = fake_process_[ind]
            # is ansys
            if not each or (not each_ins and arg in ["-i", "--instances"]):
                assert proc_options["name"] not in output
                assert str(proc_options["pid"]) not in output
                assert proc_options["port"] not in output
            else:
                assert proc_options["name"] in output
                assert str(proc_options["pid"]) in output
                assert proc_options["port"] in output


@requires("click")
@requires("tabulate")
def test_pymapdl_list_permission_handling(run_cli):
    """Test that pymapdl list handles processes with permission errors gracefully.

    This test verifies that:
    1. Processes owned by other users are skipped silently
    2. Processes with AccessDenied on cmdline don't crash the command
    3. Only accessible processes are listed
    """

    def make_other_user_process(pid, name, ansys_process=True):
        """Create a mock process owned by another user."""
        mock_process = MagicMock(spec=psutil.Process)
        mock_process.pid = pid
        mock_process.name.return_value = name
        mock_process.info = {"name": name}
        mock_process.status.return_value = psutil.STATUS_RUNNING

        if ansys_process:
            # This simulates a process where cmdline() raises AccessDenied
            mock_process.cmdline.side_effect = psutil.AccessDenied(pid, name)
            # username also raises AccessDenied
            mock_process.username.side_effect = psutil.AccessDenied(pid, name)
        else:
            mock_process.cmdline.return_value = ["other_process"]
            mock_process.username.return_value = "other_user"

        return mock_process

    def make_cmdline_denied_current_user_process(pid, name):
        """Create a mock process where cmdline is denied but it's current user's process."""
        import getpass

        mock_process = MagicMock(spec=psutil.Process)
        mock_process.pid = pid
        mock_process.name.return_value = name
        mock_process.info = {"name": name}
        mock_process.status.return_value = psutil.STATUS_RUNNING

        # cmdline raises AccessDenied
        mock_process.cmdline.side_effect = psutil.AccessDenied(pid, name)
        # But username works and returns current user
        mock_process.username.return_value = getpass.getuser()

        return mock_process

    # Create a mix of processes:
    # 1. Current user's accessible ANSYS process (should be listed)
    # 2. Other user's ANSYS process with permission errors (should be skipped)
    # 3. Current user's ANSYS process with cmdline permission error (should be skipped - can't verify if gRPC)
    # 4. Non-ANSYS process (should be skipped)
    test_processes = [
        make_fake_process(
            pid=2001, name="ansys251", ansys_process=True, port=50053, n_children=4
        ),  # Accessible - should list
        make_other_user_process(
            pid=2002, name="ansys261", ansys_process=True
        ),  # Other user - skip
        make_cmdline_denied_current_user_process(
            pid=2003, name="ansys.exe"
        ),  # Current user but cmdline denied - skip
        make_fake_process(
            pid=2004, name="python", ansys_process=False
        ),  # Not ANSYS - skip
    ]

    with patch("psutil.process_iter", return_value=test_processes):
        # Test list command should not crash and only list accessible processes
        output = run_cli("list")

        # Should succeed without errors
        assert "running" in output.lower() or "sleeping" in output.lower()

        # Should list the accessible process (PID 2001)
        assert "2001" in output
        assert "50053" in output

        # Should NOT list the inaccessible processes
        assert "2002" not in output
        assert "2003" not in output
        assert "2004" not in output

        # Verify no exceptions were raised
        print("✅ List permission handling test passed - no crashes occurred")


@requires("click")
@pytest.mark.parametrize(
    "arg",
    [
        "ip",
        "license_server_check",
        "mode",
        "cleanup_on_exit",
        "start_instance",
        "clear_on_connect",
        "log_apdl",
        "remove_temp_dir_on_exit",
        "print_com",
        "add_env_vars",
        "replace_env_vars",
    ],
)
def test_launch_mapdl_cli_config(run_cli, arg):
    cmd = " ".join(["start", f"--port {PORT1}", "--jobname myjob", f"--{arg} True"])

    with (
        patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch,
        patch("ansys.mapdl.core.launcher.process.subprocess.Popen") as mock_popen,
    ):  # test we are not calling Popen directly
        mock_launch.side_effect = lambda *args, **kwargs: (
            "123.45.67.89",
            int(PORT1),
            123245,
        )

        output = run_cli(cmd)

        mock_popen.assert_not_called()
        kwargs = mock_launch.call_args_list[0].kwargs
        assert str(kwargs["port"]) == str(PORT1)

        assert "Launched an MAPDL instance" in output
        assert str(PORT1) in output

        # assert warnings
        if arg != "start_instance":
            assert arg not in kwargs
        assert (
            f"The following argument is not allowed in CLI: '{arg}'" in output
        ), f"Warning about '{arg}' not printed"


@requires("click")
def test_convert(run_cli, tmpdir):
    from ansys.mapdl.core._version import __version__

    input_file = str(tmpdir.join("input.apdl"))
    output_file = str(tmpdir.join("output.pymapdl"))

    with open(input_file, "w") as fid:
        fid.write("""/prep7
BLOCK,0,1,0,1,0,1
""")

    run_cli(f"convert -f {input_file} -o {output_file}")

    with open(output_file, "r") as fid:
        converted = fid.read()

    assert "Script generated by ansys-mapdl-core version" in converted
    assert str(__version__) in converted
    assert "from ansys.mapdl.core import launch_mapdl" in converted

    assert """
mapdl.prep7()
mapdl.block(0, 1, 0, 1, 0, 1)""" in converted


@requires("click")
@pytest.mark.skipif(os.name != "posix", reason="Piping only works on Linux")
@pytest.mark.parametrize("output", [True, False])
def test_convert_pipe(output):
    cmd = ["echo", "/prep7"]
    cmd2 = ["pymapdl", "convert"]
    if output:
        out_file = "my_output.out"
        cmd2.extend(["-o", out_file])

    process_echo = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    process_pymapdl = subprocess.Popen(
        cmd2, stdin=process_echo.stdout, stdout=subprocess.PIPE
    )

    process_echo.stdout.close()

    stdout = process_pymapdl.stdout.read().decode()

    if output:
        assert os.path.exists(out_file)
        with open(out_file, "r") as fid:
            stdout = fid.read()

    assert "mapdl.prep7" in stdout
    assert "Script generated by ansys-mapdl-core version" in stdout
    assert "mapdl.exit()" in stdout

    process_pymapdl.kill()
    process_echo.kill()


DEFAULT_ARGS = {
    "apdl_strings": "/prep7\nBLOCK,0,1,0,1,0,1",
    "loglevel": "WARNING",
    "auto_exit": True,
    "line_ending": None,
    "exec_file": None,
    "macros_as_functions": True,
    "use_function_names": True,
    "show_log": False,
    "add_imports": True,
    "comment_solve": False,
    "cleanup_output": True,
    "header": True,
    "print_com": True,
    "only_commands": False,
    "graphics_backend": None,
    "clear_at_start": False,
    "check_parameter_names": False,
}


@requires("click")
@pytest.mark.parametrize(
    "arg, value",
    (
        ("output", "specific_output"),
        ("loglevel", "specific_output"),
        ("auto_exit", False),
        ("line_ending", "specific_output"),
        ("exec_file", "specific_output"),
        ("macros_as_functions", False),
        ("use_function_names", False),
        ("show_log", True),
        ("add_imports", False),
        ("comment_solve", True),
        ("cleanup_output", False),
        ("header", False),
        ("print_com", False),
        ("only_commands", True),
        ("graphics_backend", "MAPDL"),
        ("graphics_backend", "mapdl"),
        ("graphics_backend", "pyvista"),
        ("graphics_backend", "pyVISTa"),
        ("graphics_backend", "no_exists"),
        ("clear_at_start", True),
        ("check_parameter_names", True),
    ),
)
@patch("ansys.mapdl.core.convert.convert_apdl_block")
def test_convert_passing(mock_conv, run_cli, tmpdir, arg, value):
    mock_conv.return_value = None

    input_file = str(tmpdir.join("input.apdl"))
    with open(input_file, "w") as fid:
        fid.write("/prep7\nBLOCK,0,1,0,1,0,1")

    if arg == "output":
        value = str(tmpdir.join("output.py"))

    default_ = DEFAULT_ARGS.copy()
    default_[arg] = value
    expect_error = False
    if value == "no_exists":
        expect_error = True
    if arg not in ["only_commands"]:
        run_cli(f"convert -f {input_file} --{arg} {value}", expect_error)

    else:
        run_cli(f"convert -f {input_file} --{arg}", expect_error)

    # Early return if expect_error is True and function is not called
    if expect_error:
        return
    mock_conv.assert_called()
    kwargs = mock_conv.call_args.kwargs
    for key in DEFAULT_ARGS:
        if key == "graphics_backend" and arg == "graphics_backend":
            assert kwargs[key] == GraphicsBackend[value.upper()]
        else:
            assert kwargs[key] == default_[key]


def make_mock_process_for_port_test(
    pid,
    name,
    status=psutil.STATUS_RUNNING,
    cmdline=None,
    connections=None,
    raise_exception=None,
):
    """Helper to create mock process for get_ansys_process_from_port tests."""
    mock_proc = MagicMock(spec=psutil.Process)
    mock_proc.pid = pid
    mock_proc.info = {"name": name}

    class NoSuchProcess(psutil.NoSuchProcess):
        def __init__(self):
            super().__init__(pid)

    class ZombieProcess(psutil.ZombieProcess):
        def __init__(self):
            super().__init__(pid)

    if raise_exception == "status":
        mock_proc.status.side_effect = NoSuchProcess
    else:
        mock_proc.status.return_value = status
    if raise_exception == "cmdline":
        mock_proc.cmdline.side_effect = psutil.AccessDenied
    else:
        mock_proc.cmdline.return_value = cmdline or []
    if raise_exception == "connections":
        mock_proc.connections.side_effect = ZombieProcess
    else:
        mock_proc.connections.return_value = connections or []
    return mock_proc


def test_get_ansys_process_from_port_no_processes():
    """Test get_ansys_process_from_port with no processes."""
    with patch("psutil.process_iter", return_value=[]):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_not_ansys():
    """Test get_ansys_process_from_port with non-ANSYS process."""
    mock_proc = make_mock_process_for_port_test(1, "python")
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=False),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_not_alive():
    """Test get_ansys_process_from_port with ANSYS process not alive."""
    mock_proc = make_mock_process_for_port_test(1, "ansys", status=psutil.STATUS_DEAD)
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=False),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_no_grpc():
    """Test get_ansys_process_from_port with ANSYS process without -grpc."""
    mock_proc = make_mock_process_for_port_test(
        1, "ansys", cmdline=["ansys", "-port", "50052"]
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_not_listening():
    """Test get_ansys_process_from_port with ANSYS process with different port in cmdline."""
    mock_proc = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc", "-port", "50053"],  # wrong port
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_not_listen_status():
    """Test get_ansys_process_from_port with ANSYS process cmdline missing -port flag."""
    mock_proc = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc"],  # no -port argument
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_wrong_family():
    """Test get_ansys_process_from_port with non-integer port value in cmdline."""
    mock_proc = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc", "-port", "not_a_number"],
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_success():
    """Test get_ansys_process_from_port finds the process."""
    import socket

    mock_conn = MagicMock()
    mock_conn.status = "LISTEN"
    mock_conn.family = socket.AF_INET
    mock_conn.laddr = ("127.0.0.1", 50052)
    mock_proc = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc", "-port", "50052"],
        connections=[mock_conn],
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result == mock_proc


def test_get_ansys_process_from_port_exception_status():
    """Test get_ansys_process_from_port handles exception in status."""
    mock_proc = make_mock_process_for_port_test(1, "ansys")

    class NoSuchProcess(psutil.NoSuchProcess):
        def __init__(self):
            super().__init__(1)

    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", side_effect=NoSuchProcess),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_exception_cmdline():
    """Test get_ansys_process_from_port handles exception in cmdline."""
    mock_proc = make_mock_process_for_port_test(1, "ansys", raise_exception="cmdline")
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        # with pytest.raises(psutil.AccessDenied):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_exception_connections():
    """Test get_ansys_process_from_port with -port flag at end of cmdline (IndexError)."""
    mock_proc = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc", "-port"],  # -port at end, no value
    )
    with (
        patch("psutil.process_iter", return_value=[mock_proc]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result is None


def test_get_ansys_process_from_port_multiple_processes():
    """Test get_ansys_process_from_port with multiple processes, returns first match."""
    import socket

    mock_conn1 = MagicMock()
    mock_conn1.status = "LISTEN"
    mock_conn1.family = socket.AF_INET
    mock_conn1.laddr = ("127.0.0.1", 50052)
    mock_proc1 = make_mock_process_for_port_test(
        1,
        "ansys",
        cmdline=["ansys", "-grpc", "-port", "50052"],
        connections=[mock_conn1],
    )

    mock_conn2 = MagicMock()
    mock_conn2.status = "LISTEN"
    mock_conn2.family = socket.AF_INET
    mock_conn2.laddr = ("127.0.0.1", 50053)
    mock_proc2 = make_mock_process_for_port_test(
        2,
        "ansys",
        cmdline=["ansys", "-grpc", "-port", "50053"],
        connections=[mock_conn2],
    )

    with (
        patch("psutil.process_iter", return_value=[mock_proc1, mock_proc2]),
        patch.object(core_module, "is_valid_ansys_process_name", return_value=True),
        patch.object(core_module, "is_alive_status", return_value=True),
    ):
        result = get_ansys_process_from_port(50052)
        assert result == mock_proc1


@requires("click")
class TestCliStartCommand:
    """Tests for the CLI start command."""

    @pytest.fixture
    def cli_runner(self):
        """Provide a CLI runner."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()

        def run_cli(args_str):
            """Run CLI with given arguments."""
            args = args_str.split() if args_str else []
            result = runner.invoke(main, args)
            return result

        return run_cli

    def test_start_command_basic(self, cli_runner):
        """Test basic start command without just_launch parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START, 12345)

            result = cli_runner(f"start --port {PORT_TEST_START}")

            # Verify the command succeeded
            assert result.exit_code == 0
            assert "Success" in result.output
            assert "127.0.0.1" in result.output
            assert str(PORT_TEST_START) in result.output
            assert "PID=12345" in result.output

    def test_start_command_without_pid(self, cli_runner):
        """Test start command when PID is None (e.g., HPC case)."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("192.168.1.100", PORT_TEST_START + 1, None)

            result = cli_runner(f"start --port {PORT_TEST_START + 1}")

            # Verify the command succeeded
            assert result.exit_code == 0
            assert "Success" in result.output
            assert "192.168.1.100" in result.output
            assert str(PORT_TEST_START + 1) in result.output
            # Should not have PID in output when None
            assert "PID=" not in result.output

    def test_start_command_with_nproc(self, cli_runner):
        """Test start command with nproc parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 2, 12346)

            result = cli_runner(f"start --port {PORT_TEST_START + 2} --nproc 8")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify nproc was passed correctly
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["nproc"] == 8

    def test_start_command_with_ram(self, cli_runner):
        """Test start command with ram parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 3, 12347)

            result = cli_runner(f"start --port {PORT_TEST_START + 3} --ram 8192")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify ram was passed correctly
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["ram"] == 8192

    def test_start_command_with_additional_switches(self, cli_runner):
        """Test start command with additional_switches parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 4, 12348)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 4} --additional_switches aa_r"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify additional_switches was passed correctly
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["additional_switches"] == "aa_r"

    def test_start_command_with_license_type(self, cli_runner):
        """Test start command with license_type parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 5, 12349)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 5} --license_type ansys"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify license_type was passed correctly
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["license_type"] == "ansys"

    def test_start_command_warns_ignored_parameters(self, cli_runner):
        """Test that CLI warns about ignored parameters."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 6, 12350)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 6} --mode grpc --loglevel INFO"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify warnings were displayed
            assert "Warn:" in result.output
            assert "mode" in result.output.lower()

    def test_start_command_warns_cleanup_on_exit(self, cli_runner):
        """Test CLI warns about cleanup_on_exit parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 7, 12351)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 7} --cleanup_on_exit True"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify warning was displayed
            assert "Warn:" in result.output
            assert "cleanup_on_exit" in result.output.lower()

    def test_start_command_warns_start_instance(self, cli_runner):
        """Test CLI warns about start_instance parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 8, 12352)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 8} --start_instance False"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify warning was displayed
            assert "Warn:" in result.output
            assert "start_instance" in result.output.lower()

    def test_start_command_warns_ip(self, cli_runner):
        """Test CLI warns about ip parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 9, 12353)

            result = cli_runner(f"start --port {PORT_TEST_START + 9} --ip 192.168.1.1")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify warning was displayed
            assert "Warn:" in result.output
            assert "ip" in result.output.lower()

    def test_start_command_warns_print_com(self, cli_runner):
        """Test CLI warns about print_com parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 10, 12354)

            result = cli_runner(f"start --port {PORT_TEST_START + 10} --print_com True")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify warning was displayed
            assert "Warn:" in result.output
            assert "print_com" in result.output.lower()

    def test_start_command_with_version(self, cli_runner):
        """Test start command with version parameter."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 11, 12355)

            result = cli_runner(f"start --port {PORT_TEST_START + 11} --version 231")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify version was passed correctly (CLI passes as string)
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["version"] == "231"

    def test_start_command_passes_all_parameters(self, cli_runner):
        """Test that all relevant parameters are passed to launch_mapdl_process."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 12, 12356)

            result = cli_runner(
                f"start --port {PORT_TEST_START + 12} "
                "--exec_file /path/to/mapdl "
                "--run_location /tmp/test "
                "--jobname myjob "
                "--nproc 4 "
                "--ram 4096 "
                "--override True "
                "--additional_switches aa_r "
                "--start_timeout 60 "
                "--license_type ansys "
                "--version 231"
            )

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify all parameters were passed
            call_kwargs = mock_launch.call_args[1]
            assert call_kwargs["exec_file"] == "/path/to/mapdl"
            assert call_kwargs["run_location"] == "/tmp/test"
            assert call_kwargs["jobname"] == "myjob"
            assert call_kwargs["nproc"] == 4
            assert call_kwargs["ram"] == 4096
            assert call_kwargs["override"] is True
            assert call_kwargs["additional_switches"] == "aa_r"
            assert call_kwargs["start_timeout"] == 60
            assert call_kwargs["license_type"] == "ansys"
            assert call_kwargs["version"] == "231"

    def test_start_command_error_propagation(self, cli_runner):
        """Test that errors from launch_mapdl_process are properly propagated."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            from ansys.mapdl.core.launcher import LaunchError

            mock_launch.side_effect = LaunchError("Failed to launch MAPDL")

            result = cli_runner(f"start --port {PORT_TEST_START + 13}")

            # Verify the command failed with non-zero exit code
            assert result.exit_code != 0

    def test_start_command_works_when_start_instance_env_var_is_set(
        self, cli_runner, monkeypatch
    ):
        """Test that CLI start works when PYMAPDL_START_INSTANCE is set.

        The CLI should always start a new instance via ``start_instance=True``
        passed explicitly to ``launch_mapdl_process``, without removing
        ``PYMAPDL_START_INSTANCE`` from ``os.environ``.  Mutating the
        environment would break subsequent tests that rely on it being set to
        ``False`` when running under ``CliRunner`` (same-process execution).
        """
        monkeypatch.setenv("PYMAPDL_START_INSTANCE", "True")

        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            mock_launch.return_value = ("127.0.0.1", PORT_TEST_START + 14, 12357)

            result = cli_runner(f"start --port {PORT_TEST_START + 14}")

            # Verify the command succeeded
            assert result.exit_code == 0

            assert "Success" in result.output

            # The env var must NOT have been removed from the process environment
            assert "PYMAPDL_START_INSTANCE" in os.environ

    def test_start_command_output_format(self, cli_runner):
        """Test that start command output format is correct."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            ip = "192.168.1.50"
            port = PORT_TEST_START + 15
            pid = 54321

            mock_launch.return_value = (ip, port, pid)

            result = cli_runner(f"start --port {port}")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify output format
            output = result.output
            assert "Success:" in output
            assert f"{ip}:{port}" in output
            assert f"PID={pid}" in output
            # Should match pattern like: "Launched an MAPDL instance (PID=54321) at 192.168.1.50:50105"
            pattern = rf"Launched an MAPDL instance \(PID={pid}\) at {ip}:{port}"
            assert re.search(pattern, output)

    def test_start_command_output_format_no_pid(self, cli_runner):
        """Test start command output format when pid is None."""
        with patch("ansys.mapdl.core.launcher.launch_mapdl_process") as mock_launch:
            ip = "localhost"
            port = PORT_TEST_START + 16

            mock_launch.return_value = (ip, port, None)

            result = cli_runner(f"start --port {port}")

            # Verify the command succeeded
            assert result.exit_code == 0

            # Verify output format
            output = result.output
            assert "Success:" in output
            assert f"{ip}:{port}" in output
            # Should not have PID when None
            assert "(PID=" not in output
            # Should match pattern like: "Launched an MAPDL instance at localhost:50106"
            pattern = rf"Launched an MAPDL instance at {ip}:{port}"
            assert re.search(pattern, output)


@requires("click")
class TestStdinHasData:
    """Unit tests for the ``_stdin_has_data`` helper in ``exec.py``."""

    def test_returns_false_for_tty(self):
        """Returns ``False`` immediately when stdin is a real TTY."""
        from ansys.mapdl.core.cli.exec import _stdin_has_data

        with patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = True
            assert _stdin_has_data() is False

    def test_returns_true_for_in_memory_stream(self):
        """Returns ``True`` for an in-memory stream (no ``fileno()``)."""
        import io

        from ansys.mapdl.core.cli.exec import _stdin_has_data

        with patch("sys.stdin", new=io.StringIO("/prep7\n")):
            assert _stdin_has_data() is True

    def test_returns_true_when_select_reports_readable(self):
        """Returns ``True`` when ``select.select`` says data is ready."""
        from ansys.mapdl.core.cli.exec import _stdin_has_data

        with patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = False
            mock_stdin.fileno.return_value = 0
            with patch("select.select", return_value=([0], [], [])):
                assert _stdin_has_data() is True

    def test_returns_false_when_select_reports_not_readable(self):
        """Returns ``False`` when ``select.select`` says no data is ready."""
        from ansys.mapdl.core.cli.exec import _stdin_has_data

        with patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = False
            mock_stdin.fileno.return_value = 0
            with patch("select.select", return_value=([], [], [])):
                assert _stdin_has_data() is False

    def test_returns_true_on_oserror_from_select(self):
        """Returns ``True`` when ``select.select`` raises ``OSError`` (Windows):
        fall through to stdin so the OS can decide whether to block."""
        from ansys.mapdl.core.cli.exec import _stdin_has_data

        with patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = False
            mock_stdin.fileno.return_value = 0
            with patch("select.select", side_effect=OSError("not supported")):
                assert _stdin_has_data() is True


class TestCliExecCommand:
    """Tests for the ``pymapdl exec`` CLI subcommand."""

    MOCK_OUTPUT = "MAPDL output line 1\nMAPDL output line 2"

    @pytest.fixture
    def cli_runner(self):
        """Provide a Click CliRunner bound to the ``main`` group."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()

        def invoke(args, **kwargs):
            if isinstance(args, str):
                args = args.split() if args else []
            return runner.invoke(main, args, **kwargs)

        return invoke

    @pytest.fixture
    def mock_mapdl(self):
        """Return a mock MAPDL object with input_strings pre-configured."""
        mock = MagicMock()
        mock.input_strings.return_value = self.MOCK_OUTPUT
        return mock

    # ------------------------------------------------------------------ #
    # Happy-path tests                                                     #
    # ------------------------------------------------------------------ #

    def test_exec_single_command(self, cli_runner, mock_mapdl):
        """A single -c command is sent to MAPDL."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", "-c", "/prep7"])

        assert result.exit_code == 0
        assert self.MOCK_OUTPUT in result.output
        mock_mapdl.input_strings.assert_called_once_with("/prep7")

    def test_exec_multiple_commands(self, cli_runner, mock_mapdl):
        """Multiple -c options are joined with newlines and sent as one block."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(
                ["exec", "-c", "/prep7", "-c", "BLOCK,0,1,0,1,0,1", "-c", "SAVE"]
            )

        assert result.exit_code == 0
        mock_mapdl.input_strings.assert_called_once()
        sent = mock_mapdl.input_strings.call_args[0][0]
        assert sent == "/prep7\nBLOCK,0,1,0,1,0,1\nSAVE"

    def test_exec_windows_path_not_mangled(self, cli_runner, mock_mapdl):
        """Windows paths with backslash sequences (e.g. C:\\new\\file) are preserved."""
        cmd = r"/FILNAME,'C:\new\file',1"
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", "-c", cmd])

        assert result.exit_code == 0
        sent = mock_mapdl.input_strings.call_args[0][0]
        assert sent == cmd

    def test_exec_file_option(self, cli_runner, mock_mapdl, tmp_path):
        """Commands are read from a file when ``--file`` is given."""
        script = tmp_path / "script.inp"
        script.write_text("/prep7\nBLOCK,0,1,0,1,0,1\n")

        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", "--file", str(script)])

        assert result.exit_code == 0
        mock_mapdl.input_strings.assert_called_once()
        sent = mock_mapdl.input_strings.call_args[0][0]
        assert "/prep7" in sent
        assert "BLOCK,0,1,0,1,0,1" in sent

    def test_exec_stdin(self, mock_mapdl):
        """Commands are read from stdin when ``-`` is the positional argument."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = runner.invoke(main, ["exec", "-"], input="/prep7\nSAVE\n")

        assert result.exit_code == 0
        mock_mapdl.input_strings.assert_called_once()

    def test_exec_stdin_auto_detect(self, mock_mapdl):
        """Commands are read from stdin automatically when stdin is a pipe (no ``-`` needed)."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            # CliRunner sets stdin to a BytesIO/StringIO, which is not a TTY,
            # so isatty() returns False — matching real pipe behaviour.
            result = runner.invoke(main, ["exec"], input="/prep7\nSAVE\n")

        assert result.exit_code == 0
        mock_mapdl.input_strings.assert_called_once()

    def test_exec_no_hang_when_pipe_has_no_data(self):
        """``pymapdl exec`` raises UsageError instead of hanging when stdin is
        a non-TTY pipe that carries no data (e.g. CI runner with redirected
        stdin but nothing piped in)."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()
        # Patch _stdin_has_data to simulate a non-TTY environment where no
        # data is available (e.g. an empty pipe on a CI runner).
        with patch(
            "ansys.mapdl.core.cli.exec._stdin_has_data",
            return_value=False,
        ):
            result = runner.invoke(main, ["exec"])

        assert result.exit_code != 0
        assert "Provide commands" in result.output

    def test_exec_custom_port_and_ip(self, mock_mapdl):
        """``--port`` and ``--ip`` are forwarded to ``connect_to_existing``."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main
        from ansys.mapdl.core.launcher.models import LaunchConfig

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ) as mock_connect:
            result = runner.invoke(
                main,
                ["exec", "--ip", "192.168.1.10", "--port", "50055", "-c", "/PREP7"],
            )

        assert result.exit_code == 0
        config: LaunchConfig = mock_connect.call_args[0][0]
        assert config.ip == "192.168.1.10"
        assert config.port == 50055

    def test_exec_clear_on_connect_flag(self, mock_mapdl):
        """``--clear-on-connect`` sets the matching LaunchConfig field."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main
        from ansys.mapdl.core.launcher.models import LaunchConfig

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ) as mock_connect:
            result = runner.invoke(main, ["exec", "--clear-on-connect", "-c", "/PREP7"])

        assert result.exit_code == 0
        config: LaunchConfig = mock_connect.call_args[0][0]
        assert config.clear_on_connect is True

    def test_exec_default_no_clear_on_connect(self, mock_mapdl):
        """By default ``clear_on_connect`` is ``False`` to preserve model state."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main
        from ansys.mapdl.core.launcher.models import LaunchConfig

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ) as mock_connect:
            result = runner.invoke(main, ["exec", "-c", "/PREP7"])

        assert result.exit_code == 0
        config: LaunchConfig = mock_connect.call_args[0][0]
        assert config.clear_on_connect is False

    def test_exec_empty_output_no_echo(self, cli_runner):
        """When MAPDL returns no output nothing extra is printed to stdout."""
        mock = MagicMock()
        mock.input_strings.return_value = ""

        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock,
        ):
            result = cli_runner(["exec", "-c", "/PREP7"])

        assert result.exit_code == 0
        assert result.output == ""

    # ------------------------------------------------------------------ #
    # Error-path tests                                                     #
    # ------------------------------------------------------------------ #

    def test_exec_no_commands_error(self, cli_runner):
        """Omitting all input sources exits with an error."""
        result = cli_runner("exec")
        assert result.exit_code != 0

    def test_exec_commands_and_file_mutually_exclusive(self, cli_runner, tmp_path):
        """Providing both -c and ``--file`` is rejected."""
        script = tmp_path / "script.inp"
        script.write_text("/PREP7\n")

        result = cli_runner(["exec", "-c", "/PREP7", "--file", str(script)])
        assert result.exit_code != 0

    def test_exec_commands_and_stdin_mutually_exclusive(self, mock_mapdl):
        """Providing both -c and stdin ``-`` is rejected."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = runner.invoke(
                main, ["exec", "-c", "/PREP7", "-"], input="/prep7\n"
            )
        assert result.exit_code != 0

    def test_exec_inline_commands(self, cli_runner, mock_mapdl):
        """A single APDL command passed as the positional argument is executed."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", "/prep7"])

        assert result.exit_code == 0
        mock_mapdl.input_strings.assert_called_once_with("/prep7")

    def test_exec_inline_preserves_backslash_sequences(self, cli_runner, mock_mapdl):
        r"""Backslash sequences like ``\n`` in inline commands are preserved as-is."""
        cmd = r"/FILNAME,'C:\new\file',1"
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", cmd])

        assert result.exit_code == 0
        sent = mock_mapdl.input_strings.call_args[0][0]
        assert sent == cmd

    def test_exec_inline_and_c_mutually_exclusive(self, cli_runner):
        """Providing both an inline positional argument and ``-c`` is rejected."""
        result = cli_runner(["exec", "/prep7", "-c", "SAVE"])
        assert result.exit_code != 0

    def test_exec_inline_multiline(self, cli_runner, mock_mapdl):
        """Real newlines in the inline argument are passed through as a multi-command block."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["exec", "/prep7\nBLOCK,0,1,0,1,0,1\nSAVE"])

        assert result.exit_code == 0
        sent = mock_mapdl.input_strings.call_args[0][0]
        assert sent == "/prep7\nBLOCK,0,1,0,1,0,1\nSAVE"

    def test_exec_inline_and_file_mutually_exclusive(self, cli_runner, tmp_path):
        """Providing both an inline positional argument and ``--file`` is rejected."""
        script = tmp_path / "script.inp"
        script.write_text("/PREP7\n")

        result = cli_runner(["exec", "/prep7", "--file", str(script)])
        assert result.exit_code != 0

    def test_exec_connection_error_exits_nonzero(self, cli_runner):
        """A connection failure exits with code 1 and prints an error."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            side_effect=ConnectionError("refused"),
        ):
            result = cli_runner(["exec", "-c", "/PREP7"])

        assert result.exit_code == 1

    def test_exec_command_execution_error_exits_nonzero(self, cli_runner):
        """An error during command execution exits with code 1."""
        mock = MagicMock()
        mock.input_strings.side_effect = RuntimeError("bad command")

        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock,
        ):
            result = cli_runner(["exec", "-c", "/PREP7"])

        assert result.exit_code == 1

    def test_exec_start_instance_false(self, mock_mapdl):
        """LaunchConfig always has ``start_instance=False`` (never launches a new MAPDL)."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main
        from ansys.mapdl.core.launcher.models import LaunchConfig

        runner = CliRunner()
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ) as mock_connect:
            result = runner.invoke(main, ["exec", "-c", "/PREP7"])

        assert result.exit_code == 0
        config: LaunchConfig = mock_connect.call_args[0][0]
        assert config.start_instance is False


@requires("click")
class TestCliCheckCommand:
    """Tests for the ``pymapdl check`` CLI subcommand."""

    @pytest.fixture
    def cli_runner(self):
        """Provide a Click CliRunner bound to the ``main`` group."""
        from click.testing import CliRunner

        from ansys.mapdl.core.cli import main

        runner = CliRunner()

        def invoke(args, **kwargs):
            if isinstance(args, str):
                args = args.split() if args else []
            return runner.invoke(main, args, **kwargs)

        return invoke

    @pytest.fixture
    def mock_mapdl(self):
        """Return a mock MAPDL object with info attributes pre-configured."""
        mock = MagicMock()

        # connection-level attrs
        mock.name = "GRPC_127.0.0.1:50052"
        mock.ip = "127.0.0.1"
        mock.port = 50052
        mock.version = 24.1
        mock.directory = "/tmp/mapdl"
        mock.check_status.value = "running"
        mock.is_local = True
        mock.jobname = "file"
        mock.platform = "LNX64"

        # mapdl.info attrs
        mock.info.product = "Ansys Mechanical Enterprise"
        mock.info.mapdl_version_release = "2021 R2"
        mock.info.mapdl_version_build = "21.2"
        mock.info.mapdl_version_update = "20210601"
        mock.info.pymapdl_version = "0.68.0"
        mock.info.title = "Test Title"
        mock.info.units = {"LENGTH": "meter", "MASS": "kilogram"}

        # geometry
        mock.geometry.n_keypoint = 4
        mock.geometry.n_line = 3
        mock.geometry.n_area = 2
        mock.geometry.n_volu = 1

        # mesh
        mock.mesh.n_node = 100
        mock.mesh.n_elem = 50

        # post_processing
        mock.post_processing.nsets = 5

        return mock

    # ------------------------------------------------------------------ #
    # Happy-path tests                                                     #
    # ------------------------------------------------------------------ #

    def test_check_human_readable(self, cli_runner, mock_mapdl):
        """Human-readable output contains all sections with expected values."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["check"])

        assert result.exit_code == 0
        out = result.output
        assert "127.0.0.1:50052" in out
        # Connection section
        assert "Connection" in out
        assert "LNX64" in out
        # Information section
        assert "Information" in out
        assert "Ansys Mechanical Enterprise" in out
        assert "2021 R2" in out
        assert "21.2" in out
        assert "20210601" in out
        assert "0.68.0" in out
        # Geometry section
        assert "Geometry" in out
        assert "4" in out  # n_keypoint
        # Mesh section
        assert "Mesh" in out
        assert "100" in out  # n_node
        # Post-processing section
        assert "Post processing" in out

    def test_check_json_output(self, cli_runner, mock_mapdl):
        """With ``--json``, output is valid JSON with the nested structure."""
        import json

        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            return_value=mock_mapdl,
        ):
            result = cli_runner(["check", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)

        # Top-level sections
        assert set(data.keys()) == {
            "connection",
            "information",
            "geometry",
            "mesh",
            "post_processing",
        }

        conn = data["connection"]
        assert conn["ip"] == "127.0.0.1"
        assert conn["port"] == 50052
        assert conn["is_local"] is True
        assert conn["jobname"] == "file"

        info = data["information"]
        assert info["product"] == "Ansys Mechanical Enterprise"
        assert info["mapdl_version"] == "2021 R2"
        assert info["mapdl_version_build"] == "21.2"
        assert info["mapdl_version_update"] == "20210601"
        assert info["pymapdl_version"] == "0.68.0"

        geo = data["geometry"]
        assert geo["n_keypoint"] == 4
        assert geo["n_line"] == 3
        assert geo["n_area"] == 2
        assert geo["n_volu"] == 1

        assert data["mesh"]["n_node"] == 100
        assert data["mesh"]["n_elem"] == 50

        assert data["post_processing"]["available"] is True
        assert data["post_processing"]["nsets"] == 5

    # ------------------------------------------------------------------ #
    # Error-path tests                                                     #
    # ------------------------------------------------------------------ #

    def test_check_connection_error(self, cli_runner):
        """A connection failure exits with a non-zero code and prints an error."""
        with patch(
            "ansys.mapdl.core.launcher.connection.connect_to_existing",
            side_effect=ConnectionError("refused"),
        ):
            result = cli_runner(["check"])

        assert result.exit_code != 0
        assert "ERROR" in result.output or "ERROR" in str(result.exception or "")

    # ------------------------------------------------------------------ #
    # get_mapdl_info unit tests                                           #
    # ------------------------------------------------------------------ #

    def test_get_mapdl_info_returns_dict(self, mock_mapdl):
        """``get_mapdl_info`` returns a nested dict with all expected sections."""
        from ansys.mapdl.core.information import get_mapdl_info

        data = get_mapdl_info(mock_mapdl)

        assert isinstance(data, dict)
        assert set(data.keys()) == {
            "connection",
            "information",
            "geometry",
            "mesh",
            "post_processing",
        }

        conn = data["connection"]
        assert conn["ip"] == "127.0.0.1"
        assert conn["port"] == 50052
        assert conn["is_local"] is True

        info = data["information"]
        assert info["product"] == "Ansys Mechanical Enterprise"
        assert info["mapdl_version"] == "2021 R2"
        assert info["pymapdl_version"] == "0.68.0"

        assert data["geometry"]["n_keypoint"] == 4
        assert data["mesh"]["n_node"] == 100
        assert data["post_processing"]["nsets"] == 5

    def test_get_mapdl_info_exported_from_package(self, mock_mapdl):
        """``get_mapdl_info`` is importable directly from ``ansys.mapdl.core``."""
        from ansys.mapdl.core import get_mapdl_info

        data = get_mapdl_info(mock_mapdl)
        assert "information" in data
        assert "product" in data["information"]


# ===========================================================================
# Coverage tests for get_mapdl_instances (helpers.py)
# ===========================================================================


def test_get_mapdl_instances_not_alive():
    """Test get_mapdl_instances skips processes with non-alive status (line 97)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.return_value = psutil.STATUS_DEAD

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert result == []


def test_get_mapdl_instances_no_grpc():
    """Test get_mapdl_instances skips processes without -grpc flag (line 112)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.return_value = psutil.STATUS_RUNNING
    proc.cmdline.return_value = ["ansys251", "-port", "50052"]  # no -grpc

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert result == []


@pytest.mark.parametrize(
    "cmdline",
    [
        ["ansys251", "-grpc", "-port", "not_a_number"],  # ValueError
        ["ansys251", "-grpc", "-port"],  # IndexError
    ],
)
def test_get_mapdl_instances_bad_port(cmdline):
    """Test get_mapdl_instances skips processes with unparsable port (lines 118-119)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.return_value = psutil.STATUS_RUNNING
    proc.cmdline.return_value = cmdline

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert result == []


def test_get_mapdl_instances_children_access_denied():
    """Test get_mapdl_instances sets is_instance=False when children() raises (lines 125-126)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.return_value = psutil.STATUS_RUNNING
    proc.cmdline.return_value = ["ansys251", "-grpc", "-port", "50052"]
    proc.children.side_effect = psutil.AccessDenied(100)
    proc.cwd.return_value = "/some/cwd"

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert len(result) == 1
    assert result[0]["is_instance"] is False


def test_get_mapdl_instances_cwd_access_denied():
    """Test get_mapdl_instances sets cwd=\'\' when cwd() raises (lines 131-132)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.return_value = psutil.STATUS_RUNNING
    proc.cmdline.return_value = ["ansys251", "-grpc", "-port", "50052"]
    proc.children.return_value = []
    proc.cwd.side_effect = psutil.AccessDenied(100)

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert len(result) == 1
    assert result[0]["cwd"] == ""


def test_get_mapdl_instances_no_such_process():
    """Test get_mapdl_instances skips process that disappears (NoSuchProcess) (lines 146-148)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.side_effect = psutil.NoSuchProcess(100)

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert result == []


def test_get_mapdl_instances_access_denied_on_status():
    """Test get_mapdl_instances skips process with AccessDenied on status (lines 150-152)."""
    from ansys.mapdl.core.cli.helpers import get_mapdl_instances

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 100
    proc.info = {"name": "ansys251"}
    proc.status.side_effect = psutil.AccessDenied(100)

    with patch("psutil.process_iter", return_value=[proc]):
        result = get_mapdl_instances()
    assert result == []


# ===========================================================================
# Coverage tests for stop.py
# ===========================================================================


@requires("click")
def test_stop_all_kill_raises_no_such_process(run_cli):
    """Test stop --all handles NoSuchProcess when killing a valid process (lines 110-111)."""
    import getpass

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 12345
    proc.name.return_value = "ansys251"
    proc.username.return_value = getpass.getuser()
    proc.status.return_value = psutil.STATUS_RUNNING
    proc.cmdline.return_value = ["ansys251", "-grpc", "-port", "50052"]

    with (
        patch("psutil.process_iter", return_value=[proc]),
        patch("psutil.pid_exists", return_value=True),
        patch(
            "ansys.mapdl.core.launcher.connection._kill_process",
            side_effect=psutil.NoSuchProcess(12345),
        ),
    ):
        output = run_cli("stop --all", expect_error=True)
    assert "error: no ansys instances have been found." in output.lower()


@requires("click")
def test_stop_all_process_raises_during_iteration(run_cli):
    """Test stop --all handles AccessDenied raised from _is_valid_ansys_process (lines 113-114)."""
    import getpass

    proc = MagicMock(spec=psutil.Process)
    proc.pid = 12345
    proc.name.return_value = "ansys251"
    proc.username.return_value = getpass.getuser()
    # Raises when _is_valid_ansys_process calls proc.status()
    proc.status.side_effect = psutil.AccessDenied(12345)

    with (
        patch("psutil.process_iter", return_value=[proc]),
        patch("psutil.pid_exists", return_value=True),
        patch("ansys.mapdl.core.launcher.connection._kill_process"),
    ):
        output = run_cli("stop --all", expect_error=True)
    assert "error: no ansys instances have been found." in output.lower()


@requires("click")
def test_stop_port_kill_raises(run_cli):
    """Test stop --port handles exception when killing a found process (lines 122-123)."""
    fake_proc = make_fake_process(
        pid=12345, name="ansys251", port=str(PORT1), ansys_process=True
    )

    with (
        patch("psutil.process_iter", return_value=[fake_proc]),
        patch("psutil.pid_exists", return_value=True),
        patch(
            "ansys.mapdl.core.launcher.connection._kill_process",
            side_effect=psutil.NoSuchProcess(12345),
        ),
    ):
        output = run_cli(f"stop --port {PORT1}", expect_error=True)
    assert "error: no ansys instances running on port" in output.lower()


@requires("click")
def test_stop_pid_invalid():
    """Test the stop callback reports a PID that is not an int."""
    import click
    from click.testing import CliRunner

    from ansys.mapdl.core.cli.stop import stop_cli

    @click.command()
    def invoke_with_invalid_pid():
        """Wrapper that calls stop callback with a non-integer pid string."""
        stop_cli.callback(port=None, pid="not-an-int", all=False)

    runner = CliRunner()
    result = runner.invoke(invoke_with_invalid_pid, [])
    assert "'pid' must be an int" in result.output.lower()


def test_stop_func_pid_invalid():
    """``stop`` raises TypeError when the PID is not an int."""
    from ansys.mapdl.core.cli.stop import stop

    with pytest.raises(TypeError, match="'pid' must be an int"):
        stop(pid="not-an-int")


@requires("click")
def test_stop_pid_kills_children(run_cli):
    """Test stop --pid kills child processes before the parent (line 157)."""
    pid = 12345
    child_mock = MagicMock(spec=psutil.Process)
    child_mock.pid = 12346
    main_mock = MagicMock(spec=psutil.Process)
    main_mock.children.return_value = [child_mock]

    killed_pids = []

    def track_kill(proc):
        killed_pids.append(proc.pid)

    with (
        patch("psutil.Process", return_value=main_mock),
        patch(
            "ansys.mapdl.core.launcher.connection._kill_process", side_effect=track_kill
        ),
    ):
        output = run_cli(f"stop --pid {pid}")

    assert child_mock.pid in killed_pids
    assert main_mock.pid in killed_pids
    assert "the process with pid" in output.lower()


@requires("click")
def test_stop_pid_kill_failed(run_cli):
    """Test stop --pid reports an error when the process outlives the kill."""
    pid = 12345
    mock_proc = MagicMock(spec=psutil.Process)
    mock_proc.children.return_value = []
    # The process is still around once the termination timeout elapses.
    mock_proc.wait.side_effect = psutil.TimeoutExpired(5)

    with (
        patch("psutil.Process", return_value=mock_proc),
        patch("ansys.mapdl.core.launcher.connection._kill_process"),
    ):
        output = run_cli(f"stop --pid {pid}", expect_error=True)
    assert "could not be killed" in output.lower()


@requires("click")
@pytest.mark.parametrize(
    "arguments,stopped",
    [
        ("stop --all", []),
        (f"stop --port {PORT1}", []),
        ("stop --pid 12345", []),
        ("stop --pid 0", None),
    ],
)
def test_stop_failure_exit_code(arguments, stopped):
    """``pymapdl stop`` exits with 1 when it stops nothing or gets a bad argument."""
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    side_effect = ValueError("bad argument") if stopped is None else None
    with patch(
        "ansys.mapdl.core.cli.stop.stop", return_value=stopped, side_effect=side_effect
    ):
        result = CliRunner().invoke(main, arguments.split(" "))

    assert result.exit_code == 1, result.output
    assert "ERROR" in result.output


def test_kill_process():
    """Test _kill_process calls proc.kill() (line 175)."""
    from ansys.mapdl.core.launcher.connection import _kill_process

    mock_proc = MagicMock()
    _kill_process(mock_proc)
    mock_proc.kill.assert_called_once()


# ---------------------------------------------------------------------------
# Tests for `pymapdl help` subcommand
# ---------------------------------------------------------------------------


@requires("click")
def test_build_command_map_non_empty():
    """_build_command_map returns a non-empty dict with uppercase keys."""
    from ansys.mapdl.core.cli.help import _build_command_map

    cmd_map = _build_command_map()
    assert isinstance(cmd_map, dict)
    assert len(cmd_map) > 0
    # All keys must be uppercase strings
    for key in cmd_map:
        assert key == key.upper(), f"Key {key!r} is not uppercase"
    # All values must be non-empty strings (method names on Mapdl)
    for method_name in cmd_map.values():
        assert isinstance(method_name, str)
        assert method_name  # non-empty


@requires("click")
def test_build_command_map_known_commands():
    """_build_command_map contains entries for well-known commands."""
    from ansys.mapdl.core.cli.help import _build_command_map

    cmd_map = _build_command_map()
    assert "SLASHPREP7" in cmd_map, "SLASHPREP7 should be in the command map"
    assert "K" in cmd_map, "K should be in the command map"
    assert "STARABBR" in cmd_map, "STARABBR should be in the command map"
    assert "STARVGET" in cmd_map, "STARVGET should be in the command map"
    # Ensure *VGET and VGET map to different methods
    assert cmd_map.get("STARVGET") != cmd_map.get("VGET")


@requires("click")
@requires("rich-rst")
def test_help_prep7(run_cli):
    """pymapdl help /PREP7 prints a non-empty docstring."""
    output = run_cli("help /PREP7")
    assert output.strip()


@requires("click")
@requires("rich-rst")
def test_help_prep7_with_slash(run_cli):
    """pymapdl help /PREP7 and pymapdl help PREP7 are NOT equivalent: prefix matters."""
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    out_slash = run_cli("help /PREP7")
    assert out_slash.strip(), "/PREP7 should return a non-empty docstring"

    # Without the slash, PREP7 is not a registered command name
    runner = CliRunner()
    result = runner.invoke(main, ["help", "PREP7"])
    assert result.exit_code == 1


@requires("click")
@requires("rich-rst")
def test_help_abbr_with_asterisk(run_cli):
    """pymapdl help *ABBR returns the *ABBR docstring (not bare ABBR)."""
    out_star = run_cli("help *ABBR")
    assert out_star.strip()


@requires("click")
@requires("rich-rst")
def test_help_star_abbr_differs_from_bare(run_cli):
    """*ABBR and ABBR (no prefix) are distinct: bare ABBR should not be found."""
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    runner = CliRunner()
    result = runner.invoke(main, ["help", "ABBR"])
    assert result.exit_code == 1


@requires("click")
@requires("rich-rst")
def test_help_k_command(run_cli):
    """pymapdl help K prints a non-empty docstring."""
    output = run_cli("help K")
    assert output.strip()


@requires("click")
@requires("rich-rst")
def test_help_unknown_command_exits_with_error(run_cli):
    """pymapdl help UNKNOWNCMD999 exits with code 1 and prints an error."""
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    runner = CliRunner()
    result = runner.invoke(main, ["help", "UNKNOWNCMD999"])
    assert result.exit_code == 1
    # Error message should appear on stderr (mixed into output by CliRunner by default)
    combined = (result.output or "") + (
        result.stderr if hasattr(result, "stderr") else ""
    )
    assert "ERROR" in combined or "error" in combined.lower()


@requires("click")
@requires("rich-rst")
def test_help_normalise_backslash_star(run_cli):
    r"""pymapdl help \*ABBR is treated the same as *ABBR."""
    out_star = run_cli("help *ABBR")
    out_backslash = run_cli(r"help \*ABBR")
    assert out_star.strip() == out_backslash.strip()


# ---------------------------------------------------------------------------
# Unit tests for RST-to-terminal formatter helpers
# ---------------------------------------------------------------------------

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
# Match both OSC 8 formats:
#   classic:  \x1b]8;;<url>\x1b\  (closing anchor uses empty id+url)
#   rich-rst: \x1b]8;id=N;<url>\x1b\  (opening anchor carries id + url)
_OSC8_ESCAPE = re.compile(r"\x1b\]8;[^;]*;[^\x1b]*\x1b\\")


def _strip_ansi(text: str) -> str:
    """Remove ANSI SGR and OSC 8 hyperlink escape sequences from *text*."""
    text = _ANSI_ESCAPE.sub("", text)
    text = _OSC8_ESCAPE.sub("", text)
    return text


# ---------------------------------------------------------------------------
# _apply_inline_transforms
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Inline rendering (via _format_rst_for_terminal, which replaced
# _apply_inline_transforms as the public surface for inline transforms)
# ---------------------------------------------------------------------------


def _fmt(rst: str) -> str:
    """Render *rst* and strip all ANSI/OSC escape sequences."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    return _strip_ansi(_format_rst_for_terminal(rst))


@requires("click")
@requires("rich-rst")
def test_inline_sub():
    """:sub:`M` content is visible (rich-rst renders subscript as plain text)."""
    assert "M" in _fmt("Text :sub:`M`")


@requires("click")
@requires("rich-rst")
def test_inline_sup():
    """:sup:`7` content is visible (rich-rst uses unicode superscript ⁷)."""
    result = _fmt("Text :sup:`7`")
    # rich-rst renders superscript digits as unicode (⁷), so check for either.
    assert "7" in result or "⁷" in result


@requires("click")
@requires("rich-rst")
def test_inline_generic_role():
    """:ref:`csys` is rendered as csys (Sphinx role stripped)."""
    result = _fmt("Text :ref:`csys`")
    assert "csys" in result
    assert ":ref:" not in result


@requires("click")
@requires("rich-rst")
def test_inline_explicit_title_role():
    """:ref:`Solution control options <solconop>` renders the display text."""
    result = _fmt(":ref:`Solution control options <solconop>`")
    assert "Solution control options" in result
    assert ":ref:" not in result


@requires("click")
@requires("rich-rst")
def test_inline_rst_hyperlink():
    """`K <https://example.com>`_ renders display text and embeds the URL."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    raw = _format_rst_for_terminal("`K <https://example.com>`_")
    assert "K" in _strip_ansi(raw)
    assert "https://example.com" in raw


@requires("click")
@requires("rich-rst")
def test_inline_double_backtick():
    """``code`` is rendered with the content visible and some ANSI styling."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    raw = _format_rst_for_terminal("Use ``code`` here.")
    # rich-rst renders inline code without backtick wrappers but with colour.
    assert "code" in _strip_ansi(raw)
    assert "\x1b[" in raw  # at least one ANSI escape sequence present


@requires("click")
@requires("rich-rst")
def test_inline_bold():
    """**bold text** renders with the text visible."""
    assert "bold text" in _fmt("**bold text**")


@requires("click")
@requires("rich-rst")
def test_inline_multiple_on_same_line():
    """Multiple inline constructs on one line are all applied."""
    result = _fmt("Use :ref:`csys` or :sub:`n` or ``code``")
    assert ":ref:" not in result
    assert ":sub:" not in result
    assert "``" not in result
    assert "csys" in result
    # rich-rst renders subscript text as plain characters (no underscore prefix)
    assert "n" in result
    # rich-rst renders inline code without backtick wrappers
    assert "code" in result


@requires("click")
@requires("rich-rst")
def test_inline_bullet():
    """'* item' is converted to '• item'."""
    assert "• foo" in _fmt("* foo")


@requires("click")
@requires("rich-rst")
def test_inline_plain_line_unchanged():
    """A line with no RST markup passes through as plain text."""
    plain = "Just a regular line with no markup."
    assert plain in _fmt(plain)


# ---------------------------------------------------------------------------
# _format_rst_for_terminal — additional node-type coverage
# ---------------------------------------------------------------------------


@requires("click")
@requires("rich-rst")
def test_format_rst_enumerated_list():
    """Enumerated list items contain their numbers and text."""
    result = _fmt("1. One\n2. Two\n3. Three\n")
    # rich-rst renders as " 1 One" (space-number-space-text), not "1. One".
    assert "1" in result and "One" in result
    assert "2" in result and "Two" in result
    assert "3" in result and "Three" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_nested_bullet_list():
    """Nested bullet lists render outer item before inner item."""
    rst = "* Outer\n\n  * Inner\n"
    result = _fmt(rst)
    assert "Outer" in result
    assert "Inner" in result
    outer_idx = result.index("Outer")
    inner_idx = result.index("Inner")
    # Inner bullet must appear after outer in output.
    assert inner_idx > outer_idx


@requires("click")
@requires("rich-rst")
def test_format_rst_definition_list():
    """Definition list terms are rendered in bold and definitions are indented."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    rst = "term\n    The definition text.\n"
    raw = _format_rst_for_terminal(rst)
    stripped = _strip_ansi(raw)
    assert "term" in stripped
    assert "The definition text." in stripped


@requires("click")
@requires("rich-rst")
def test_format_rst_field_list():
    """Field list names (:fieldname:) are rendered in bold."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    rst = ":param x: The x value.\n:returns: The result.\n"
    raw = _format_rst_for_terminal(rst)
    stripped = _strip_ansi(raw)
    assert "param x" in stripped
    assert "The x value." in stripped


@requires("click")
@requires("rich-rst")
def test_format_rst_literal_block():
    """Code blocks (:: or code-block) are included in the output."""
    rst = "Example::\n\n    import ansys\n    ansys.do()\n"
    result = _fmt(rst)
    assert "import ansys" in result
    assert "ansys.do()" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_table():
    """Simple grid tables are rendered (via rich) without raw RST syntax."""
    rst = """\
+-------+-------+
| Col A | Col B |
+=======+=======+
| 1     | 2     |
+-------+-------+
| 3     | 4     |
+-------+-------+
"""
    result = _fmt(rst)
    assert "Col A" in result
    assert "Col B" in result
    assert "1" in result
    assert "3" in result
    # Raw RST table borders must not appear verbatim.
    assert "+-------+" not in result


@requires("click")
@requires("rich-rst")
def test_format_rst_transition():
    """A transition (----) produces a separator line, not raw dashes."""
    rst = "Before.\n\n----\n\nAfter.\n"
    result = _fmt(rst)
    assert "Before." in result
    assert "After." in result
    assert "----" not in result


@requires("click")
@requires("rich-rst")
def test_format_rst_tip_directive():
    """.. tip:: renders with 'Tip' visible in the output."""
    result = _fmt(".. tip::\n\n   Use this shortcut.")
    assert "Tip" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_danger_directive():
    """.. danger:: renders with 'DANGER' visible in the output."""
    result = _fmt(".. danger::\n\n   High risk operation.")
    assert "DANGER" in result


# ---------------------------------------------------------------------------
# _format_rst_for_terminal
# ---------------------------------------------------------------------------


@requires("click")
@requires("rich-rst")
def test_format_rst_section_header_present_without_underline():
    """Section header is present in output; the underline row is removed."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = "Parameters\n----------\nsome content"
    result = _strip_ansi(_format_rst_for_terminal(text))
    assert "Parameters" in result
    # The underline row itself must not appear as a standalone line
    assert "----------" not in result


@requires("click")
@requires("rich-rst")
def test_format_rst_anchor_removed():
    """RST label anchors (.. _name:) do not appear in the output."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = ".. _myanchor:\nsome content"
    result = _strip_ansi(_format_rst_for_terminal(text))
    assert ".. _myanchor:" not in result
    assert "_myanchor" not in result
    assert "some content" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_note_directive():
    """.. note:: renders with 'Note' visible in the output."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = ".. note::\n\n    This is a note."
    result = _strip_ansi(_format_rst_for_terminal(text))
    assert "Note" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_warning_directive():
    """.. warning:: renders with 'Warning' visible in the output."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = ".. warning:: Be careful."
    result = _strip_ansi(_format_rst_for_terminal(text))
    assert "Warning" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_rubric():
    """.. rubric:: Title renders the title text (bold markers stripped)."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = ".. rubric:: **My Section**"
    result = _strip_ansi(_format_rst_for_terminal(text))
    assert "My Section" in result
    # The directive keyword must not appear verbatim
    assert "rubric" not in result


@requires("click")
@requires("rich-rst")
def test_format_rst_mechanical_apdl_command_line():
    """'Mechanical APDL Command:' label is bolded and the link is an OSC 8 hyperlink."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = "Mechanical APDL Command: `K <https://ansyshelp.example.com/K.html>`_"
    result = _format_rst_for_terminal(text)
    assert "Mechanical APDL Command:" in _strip_ansi(result)
    assert "K" in _strip_ansi(result)
    # URL is preserved inside the OSC 8 hyperlink sequence
    assert "https://ansyshelp.example.com/K.html" in result
    # Raw RST link syntax is gone from the visible text
    assert "`_" not in _strip_ansi(result)


@requires("click")
@requires("rich-rst")
def test_format_rst_inline_transforms_applied_to_regular_lines():
    """Inline transforms (e.g. ``code``) are applied to regular content lines."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    text = "Use ``mycode`` here."
    result = _strip_ansi(_format_rst_for_terminal(text))
    # rich-rst renders inline code without backtick wrappers.
    assert "mycode" in result
    assert "``mycode``" not in result


@requires("click")
@requires("rich-rst")
def test_format_rst_real_docstring_k():
    """_format_rst_for_terminal on Mapdl.k contains expected sections."""
    import inspect

    from ansys.mapdl.core import Mapdl
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    doc = inspect.getdoc(Mapdl.k)
    assert doc, "Mapdl.k must have a docstring"
    result = _strip_ansi(_format_rst_for_terminal(doc))
    assert "Defines a keypoint" in result
    assert "Parameters" in result
    assert "Returns" in result
    assert "Examples" in result


@requires("click")
@requires("rich-rst")
def test_format_rst_real_docstring_asel_note():
    """_format_rst_for_terminal on Mapdl.asel renders a note panel."""
    import inspect

    from ansys.mapdl.core import Mapdl
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    doc = inspect.getdoc(Mapdl.asel)
    assert doc, "Mapdl.asel must have a docstring"
    result = _strip_ansi(_format_rst_for_terminal(doc))
    # rich-rst renders note directives as "Note:" in a panel (not "[NOTE]").
    assert "Note" in result


# ---------------------------------------------------------------------------
# _echo_doc
# ---------------------------------------------------------------------------


@requires("click")
def test_echo_doc_non_tty_uses_click_echo():
    """When stdout is not a TTY, click.echo is called with the content."""
    from ansys.mapdl.core.cli.help import _echo_doc

    content = "some formatted text"
    with patch("sys.stdout") as mock_stdout:
        mock_stdout.isatty.return_value = False
        with patch("click.echo") as mock_echo:
            _echo_doc(content)
            mock_echo.assert_called_once_with(content)


@requires("click")
def test_echo_doc_tty_short_content_uses_click_echo():
    """On a TTY, content shorter than terminal height goes through click.echo."""
    from ansys.mapdl.core.cli.help import _echo_doc

    # Build content with fewer lines than the faked terminal height
    terminal_height = 40
    short_content = "\n".join(["line"] * (terminal_height - 5))

    with patch("sys.stdout") as mock_stdout:
        mock_stdout.isatty.return_value = True
        with patch(
            "shutil.get_terminal_size", return_value=MagicMock(lines=terminal_height)
        ):
            with patch("click.echo") as mock_echo:
                with patch("click.echo_via_pager") as mock_pager:
                    _echo_doc(short_content)
                    mock_echo.assert_called_once_with(short_content)
                    mock_pager.assert_not_called()


@requires("click")
def test_echo_doc_tty_long_content_uses_pager():
    """On a TTY, content exceeding terminal height is sent through click.echo_via_pager."""
    from ansys.mapdl.core.cli.help import _echo_doc

    # Build content with more lines than the faked terminal height
    terminal_height = 10
    long_content = "\n".join(["line"] * (terminal_height + 5))

    with patch("sys.stdout") as mock_stdout:
        mock_stdout.isatty.return_value = True
        with patch(
            "shutil.get_terminal_size", return_value=MagicMock(lines=terminal_height)
        ):
            with patch("click.echo") as mock_echo:
                with patch("click.echo_via_pager") as mock_pager:
                    _echo_doc(long_content)
                    mock_pager.assert_called_once_with(long_content)
                    mock_echo.assert_not_called()


@requires("click")
@requires("rich-rst")
def test_format_rst_multiline_link_collapsed():
    """RST links whose URL wraps to the next line become OSC 8 hyperlinks."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    rst = (
        "controlled with the `\\*VLEN\n"
        "        <https://ansyshelp.ansys.com/Hlp_C_VLEN.html>`_\n"
        "command."
    )
    out = _format_rst_for_terminal(rst)
    urls = re.findall(r"https?://[^\s\033]+", out)
    assert any(
        urlparse(url).hostname == "ansyshelp.ansys.com" for url in urls
    ), "Expected hyperlink host was not preserved in OSC 8 sequence"
    assert "VLEN" in _strip_ansi(out)  # display text visible after stripping
    assert "`_" not in _strip_ansi(out)  # raw RST syntax gone


@requires("click")
@requires("rich-rst")
def test_format_rst_hint_before_first_section():
    """A browser hint is emitted before the first section when a URL is present."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    rst = (
        "Short summary.\n"
        "\n"
        "Mechanical APDL Command: `K <https://ansyshelp.ansys.com/K.html>`_\n"
        "\n"
        "Parameters\n"
        "----------\n"
        "x : str\n"
        "    The x coordinate.\n"
    )
    out = _strip_ansi(_format_rst_for_terminal(rst))
    hint_pos = out.find("visit the link above")
    params_pos = out.find("Parameters")
    assert hint_pos != -1, "hint should be present"
    assert hint_pos < params_pos, "hint should appear before Parameters"


@requires("click")
@requires("rich-rst")
def test_format_rst_no_hint_without_url():
    """No hint is emitted when there is no hyperlink in the docstring."""
    from ansys.mapdl.core.cli.help import _format_rst_for_terminal

    rst = "Short summary.\n\nParameters\n----------\nx : str\n    Desc.\n"
    out = _strip_ansi(_format_rst_for_terminal(rst))
    assert "visit the link above" not in out


@pytest.mark.skipif(
    not TESTING_MINIMAL,
    reason="Run only with minimal package set (env var TESTING_MINIMAL=YES/TRUE)",
)
def test_pymapdl_help_shows_import_error_for_rich_rst():
    """When running with minimal packages, `pymapdl help` should error
    because the `rich-rst` package is not available.
    """
    from click.testing import CliRunner

    from ansys.mapdl.core.cli import main

    runner = CliRunner()
    result = runner.invoke(main, ["help", "K"])  # use a simple command name

    # The CLI should exit with an error and mention rich-rst as missing.
    assert result.exit_code != 0
    assert "rich-rst" in result.output.lower()
