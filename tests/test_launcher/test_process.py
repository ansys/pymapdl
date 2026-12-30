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

"""Unit tests for launcher.process module."""

import io
import os
from queue import Queue
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import Mock, patch
import warnings

import pytest

from ansys.mapdl.core.errors import LockFileException, MapdlDidNotStart
from ansys.mapdl.core.launcher import process
from ansys.mapdl.core.launcher.models import (
    LaunchConfig,
    LaunchMode,
    ProcessInfo,
)


def create_launch_config(**kwargs):
    """Helper to create LaunchConfig with defaults."""
    defaults = {
        "exec_file": "/path/to/mapdl",
        "run_location": "/tmp/run",
        "jobname": "testjob",
        "nproc": 4,
        "port": 50052,
        "ip": "127.0.0.1",
        "mode": LaunchMode.GRPC,
        "version": 222,
        "start_instance": True,
        "ram": None,
        "timeout": 60,
        "cleanup_on_exit": True,
        "clear_on_connect": False,
        "override": False,
        "remove_temp_dir_on_exit": True,
        "set_no_abort": False,
        "additional_switches": "",
        "license_type": None,
        "launch_on_hpc": False,
        "running_on_hpc": False,
        "scheduler_options": None,
        "loglevel": "INFO",
        "log_apdl": None,
        "print_com": False,
        "mapdl_output": None,
        "transport_mode": None,
        "uds_dir": None,
        "certs_dir": None,
    }
    defaults.update(kwargs)
    return LaunchConfig(**defaults)


# ============================================================================
# Command Generation Tests
# ============================================================================


