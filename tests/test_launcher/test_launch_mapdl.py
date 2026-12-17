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

"""Unit tests for launch_mapdl function in launcher.__init__ module."""

import os
import socket
import sys
import time
from unittest.mock import Mock, patch

import pytest

from ansys.mapdl.core.errors import (
    IncorrectMPIConfigurationError,
    LicenseServerConnectionError,
    MapdlConnectionError,
    MapdlDidNotStart,
    NotAvailableLicenses,
)
from ansys.mapdl.core.launcher import (
    ConfigurationError,
    LaunchConfig,
    LaunchError,
    LaunchMode,
    launch_mapdl,
)
from ansys.mapdl.core.launcher.models import (
    EnvironmentConfig,
    ProcessInfo,
    TransportMode,
    ValidationResult,
)

try:
    from conftest import QUICK_LAUNCH_SWITCHES, requires
except ImportError:
    from tests.conftest import QUICK_LAUNCH_SWITCHES, requires

# ============================================================================
# Launch MAPDL Orchestration Tests
# ============================================================================


TIMEOUT = 60
SPECIFIC_CAUSES = (
    NotAvailableLicenses,
    IncorrectMPIConfigurationError,
    LicenseServerConnectionError,
)


def _test_config(**overrides):
    """Create a test LaunchConfig."""
    defaults = {
        "exec_file": "/path/to/mapdl",
        "run_location": "/tmp",
        "jobname": "file",
        "nproc": 4,
        "port": 50052,
        "ip": "127.0.0.1",
        "mode": LaunchMode.GRPC,
        "version": 222,
        "start_instance": True,
        "ram": 4096,
        "timeout": 45,
        "cleanup_on_exit": True,
        "clear_on_connect": True,
        "override": False,
        "remove_temp_dir_on_exit": False,
        "set_no_abort": True,
        "additional_switches": "",
        "license_type": None,
        "launch_on_hpc": False,
        "running_on_hpc": False,
        "scheduler_options": None,
        "loglevel": "ERROR",
        "log_apdl": None,
        "print_com": False,
        "mapdl_output": None,
        "transport_mode": None,
        "uds_dir": None,
        "certs_dir": None,
    }
    defaults.update(overrides)
    return LaunchConfig(**defaults)