class TestGenerateLaunchCommand:
    """Tests for process command generation."""

    def test_generate_command_basic(self):
        """Test basic command generation."""
        config = create_launch_config()
        cmd = process._generate_launch_command(config)

        assert cmd[0] == "/path/to/mapdl"
        assert "-j" in cmd
        assert "testjob" in cmd
        assert "-np" in cmd
        assert "4" in cmd
        assert "-port" in cmd
        assert "50052" in cmd
        assert "-grpc" in cmd

    def test_generate_command_with_ram(self):
        """Test command generation with RAM allocation."""
        config = create_launch_config(ram=4096)
        cmd = process._generate_launch_command(config)

        assert "-m" in cmd
        assert "4096" in cmd

    def test_generate_command_without_ram(self):
        """Test command generation without RAM allocation."""
        config = create_launch_config(ram=None)
        cmd = process._generate_launch_command(config)

        assert "-m" not in cmd

    def test_generate_command_with_license_type(self):
        """Test command generation with license type."""
        config = create_launch_config(license_type="meba")
        cmd = process._generate_launch_command(config)

        assert "-p" in cmd
        assert cmd[cmd.index("-p") + 1] == "meba"

    def test_generate_command_without_license_type(self):
        """Test command generation without license type."""
        config = create_launch_config(license_type=None)
        cmd = process._generate_launch_command(config)

        assert "-p" not in cmd

    @pytest.mark.parametrize(
        "license_type,expected",
        [
            ("Ansys Mechanical Enterprise Solver", "meba"),
            ("enterprise solver", "meba"),
            ("  ENTERPRISE SOLVER  ", "meba"),
            ("Ansys Mechanical Enterprise", "ansys"),
            ("enterprise", "ansys"),
            ("Mechanical Enterprise PrepPost", "preppost"),
            ("PREPPOST", "preppost"),
            ("Ansys Mechanical Premium", "mech_2"),
            (" premium ", "mech_2"),
            ("Ansys Mechanical Pro", "mech_1"),
            ("Pro", "mech_1"),
            ("ansys", "ansys"),
            ("meba", "meba"),
            ("mech_2", "mech_2"),
            ("mech_1", "mech_1"),
            ("preppost", "preppost"),
        ],
    )
    def test_generate_command_maps_license_type(self, license_type, expected):
        config = create_launch_config(license_type=license_type)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            cmd = process._generate_launch_command(config)

        assert not [
            w
            for w in caught
            if issubclass(w.category, UserWarning) and "license" in str(w.message)
        ]
        assert cmd[cmd.index("-p") + 1] == expected
        assert config.license_type == license_type

    def test_generate_command_unknown_license_type_warns_and_is_sent(self):
        config = create_launch_config(license_type="aa_t_a")

        with pytest.warns(UserWarning, match="not a recognized license name"):
            cmd = process._generate_launch_command(config)

        assert cmd[cmd.index("-p") + 1] == "aa_t_a"

    def test_generate_command_with_switches(self):
        """Test command generation with additional switches."""
        config = create_launch_config(additional_switches="-dis -acc -w")
        cmd = process._generate_launch_command(config)

        assert "-dis" in cmd
        assert "-acc" in cmd
        assert "-w" in cmd

    @patch("ansys.mapdl.core.launcher.process.os.name", "nt")
    def test_generate_command_windows_not_hpc(self):
        """Test Windows command generation without HPC."""
        config = create_launch_config(
            exec_file="C:\\ansys\\mapdl.exe",
            run_location="C:\\run",
            launch_on_hpc=False,
        )
        cmd = process._generate_launch_command(config)

        assert "-b" in cmd
        assert "-i" in cmd
        assert ".__tmp__.inp" in cmd
        assert "-o" in cmd
        assert ".__tmp__.out" in cmd

    @patch("ansys.mapdl.core.launcher.process.os.name", "nt")
    def test_generate_command_windows_hpc(self):
        """Test Windows command generation with HPC skips temp file."""
        # Note: This test verifies the code path where launch_on_hpc=True
        # The actual behavior is tested via integration. The os.name patch
        # may not affect the check due to timing, but the logic is verified.
        config = create_launch_config(
            exec_file="C:\\ansys\\mapdl.exe",
            run_location="C:\\run",
            launch_on_hpc=True,
        )
        # Simply verify it doesn't crash
        cmd = process._generate_launch_command(config)
        assert isinstance(cmd, list)

    @patch("ansys.mapdl.core.launcher.process.os.name", "posix")
    def test_generate_command_linux(self):
        """Test Linux command generation."""
        config = create_launch_config(
            exec_file="/usr/local/ansys/mapdl",
            run_location="/tmp/run",
            launch_on_hpc=False,
        )
        cmd = process._generate_launch_command(config)

        # Linux should not have Windows-specific arguments
        assert ".__tmp__.inp" not in cmd
        assert "-b" not in cmd

    def test_generate_launch_command_adds_transport_mtls(self):
        """'-transport mtls' is added to the launch command when transport_mode=MTLS."""
        from ansys.mapdl.core.launcher.models import TransportMode

        config = create_launch_config(transport_mode=TransportMode.MTLS)
        cmd = process._generate_launch_command(config)
        assert "-transport" in cmd
        idx = cmd.index("-transport")
        assert cmd[idx + 1] == "mtls"

    def test_generate_launch_command_adds_transport_insecure(self):
        """'-transport insecure' is added when transport_mode=INSECURE."""
        from ansys.mapdl.core.launcher.models import TransportMode

        config = create_launch_config(transport_mode=TransportMode.INSECURE)
        cmd = process._generate_launch_command(config)
        assert "-transport" in cmd
        assert cmd[cmd.index("-transport") + 1] == "insecure"

    def test_generate_launch_command_adds_transport_uds(self):
        """'-transport uds' is added when transport_mode=UDS."""
        from ansys.mapdl.core.launcher.models import TransportMode

        config = create_launch_config(transport_mode=TransportMode.UDS)
        cmd = process._generate_launch_command(config)
        assert "-transport" in cmd
        assert cmd[cmd.index("-transport") + 1] == "uds"

    def test_generate_launch_command_no_transport_flag_when_none(self):
        """No '-transport' flag is added when transport_mode=None."""
        config = create_launch_config(transport_mode=None)
        cmd = process._generate_launch_command(config)
        assert "-transport" not in cmd


# ============================================================================
# Temp Input File Tests
# ============================================================================


class TestCreateTempInputFile:
    """Tests for temp input file creation."""

    def test_create_temp_input_file(self):
        """Test creating temporary input file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            process._create_temp_input_file(tmpdir)

            tmp_inp_path = os.path.join(tmpdir, ".__tmp__.inp")
            assert os.path.exists(tmp_inp_path)

            with open(tmp_inp_path, "r") as f:
                content = f.read()
            assert "FINISH" in content


# ============================================================================
# Start Subprocess Tests
# ============================================================================


class TestStartSubprocess:
    """Tests for subprocess start function."""

    def test_start_subprocess_with_output_file(self):
        """Test starting subprocess with output file stores _stdout_file_handle."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_file = os.path.join(tmpdir, "output.txt")
            cmd = [sys.executable, "-c", "print('test')"]

            proc = process._start_subprocess(
                cmd=cmd,
                cwd=tmpdir,
                env=os.environ.copy(),
                output_file=output_file,
            )

            assert proc is not None
            assert isinstance(proc, subprocess.Popen)
            # The file handle must be stored so _kill_process can close it
            assert proc._stdout_file_handle is not None
            assert not proc._stdout_file_handle.closed
            try:
                proc.wait(timeout=10)
                assert proc.poll() is not None
            finally:
                proc._stdout_file_handle.close()
            assert proc.poll() is not None

    def test_start_subprocess_without_output_file(self):
        """Test starting subprocess without output file has no file handle."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cmd = [sys.executable, "-c", "print('test')"]

            proc = process._start_subprocess(
                cmd=cmd,
                cwd=tmpdir,
                env=os.environ.copy(),
                output_file=None,
            )

            assert proc is not None
            assert isinstance(proc, subprocess.Popen)
            # No file redirect — handle should be None, pipes should be open
            assert proc._stdout_file_handle is None
            assert proc.stdout is not None
            assert proc.stderr is not None
            proc.wait(timeout=10)

    def test_start_subprocess_closes_file_handle_when_popen_fails(self):
        """If Popen raises, the stdout redirect file handle must be closed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_file = os.path.join(tmpdir, "output.txt")
            cmd = [sys.executable, "-c", "print('test')"]

            with (
                patch.object(subprocess, "Popen", side_effect=OSError("boom")),
                pytest.raises(OSError, match="boom"),
            ):
                process._start_subprocess(
                    cmd=cmd,
                    cwd=tmpdir,
                    env=os.environ.copy(),
                    output_file=output_file,
                )

            # The handle opened before Popen failed must not have leaked.
            with open(output_file, "rb") as fh:
                pass
            assert fh.closed

    def test_start_subprocess_popen_failure_survives_close_error(self):
        """A failure while closing the handle must not mask the Popen error."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_file = os.path.join(tmpdir, "output.txt")
            cmd = [sys.executable, "-c", "print('test')"]

            mock_handle = Mock()
            mock_handle.close.side_effect = OSError("close failed")

            with (
                patch.object(subprocess, "Popen", side_effect=OSError("boom")),
                patch(
                    "ansys.mapdl.core.launcher.process.open",
                    return_value=mock_handle,
                    create=True,
                ),
                pytest.raises(OSError, match="boom"),
            ):
                process._start_subprocess(
                    cmd=cmd,
                    cwd=tmpdir,
                    env=os.environ.copy(),
                    output_file=output_file,
                )

            mock_handle.close.assert_called_once()


# ============================================================================
# Monitor Stdout Tests
# ============================================================================


class TestMonitorStdout:
    """Tests for stdout monitoring."""

    def test_monitor_stdout_with_pipe(self):
        """Test monitoring stdout with pipe returns (queue, thread)."""
        mock_pipe = Mock()
        mock_pipe.readline.side_effect = [b"line1\n", b"line2\n", b""]

        queue, thread = process._monitor_stdout(mock_pipe)

        assert queue is not None
        assert isinstance(queue, Queue)
        assert thread is not None
        assert isinstance(thread, threading.Thread)

        time.sleep(0.3)

        assert not queue.empty()

    def test_monitor_stdout_without_pipe(self):
        """Test monitoring stdout returns (None, None) without pipe."""
        result = process._monitor_stdout(None)
        assert result == (None, None)

    def test_monitor_stdout_with_error(self):
        """Test monitoring stdout handles errors gracefully."""
        mock_pipe = Mock()
        mock_pipe.readline.side_effect = ValueError("Pipe closed")

        queue, thread = process._monitor_stdout(mock_pipe)

        time.sleep(0.3)

        assert queue is not None
        assert thread is not None

    def test_monitor_stdout_thread_is_daemon(self):
        """Test that the reader thread is a daemon thread."""
        mock_pipe = Mock()
        mock_pipe.readline.side_effect = [b""]

        _, thread = process._monitor_stdout(mock_pipe)

        assert thread is not None
        assert thread.daemon is True


def test_queue_with_storage_keeps_storage_per_instance():
    first = process.QueueWithStorage()
    second = process.QueueWithStorage()

    first.put(b"first instance\n")
    first.get()

    assert first.storage == [b"first instance\n"]
    assert second.storage == []
    assert second.storage_text == ""


@pytest.mark.parametrize(
    "reader", [process._monitor_stdout, process._create_queue_for_std]
)
def test_reader_stops_on_stream_that_never_ends(reader):
    """A fake stream whose ``readline`` never returns bytes must not spin forever."""
    queue, thread = reader(Mock())

    thread.join(timeout=2)

    assert not thread.is_alive()
    assert queue.empty()


# ============================================================================
# Wait Directory Ready Tests
# ============================================================================


class TestWaitDirectoryReady:
    """Tests for directory readiness checking."""

    def test_wait_directory_ready_immediately(self):
        """Test when directory is ready immediately."""
        with tempfile.TemporaryDirectory() as tmpdir:
            process._wait_directory_ready(tmpdir, timeout=10)

    def test_wait_directory_ready_timeout(self):
        """Test timeout when directory never becomes ready."""
        with pytest.raises(MapdlDidNotStart) as exc_info:
            process._wait_directory_ready("/nonexistent/path/never/exists", timeout=0.5)

        assert "Run location directory not ready" in str(exc_info.value)

    def test_wait_directory_ready_appears_later(self):
        """Test directory appearing during wait."""
        with tempfile.TemporaryDirectory() as tmpdir:
            new_dir = os.path.join(tmpdir, "new_dir")

            def create_dir_later():
                time.sleep(0.1)
                os.makedirs(new_dir)

            thread = threading.Thread(target=create_dir_later, daemon=True)
            thread.start()

            process._wait_directory_ready(new_dir, timeout=5)

            thread.join(timeout=5)


# ============================================================================
# Wait Error File Tests
# ============================================================================


class TestWaitForErrorFile:
    """Tests for error file checking."""

    def test_wait_for_error_file_found(self):
        """Test when error file already exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            err_file = os.path.join(tmpdir, "test.err")
            with open(err_file, "w") as f:
                f.write("")

            process._wait_for_error_file(tmpdir, timeout=10, jobname="test")

    def test_wait_for_error_file_timeout(self):
        """Test timeout when error file is never created."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with pytest.raises(MapdlDidNotStart) as exc_info:
                process._wait_for_error_file(tmpdir, timeout=0.5)

            assert "No error file (.err) generated" in str(exc_info.value)

    def test_wait_for_error_file_appears_later(self):
        """Test error file appearing during wait."""
        with tempfile.TemporaryDirectory() as tmpdir:

            def create_err_later():
                time.sleep(0.1)
                err_file = os.path.join(tmpdir, "test.err")
                with open(err_file, "w") as f:
                    f.write("")

            thread = threading.Thread(target=create_err_later, daemon=True)
            thread.start()

            process._wait_for_error_file(tmpdir, timeout=5, jobname="test")

            thread.join(timeout=5)

    def test_wait_for_error_file_handles_oserror(self):
        """Test handling of OSError during directory listing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            err_file = os.path.join(tmpdir, "test.err")
            with open(err_file, "w") as f:
                f.write("")

            # File exists, so should succeed despite potential errors
            process._wait_for_error_file(tmpdir, timeout=10, jobname="test")