class TestLaunchMapdlOrchestration:
    """Tests for main launch_mapdl orchestration."""

    _create_test_config = staticmethod(_test_config)

    def test_launch_mapdl_connection_only(self):
        """Test launch_mapdl with start_instance=False."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.connect_to_existing") as mock_connect,
        ):
            mock_config.return_value = self._create_test_config(start_instance=False)
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_connect.return_value = Mock()

            client = launch_mapdl(
                exec_file="/path/to/mapdl",
                start_instance=False,
                ip="127.0.0.1",
                port=50052,
            )
            assert client is not None

    def test_launch_mapdl_grpc_mode(self):
        """Test launch_mapdl with gRPC mode."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.connect_to_existing") as mock_connect,
        ):
            mock_config.return_value = self._create_test_config(
                mode=LaunchMode.GRPC,
                start_instance=False,
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_connect.return_value = Mock()

            client = launch_mapdl(
                exec_file="/path/to/mapdl",
                mode="grpc",
                start_instance=False,
            )
            assert client is not None

    def test_launch_mapdl_console_mode(self):
        """Test launch_mapdl with console mode."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_console_client") as mock_console,
            patch("os.name", "posix"),
        ):
            mock_config.return_value = self._create_test_config(
                mode=LaunchMode.CONSOLE,
                start_instance=True,
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(
                variables={},
            )
            mock_process.return_value = ProcessInfo(
                process=Mock(),
                ip="123.45.67.89",
                pid=12345,
                port=50052,
            )
            mock_console.return_value = Mock()

            launch_mapdl(
                exec_file="/path/to/mapdl",
                mode="console",
            )

    def test_launch_mapdl_hpc_mode(self):
        """Test launch_mapdl with HPC mode."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher.detect_slurm_environment") as mock_detect,
            patch("ansys.mapdl.core.launcher._launch_on_hpc_fn") as mock_hpc,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("os.name", "posix"),
            patch("os.access", Mock(return_value=True)),
        ):
            mock_config.return_value = self._create_test_config(launch_on_hpc=True)
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(
                variables={},
            )
            mock_detect.return_value = False
            mock_hpc.return_value = ProcessInfo(
                process=Mock,
                ip="123.45.67.89",
                pid=54321,
                port=50052,
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(
                exec_file="/path/to/mapdl",
                launch_on_hpc=True,
            )

    def test_launch_mapdl_config_error(self):
        """Test launch_mapdl handles configuration errors."""
        with patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config:
            mock_config.side_effect = ConfigurationError("Invalid config")

            with pytest.raises((LaunchError, ConfigurationError)):
                launch_mapdl(exec_file="/path/to/mapdl")

    def test_launch_mapdl_validation_error(self):
        """Test launch_mapdl handles validation errors."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
        ):
            mock_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=False,
                errors=["Invalid nproc"],
                warnings=[],
            )

            with pytest.raises((LaunchError, ConfigurationError)):
                launch_mapdl(exec_file="/path/to/mapdl")

    def test_launch_mapdl_env_preparation(self):
        """Test launch_mapdl prepares environment."""
        with (
            patch("os.path.isfile", return_value=True),
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
        ):
            mock_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(
                variables={"TEST_VAR": "test_value"},
            )
            mock_process.return_value = ProcessInfo(
                process=Mock,
                ip="123.45.67.89",
                pid=99999,
                port=50052,
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")
            # Verify environment preparation was called
            mock_env.assert_called_once()

    def test_successful_connect_stops_the_license_checker(self):
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config",
                return_value=self._create_test_config(license_server_check=True),
            ),
            patch(
                "ansys.mapdl.core.launcher.validate_config",
                return_value=ValidationResult(valid=True, errors=[], warnings=[]),
            ),
            patch(
                "ansys.mapdl.core.launcher.prepare_environment",
                return_value=EnvironmentConfig(variables={}),
            ),
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process",
                return_value=ProcessInfo(process=Mock(), ip="127.0.0.1", port=50052),
            ),
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker,
        ):
            assert launch_mapdl() is mock_grpc.return_value

        assert mock_checker.return_value.stop is True
        mock_checker.return_value.check.assert_not_called()


# ============================================================================
# UDS Environment Variable Tests
# ============================================================================


class TestUdsEnvVarInjection:
    """Tests for the ANSYS_MAPDL_UDS_PATH injection in _launch_mapdl_common."""

    def _create_uds_config(
        self, transport_mode=TransportMode.UDS, uds_dir="/tmp/.conn"
    ):
        """Create a LaunchConfig with UDS transport defaults."""
        return LaunchConfig(
            exec_file="/path/to/mapdl",
            run_location="/tmp",
            jobname="file",
            nproc=2,
            port=50052,
            ip="127.0.0.1",
            mode=LaunchMode.GRPC,
            version=222,
            start_instance=True,
            ram=None,
            timeout=45,
            cleanup_on_exit=True,
            clear_on_connect=True,
            override=False,
            remove_temp_dir_on_exit=False,
            set_no_abort=True,
            additional_switches="",
            license_type=None,
            launch_on_hpc=False,
            running_on_hpc=False,
            scheduler_options=None,
            loglevel="ERROR",
            log_apdl=None,
            print_com=False,
            mapdl_output=None,
            transport_mode=transport_mode,
            uds_dir=uds_dir,
            certs_dir=None,
        )

    def test_uds_env_var_set_on_linux_with_uds_dir(self, tmp_path):
        """ANSYS_MAPDL_UDS_PATH is injected when platform=Linux, transport=UDS, uds_dir set."""
        uds_dir = str(tmp_path / ".conn")
        env_vars = {}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
        ):
            mock_platform.system.return_value = "Linux"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.UDS, uds_dir=uds_dir
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        assert "ANSYS_MAPDL_UDS_PATH" in env_vars
        assert env_vars["ANSYS_MAPDL_UDS_PATH"] == uds_dir

    def test_uds_env_var_not_set_on_non_linux(self, tmp_path):
        """ANSYS_MAPDL_UDS_PATH is NOT injected when platform is not Linux."""
        uds_dir = str(tmp_path / ".conn")
        env_vars = {}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
        ):
            mock_platform.system.return_value = "Darwin"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.UDS, uds_dir=uds_dir
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        assert "ANSYS_MAPDL_UDS_PATH" not in env_vars

    def test_uds_env_var_not_set_for_non_uds_transport(self, tmp_path):
        """ANSYS_MAPDL_UDS_PATH is NOT injected when transport mode is not UDS."""
        uds_dir = str(tmp_path / ".conn")
        env_vars = {}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
        ):
            mock_platform.system.return_value = "Linux"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.INSECURE, uds_dir=uds_dir
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        assert "ANSYS_MAPDL_UDS_PATH" not in env_vars

    def test_uds_env_var_not_set_when_uds_dir_is_none(self):
        """ANSYS_MAPDL_UDS_PATH is NOT injected when uds_dir is None."""
        env_vars = {}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
        ):
            mock_platform.system.return_value = "Linux"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.UDS, uds_dir=None
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        assert "ANSYS_MAPDL_UDS_PATH" not in env_vars

    def test_uds_env_var_does_not_overwrite_existing(self, tmp_path):
        """setdefault ensures ANSYS_MAPDL_UDS_PATH is not overwritten if already set."""
        uds_dir = str(tmp_path / ".conn")
        existing_value = "/custom/uds/path"
        env_vars = {"ANSYS_MAPDL_UDS_PATH": existing_value}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
        ):
            mock_platform.system.return_value = "Linux"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.UDS, uds_dir=uds_dir
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        # setdefault must not overwrite an already-set value
        assert env_vars["ANSYS_MAPDL_UDS_PATH"] == existing_value

    def test_uds_makedirs_called_on_linux_uds(self, tmp_path):
        """os.makedirs is called to create uds_dir on Linux UDS launch."""
        uds_dir = str(tmp_path / "new_conn_dir")
        env_vars = {}

        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_env,
            patch("ansys.mapdl.core.launcher._launch_mapdl_process") as mock_process,
            patch("ansys.mapdl.core.launcher.create_grpc_client") as mock_grpc,
            patch("ansys.mapdl.core.launcher.platform") as mock_platform,
            patch("ansys.mapdl.core.launcher.os.makedirs") as mock_makedirs,
        ):
            mock_platform.system.return_value = "Linux"
            mock_config.return_value = self._create_uds_config(
                transport_mode=TransportMode.UDS, uds_dir=uds_dir
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_env.return_value = EnvironmentConfig(variables=env_vars)
            mock_process.return_value = ProcessInfo(
                process=Mock(), ip="127.0.0.1", pid=12345, port=50052
            )
            mock_grpc.return_value = Mock()

            launch_mapdl(exec_file="/path/to/mapdl")

        mock_makedirs.assert_called_once_with(uds_dir, exist_ok=True)


class TestClientCreationFailure:
    """A MAPDL process that dies before the client connects is named."""

    def _launch(self, tmp_path, script, connect, **config_overrides):
        config = _test_config(
            run_location=str(tmp_path), timeout=TIMEOUT, **config_overrides
        )
        with (
            patch("ansys.mapdl.core.launcher.resolve_launch_config") as mock_resolve,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher.process._generate_launch_command",
                return_value=[sys.executable, "-c", script],
            ),
            patch("ansys.mapdl.core.launcher.process.is_wsl", return_value=True),
            patch("ansys.mapdl.core.launcher.create_grpc_client", side_effect=connect),
        ):
            mock_resolve.return_value = config
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = EnvironmentConfig(variables=dict(os.environ))
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl(exec_file="/path/to/mapdl")
        return exc_info.value

    def test_license_failure_after_startup_is_named(self, tmp_path):
        script = (
            "import sys, time; "
            "open('file0.err', 'w').write('err file line'); "
            "open('.__tmp__.out', 'w').write("
            "' *** ERROR - ANSYS license not available.\\n' + 'statistics\\n' * 60 "
            "+ 'END STATISTICS\\n'); "
            "time.sleep(0.5); sys.exit(7)"
        )

        def connect(config, process_info):
            process_info.process.wait(timeout=10)
            raise MapdlConnectionError("The MAPDL process has died PID: 1.")

        error = self._launch(tmp_path, script, connect)

        assert isinstance(error.__cause__, NotAvailableLicenses)
        message = str(error)
        assert message.startswith("Failed to create MAPDL client")
        assert "The MAPDL process has died PID: 1." in message
        assert "exit code 7" in message
        assert "END STATISTICS" in message
        assert "err file line" in message
        assert "license is not available" in message

    def test_mapdl_output_file_tail_is_reported(self, tmp_path):
        output_file = tmp_path / "mapdl_output.txt"
        script = (
            "import sys, time; open('file.err', 'w').close(); "
            "print('mapdl said goodbye', flush=True); time.sleep(0.5); sys.exit(2)"
        )

        def connect(config, process_info):
            process_info.process.wait(timeout=10)
            raise MapdlConnectionError("died")

        error = self._launch(tmp_path, script, connect, mapdl_output=str(output_file))

        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)
        assert "exit code 2" in str(error)
        assert "mapdl said goodbye" in str(error)

    def test_unreachable_license_server_is_added_to_the_error(self, tmp_path):
        script = (
            "import sys, time; open('file.err', 'w').close(); "
            "time.sleep(0.5); sys.exit(2)"
        )

        def connect(config, process_info):
            process_info.process.wait(timeout=10)
            raise MapdlConnectionError("died")

        with patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker:
            mock_checker.return_value.check.side_effect = LicenseServerConnectionError(
                "license server 1055@nowhere unreachable"
            )
            error = self._launch(tmp_path, script, connect, license_server_check=True)

        mock_checker.assert_called_once_with(timeout=TIMEOUT)
        mock_checker.return_value.start.assert_called_once_with()
        mock_checker.return_value.wait.assert_called_once_with(timeout=5)
        assert mock_checker.return_value.stop is True
        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)
        message = str(error)
        assert message.startswith("Failed to create MAPDL client: died")
        assert "exit code 2" in message
        assert "license server 1055@nowhere unreachable" in message

    def test_alive_process_keeps_connection_error(self, tmp_path):
        script = "import time; open('file.err', 'w').close(); time.sleep(30)"
        original = MapdlConnectionError("cannot connect")

        launched = []

        def connect(config, process_info):
            launched.append(process_info.process)
            raise original

        try:
            error = self._launch(tmp_path, script, connect)
        finally:
            for process in launched:
                process.kill()
                process.wait()

        assert error.__cause__ is original
        assert str(error) == "Failed to create MAPDL client: cannot connect"

    def test_hpc_launch_keeps_connection_error(self):
        config = _test_config(launch_on_hpc=True)
        original = MapdlConnectionError("cannot connect")
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config", return_value=config
            ),
            patch(
                "ansys.mapdl.core.launcher.validate_config",
                return_value=ValidationResult(valid=True, errors=[], warnings=[]),
            ),
            patch(
                "ansys.mapdl.core.launcher.prepare_environment",
                return_value=EnvironmentConfig(variables={}),
            ),
            patch(
                "ansys.mapdl.core.launcher.detect_slurm_environment",
                return_value=False,
            ),
            patch(
                "ansys.mapdl.core.launcher._launch_on_hpc_fn",
                return_value=ProcessInfo(process=None, ip="10.0.0.1", port=50052),
            ),
            patch("ansys.mapdl.core.launcher.create_grpc_client", side_effect=original),
            pytest.raises(LaunchError) as exc_info,
        ):
            launch_mapdl(exec_file="/path/to/mapdl", launch_on_hpc=True)

        assert exc_info.value.__cause__ is original

    def test_real_client_stops_waiting_when_process_dies(self, tmp_path):
        from ansys.mapdl.core.launcher.connection import create_grpc_client

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        script = (
            "import sys, time; open('file.err', 'w').close(); "
            "open('.__tmp__.out', 'w').write(' *** ERROR - ANSYS license not available.'); "
            "time.sleep(1); sys.exit(7)"
        )

        start = time.time()
        error = self._launch(tmp_path, script, create_grpc_client, port=port)

        assert time.time() - start < TIMEOUT / 2
        assert isinstance(error.__cause__, NotAvailableLicenses)
        assert "exit code 7" in str(error)


# ============================================================================
# Integration Tests (require a live MAPDL instance)
# ============================================================================


@requires("local")
@requires("linux")
@requires("grpc")
def test_launch_uds_transport(monkeypatch, free_port):
    """Test that MAPDL defaults to UDS transport when launched locally on Linux.

    UDS (Unix Domain Sockets) is the default gRPC transport for local Linux
    connections. This test verifies that ``launch_mapdl`` produces an instance
    whose ``transport_mode`` is ``"uds"`` when no explicit transport is requested
    and no related environment variables override the default.
    """
    monkeypatch.delenv("PYMAPDL_GRPC_TRANSPORT", raising=False)
    monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)

    mapdl_ = None
    try:
        mapdl_ = launch_mapdl(
            additional_switches=QUICK_LAUNCH_SWITCHES,
            port=free_port,
        )
        assert mapdl_.transport_mode == "uds"

    finally:
        if mapdl_ is not None:
            mapdl_.exit(force=True)