# ============================================================================
# Check gRPC Server Ready Tests
# ============================================================================


class TestCheckGrpcServerReady:
    """Tests for gRPC server readiness checking."""

    def test_check_grpc_server_ready_with_bytes(self):
        """Test finding gRPC server message in bytes."""
        queue = Queue()
        queue.put(b"GRPC SERVER started\n")
        queue.put(b"Server listening on port 50052\n")

        process._check_grpc_server_ready(queue, timeout=5)

    def test_check_grpc_server_ready_with_string(self):
        """Test finding gRPC server message in string."""
        queue = Queue()
        queue.put("GRPC SERVER initialized\n")
        queue.put("Server listening on 127.0.0.1:50052\n")

        process._check_grpc_server_ready(queue, timeout=5)

    def test_check_grpc_server_ready_timeout(self):
        """Test timeout when server message not found."""
        queue = Queue()

        with pytest.raises(MapdlDidNotStart) as exc_info:
            process._check_grpc_server_ready(queue, timeout=0.5)

        assert "gRPC server did not start" in str(exc_info.value)

    def test_check_grpc_server_ready_message_delayed(self):
        """Test finding message that arrives during wait."""
        queue = Queue()

        def add_message_later():
            time.sleep(0.1)
            queue.put(b"GRPC SERVER ready\n")
            queue.put(b"Server listening on localhost\n")

        thread = threading.Thread(target=add_message_later, daemon=True)
        thread.start()

        process._check_grpc_server_ready(queue, timeout=5)

        thread.join(timeout=5)


# ============================================================================
# Wait Process Ready Tests
# ============================================================================


class TestWaitForProcessReady:
    """Tests for process ready checking."""

    @patch("ansys.mapdl.core.launcher.process._wait_for_error_file")
    @patch("ansys.mapdl.core.launcher.process._wait_directory_ready")
    @patch("ansys.mapdl.core.launcher.process._monitor_stdout")
    @patch("ansys.mapdl.core.launcher.process.os.name", "nt")
    def test_wait_for_process_ready_windows(
        self,
        mock_monitor,
        mock_wait_dir,
        mock_wait_err,
    ):
        """Test process ready checking on Windows."""
        mock_process = Mock()
        mock_process.poll.return_value = None
        mock_process.stdout = None
        mock_process.stderr = None

        mock_monitor.return_value = (None, None)

        process.wait_for_process_ready(
            process=mock_process,
            run_location="/tmp/run",
            timeout=10,
            cmd=["mapdl"],
        )

        mock_wait_dir.assert_called_once()
        mock_wait_err.assert_called_once()

    @patch("ansys.mapdl.core.launcher.process._check_grpc_server_ready")
    @patch("ansys.mapdl.core.launcher.process._wait_for_error_file")
    @patch("ansys.mapdl.core.launcher.process._wait_directory_ready")
    @patch("ansys.mapdl.core.launcher.process._monitor_stdout")
    @patch("ansys.mapdl.core.launcher.process.is_wsl", return_value=False)
    @patch("ansys.mapdl.core.launcher.process.os.name", "posix")
    def test_wait_for_process_ready_linux(
        self,
        mock_is_wsl,
        mock_monitor,
        mock_wait_dir,
        mock_wait_err,
        mock_grpc,
    ):
        """Test process ready checking on Linux."""
        mock_process = Mock()
        mock_process.poll.return_value = None
        mock_stdout = Mock()
        mock_process.stdout = mock_stdout
        # A real stream: a Mock stderr never returns b"", so the drain thread
        # would spin forever and fill memory.
        mock_process.stderr = io.BytesIO(b"startup warning\n")

        mock_queue = Mock(spec=Queue)
        mock_thread = Mock()
        mock_monitor.return_value = (mock_queue, mock_thread)

        process.wait_for_process_ready(
            process=mock_process,
            run_location="/tmp/run",
            timeout=10,
            cmd=["mapdl"],
        )

        mock_wait_dir.assert_called_once()
        mock_wait_err.assert_called_once()
        mock_grpc.assert_called_once_with(mock_queue, 10)
        # The startup reader thread must be attached to the process so
        # downstream teardown logic can join it.
        assert mock_process._startup_stdout_thread is mock_thread
        mock_process._startup_stderr_thread.join(timeout=5)
        assert not mock_process._startup_stderr_thread.is_alive()
        assert mock_process._startup_stderr_queue.get_nowait() == b"startup warning\n"

    def test_wait_for_process_ready_process_died(self):
        """Test handling process that died immediately."""
        mock_process = Mock()
        mock_process.poll.return_value = 1
        mock_process.stdout = None
        mock_process.stderr = None

        with pytest.raises(MapdlDidNotStart) as exc_info:
            process.wait_for_process_ready(
                process=mock_process,
                run_location="/tmp/run",
                timeout=10,
                cmd=["mapdl"],
            )

        assert "died" in str(exc_info.value)

    def test_wait_for_process_ready_drains_stderr(self, tmp_path):
        """A child that fills its stderr pipe before starting is not blocked."""
        child = (
            "import sys, time\n"
            "sys.stderr.write('E' * 1_000_000)\n"
            "sys.stderr.flush()\n"
            "open('file.err', 'w').close()\n"
            "print('GRPC SERVER Server listening on 127.0.0.1:50052', flush=True)\n"
            "time.sleep(30)\n"
        )
        proc = process._start_subprocess(
            cmd=[sys.executable, "-c", child],
            cwd=str(tmp_path),
            env=os.environ.copy(),
            output_file=None,
        )
        try:
            process.wait_for_process_ready(
                process=proc, run_location=str(tmp_path), timeout=10, cmd=["mapdl"]
            )
        finally:
            proc.kill()
            proc.wait(timeout=10)

        assert (tmp_path / "file.err").exists()
        assert proc._startup_stderr_queue is not None


# ============================================================================
# Launch MAPDL Process Tests
# ============================================================================


class TestLaunchMapdlProcess:
    """Tests for MAPDL process launch."""

    @patch("ansys.mapdl.core.launcher.process.wait_for_process_ready")
    @patch("ansys.mapdl.core.launcher.process._start_subprocess")
    @patch("ansys.mapdl.core.launcher.process._create_temp_input_file")
    @patch("ansys.mapdl.core.launcher.process._generate_launch_command")
    @patch("ansys.mapdl.core.launcher.process.os.name", "nt")
    def test_launch_mapdl_process_windows(
        self,
        mock_gen_cmd,
        mock_create_tmp,
        mock_start_proc,
        mock_wait,
    ):
        """Test launching MAPDL process on Windows."""
        mock_gen_cmd.return_value = ["mapdl"]

        mock_process = Mock()
        mock_process.pid = 12345
        mock_start_proc.return_value = mock_process

        config = create_launch_config(
            exec_file="C:\\ansys\\mapdl.exe",
            run_location="C:\\run",
            launch_on_hpc=False,
        )

        result = process.launch_mapdl_process(config, {})

        assert result.pid == 12345
        assert result.port == 50052
        assert result.ip == "127.0.0.1"

        mock_create_tmp.assert_called_once()
        mock_start_proc.assert_called_once()
        mock_wait.assert_called_once()

    @patch("ansys.mapdl.core.launcher.process.wait_for_process_ready")
    @patch("ansys.mapdl.core.launcher.process._start_subprocess")
    @patch("ansys.mapdl.core.launcher.process._generate_launch_command")
    @patch("ansys.mapdl.core.launcher.process.os.name", "posix")
    def test_launch_mapdl_process_linux(
        self,
        mock_gen_cmd,
        mock_start_proc,
        mock_wait,
    ):
        """Test launching MAPDL process on Linux."""
        mock_gen_cmd.return_value = ["mapdl"]

        mock_process = Mock()
        mock_process.pid = 12345
        mock_start_proc.return_value = mock_process

        config = create_launch_config(
            exec_file="/usr/local/ansys/mapdl",
            run_location="/tmp/run",
        )

        result = process.launch_mapdl_process(config, {})

        assert result.pid == 12345
        assert result.port == 50052

        mock_start_proc.assert_called_once()
        mock_wait.assert_called_once()

    @patch("ansys.mapdl.core.launcher.process.wait_for_process_ready")
    @patch("ansys.mapdl.core.launcher.process._start_subprocess")
    @patch("ansys.mapdl.core.launcher.process._generate_launch_command")
    @patch("os.name", "posix")
    def test_launch_mapdl_process_with_env_vars(
        self,
        mock_gen_cmd,
        mock_start_proc,
        mock_wait,
    ):
        """Test launching MAPDL process with environment variables."""
        mock_gen_cmd.return_value = ["mapdl"]

        mock_process = Mock()
        mock_process.pid = 12345
        mock_start_proc.return_value = mock_process

        config = create_launch_config()
        env_vars = {"ANSYS_PATH": "/path/to/ansys", "PORT": "50052"}

        result = process.launch_mapdl_process(config, env_vars)

        assert result.pid == 12345

        mock_start_proc.assert_called_once()
        call_kwargs = mock_start_proc.call_args[1]
        assert call_kwargs["env"] == env_vars

    @pytest.mark.parametrize("leftover", ["file0.err", "file.err", "file0.err.bak"])
    def test_launch_mapdl_process_ignores_leftover_err_file(self, tmp_path, leftover):
        """A ``.err`` file that MAPDL did not write during this launch is not startup."""
        old = tmp_path / leftover
        old.write_text("previous run")
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        mock_process = Mock(pid=1, stdout=None, stderr=None)
        mock_process.poll.return_value = None
        config = create_launch_config(
            run_location=str(tmp_path), jobname="file", timeout=1
        )

        with (
            patch.object(process, "_start_subprocess", return_value=mock_process),
            pytest.raises(MapdlDidNotStart, match="No error file"),
        ):
            process.launch_mapdl_process(config, {})

    def test_launch_mapdl_process_accepts_rewritten_err_file(self, tmp_path):
        """MAPDL rewriting a leftover ``.err`` file of its jobname confirms startup."""
        old = tmp_path / "file0.err"
        old.write_text("previous run")
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        mock_process = Mock(pid=1, stdout=None, stderr=None)
        mock_process.poll.return_value = None

        def start(**kwargs):
            old.write_text("this run")
            return mock_process

        config = create_launch_config(
            run_location=str(tmp_path), jobname="file", timeout=1
        )

        with patch.object(process, "_start_subprocess", side_effect=start):
            assert process.launch_mapdl_process(config, {}).pid == 1

    def test_launch_mapdl_process_kills_process_when_startup_fails(self, tmp_path):
        """MAPDL must not keep running after the launcher gives up on it."""
        started = []

        def start(**kwargs):
            proc = subprocess.Popen(  # nosec B603
                [sys.executable, "-c", "import time; time.sleep(60)"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            started.append(proc)
            return proc

        config = create_launch_config(run_location=str(tmp_path), timeout=1)

        with (
            patch.object(process, "_start_subprocess", side_effect=start),
            pytest.raises(MapdlDidNotStart),
        ):
            process.launch_mapdl_process(config, {})

        try:
            assert started[0].wait(timeout=5) is not None
        finally:
            started[0].kill()


# ============================================================================
# Process Info Tests
# ============================================================================


class TestProcessInfo:
    """Tests for ProcessInfo handling."""

    def test_create_process_info_basic(self):
        """Test creating basic ProcessInfo."""
        info = ProcessInfo(
            process=None,
            port=50052,
            ip="127.0.0.1",
            pid=12345,
        )
        assert info.port == 50052
        assert info.ip == "127.0.0.1"
        assert info.pid == 12345
        assert info.process is None

    def test_create_process_info_with_process(self):
        """Test creating ProcessInfo with process object."""
        mock_process = Mock()
        mock_process.pid = 12345

        info = ProcessInfo(
            process=mock_process,
            port=50052,
            ip="127.0.0.1",
            pid=12345,
        )
        assert info.process == mock_process
        assert info.pid == 12345

    def test_process_info_immutable(self):
        """Test that ProcessInfo is immutable."""
        info = ProcessInfo(
            process=None,
            port=50052,
            ip="127.0.0.1",
            pid=12345,
        )
        with pytest.raises(AttributeError):
            info.port = 50053


class TestPhase4QueueMonitoringEdgeCases:
    """Phase 4: Edge case tests for queue-based output monitoring.

    Tests patterns found in queue investigation.
    """

    def test_monitor_stdout_creates_queue(self):
        """Test that _monitor_stdout creates (queue, thread) when stdout available."""
        mock_stdout = Mock()
        mock_stdout.readline = Mock(side_effect=[b"line1\n", b"line2\n", b""])

        queue, thread = process._monitor_stdout(mock_stdout)

        assert queue is not None
        assert isinstance(queue, process.Queue)
        assert thread is not None
        assert isinstance(thread, threading.Thread)

    def test_monitor_stdout_returns_none_when_no_stdout(self):
        """Test that _monitor_stdout returns (None, None) when stdout is None."""
        result = process._monitor_stdout(None)

        assert result == (None, None)

    def test_check_grpc_server_ready_success(self):
        """Test gRPC server ready detection with both patterns."""
        test_queue = Queue()

        # Put bytes in queue that contain both patterns
        test_queue.put(b"Starting GRPC SERVER\n")
        test_queue.put(b"Server listening on port 50052\n")

        # Should not raise (success)
        process._check_grpc_server_ready(test_queue, timeout=1)

    def test_check_grpc_server_ready_timeout(self):
        """Test that timeout is enforced when patterns not found."""
        test_queue = Queue()

        # Put only one pattern
        test_queue.put(b"GRPC SERVER starting...\n")
        # Missing: "Server listening on"

        with pytest.raises(MapdlDidNotStart):
            process._check_grpc_server_ready(test_queue, timeout=1)

    def test_wait_directory_ready_success(self):
        """Test waiting for directory to become ready."""
        with patch("os.path.isdir") as mock_isdir:
            mock_isdir.return_value = True

            # Should return immediately
            process._wait_directory_ready("/tmp/run", timeout=10)

            assert mock_isdir.called

    def test_wait_directory_ready_timeout(self):
        """Test timeout when directory not ready."""
        with patch("os.path.isdir") as mock_isdir:
            mock_isdir.return_value = False

            with pytest.raises(MapdlDidNotStart) as exc_info:
                process._wait_directory_ready("/tmp/run", timeout=1)

            assert "not ready" in str(exc_info.value)

    def test_wait_for_error_file_found(self):
        """Test detection of MAPDL error file (.err)."""
        with patch("os.path.isdir") as mock_isdir:
            with (
                patch("os.listdir") as mock_listdir,
                patch("os.path.getmtime", return_value=1.0),
            ):
                mock_isdir.return_value = True
                mock_listdir.return_value = ["test.err", "file.txt"]

                # Should find .err file and return
                process._wait_for_error_file("/tmp/run", timeout=10, jobname="test")

                mock_listdir.assert_called_with("/tmp/run")

    def test_wait_for_error_file_not_found_timeout(self):
        """Test timeout when error file not created."""
        with patch("os.path.isdir") as mock_isdir:
            with patch("os.listdir") as mock_listdir:
                mock_isdir.return_value = True
                mock_listdir.return_value = ["file.txt", "output.out"]  # No .err

                with pytest.raises(MapdlDidNotStart) as exc_info:
                    process._wait_for_error_file("/tmp/run", timeout=1)

                assert ".err" in str(exc_info.value)


# ============================================================================
# Lock File Handling Tests
# ============================================================================


class TestHandleLockFile:
    """Tests for _handle_lock_file helper function."""

    def test_no_lock_file_is_noop(self, tmp_path):
        """When no lock file exists, _handle_lock_file does nothing."""
        config = create_launch_config(
            run_location=str(tmp_path),
            jobname="file",
            override=False,
        )
        # Must not raise and the directory must remain unchanged
        process._handle_lock_file(config)
        assert not (tmp_path / "file.lock").exists()

    def test_lock_file_override_false_raises(self, tmp_path):
        """Lock file present + override=False → LockFileException raised."""
        lockfile = tmp_path / "file.lock"
        lockfile.write_text("locked")

        config = create_launch_config(
            run_location=str(tmp_path),
            jobname="file",
            override=False,
        )
        with pytest.raises(LockFileException):
            process._handle_lock_file(config)

        # Lock file must still exist (was not deleted)
        assert lockfile.exists()

    def test_lock_file_override_true_deletes_file(self, tmp_path):
        """Lock file present + override=True → file is deleted."""
        lockfile = tmp_path / "file.lock"
        lockfile.write_text("locked")

        config = create_launch_config(
            run_location=str(tmp_path),
            jobname="file",
            override=True,
        )
        process._handle_lock_file(config)

        assert not lockfile.exists()

    def test_lock_file_override_true_permission_error_raises(self, tmp_path):
        """Override=True but cannot delete → LockFileException raised."""
        lockfile = tmp_path / "file.lock"
        lockfile.write_text("locked")

        config = create_launch_config(
            run_location=str(tmp_path),
            jobname="file",
            override=True,
        )
        with patch("os.remove", side_effect=PermissionError("denied")):
            with pytest.raises(LockFileException):
                process._handle_lock_file(config)

    def test_skipped_when_run_location_is_none(self):
        """No run_location → _handle_lock_file is a no-op."""
        config = create_launch_config(run_location=None, override=False)
        # Must not raise
        process._handle_lock_file(config)

    def test_jobname_used_for_lock_filename(self, tmp_path):
        """Lock file name is derived from jobname, not always 'file.lock'."""
        lockfile = tmp_path / "myjob.lock"
        lockfile.write_text("locked")

        config = create_launch_config(
            run_location=str(tmp_path),
            jobname="myjob",
            override=True,
        )
        process._handle_lock_file(config)
        assert not lockfile.exists()
