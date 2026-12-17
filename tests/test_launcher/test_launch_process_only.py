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

"""Unit tests for launch_mapdl_process function in launcher module."""

import os
import sys
import time
from unittest.mock import Mock, patch

import pytest

from ansys.mapdl.core.errors import (
    IncorrectMPIConfigurationError,
    LicenseServerConnectionError,
    MapdlDidNotStart,
    NotAvailableLicenses,
)
from ansys.mapdl.core.launcher import (
    ConfigurationError,
    LaunchError,
    LaunchMode,
    launch_mapdl_process,
)
from ansys.mapdl.core.launcher.models import (
    EnvironmentConfig,
    ProcessInfo,
    ValidationResult,
)

# ============================================================================
# launch_mapdl_process Tests
# ============================================================================


TIMEOUT = 60
SPECIFIC_CAUSES = (
    NotAvailableLicenses,
    IncorrectMPIConfigurationError,
    LicenseServerConnectionError,
)


def _test_config(**overrides):
    """Create a test LaunchConfig."""
    from ansys.mapdl.core.launcher.models import LaunchConfig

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
        "env_vars": {},
    }
    defaults.update(overrides)
    return LaunchConfig(**defaults)


def _test_env_config():
    """Create a test EnvironmentConfig."""
    return EnvironmentConfig(variables={"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/lib"})


def _test_process_info(**overrides):
    """Create a test ProcessInfo."""
    defaults = {
        "process": Mock(),
        "port": 50052,
        "ip": "127.0.0.1",
        "pid": 12345,
    }
    defaults.update(overrides)
    return ProcessInfo(**defaults)


class TestLaunchMapdlProcessOnly:
    """Tests for launch_mapdl_process function."""

    _create_test_config = staticmethod(_test_config)
    _create_test_env_config = staticmethod(_test_env_config)
    _create_test_process_info = staticmethod(_test_process_info)

    def test_process_only_returns_tuple(self):
        """Test that launch_mapdl_process returns (ip, port, pid) tuple."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call function
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                nproc=4,
                port=50052,
            )

            # Verify result is a tuple
            assert isinstance(result, tuple)
            assert len(result) == 3
            assert result == ("127.0.0.1", 50052, 12345)

    def test_process_only_with_no_pid(self):
        """Test launch_mapdl_process when process has no PID (HPC case)."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks - no PID for HPC
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info(pid=None)

            # Call function
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                nproc=4,
            )

            # Verify result includes None PID
            assert result == ("127.0.0.1", 50052, None)

    def test_process_only_raises_error_if_not_starting_instance(self):
        """Test that launch_mapdl_process raises error if start_instance=False."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
        ):
            # Setup mocks - start_instance=False
            mock_resolve_config.return_value = self._create_test_config(
                start_instance=False
            )

            # Call function - should raise LaunchError
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl_process(
                    exec_file="/path/to/mapdl",
                    start_instance=False,
                    ip="127.0.0.1",
                    port=50052,
                )

            assert "start_instance=True" in str(exc_info.value)

    def test_process_only_configuration_error_handling(self):
        """Test that configuration errors are properly handled."""
        with patch(
            "ansys.mapdl.core.launcher.resolve_launch_config"
        ) as mock_resolve_config:
            # Setup mocks - raise ConfigurationError
            mock_resolve_config.side_effect = ConfigurationError("Invalid config")

            # Call function - should raise LaunchError
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl_process(
                    exec_file="/path/to/mapdl",
                )

            assert "Invalid launch configuration" in str(exc_info.value)

    def test_process_only_validation_error_handling(self):
        """Test that validation errors are properly handled."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
        ):
            # Setup mocks - validation failure
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=False,
                errors=["Missing exec_file", "Invalid port"],
                warnings=[],
            )

            # Call function - should raise LaunchError
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl_process(
                    exec_file="/path/to/mapdl",
                )

            error_msg = str(exc_info.value)
            assert "Configuration validation failed" in error_msg
            assert "Missing exec_file" in error_msg
            assert "Invalid port" in error_msg

    def test_process_only_environment_prep_error_handling(self):
        """Test that environment preparation errors are properly handled."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
        ):
            # Setup mocks - environment prep failure
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.side_effect = RuntimeError("Failed to prepare environment")

            # Call function - should raise LaunchError
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl_process(
                    exec_file="/path/to/mapdl",
                )

            assert "Failed to prepare environment" in str(exc_info.value)

    def test_process_only_launch_process_error_handling(self):
        """Test that process launch errors are properly handled."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks - process launch failure
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.side_effect = RuntimeError("Failed to start MAPDL")

            # Call function - should raise LaunchError
            with pytest.raises(LaunchError) as exc_info:
                launch_mapdl_process(
                    exec_file="/path/to/mapdl",
                )

            assert "Failed to launch MAPDL" in str(exc_info.value)

    def test_process_only_with_additional_switches(self):
        """Test launch_mapdl_process with additional switches."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config(
                additional_switches="aa_r"
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call function
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                additional_switches="aa_r",
            )

            # Verify resolve_launch_config was called with correct args
            mock_resolve_config.assert_called_once()
            call_kwargs = mock_resolve_config.call_args[1]
            assert call_kwargs["additional_switches"] == "aa_r"

            # Verify result
            assert result == ("127.0.0.1", 50052, 12345)

    def test_process_only_with_custom_port(self):
        """Test launch_mapdl_process with custom port."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks with custom port
            mock_resolve_config.return_value = self._create_test_config(port=50053)
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info(
                port=50053
            )

            # Call function
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                port=50053,
            )

            # Verify result
            assert result[1] == 50053

    def test_process_only_with_env_vars(self):
        """Test launch_mapdl_process with environment variables."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call function with environment variables
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                add_env_vars={"MY_VAR": "value1"},
                replace_env_vars={"REPLACE_VAR": "value2"},
            )

            # Verify resolve_launch_config was called with add_env_vars and replace_env_vars
            call_kwargs = mock_resolve_config.call_args[1]
            assert call_kwargs.get("add_env_vars") == {"MY_VAR": "value1"}
            assert call_kwargs.get("replace_env_vars") == {"REPLACE_VAR": "value2"}

            # Verify result
            assert result == ("127.0.0.1", 50052, 12345)

    def test_process_only_with_license_type(self):
        """Test launch_mapdl_process with license type."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config(
                license_type="ansys"
            )
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call function
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                license_type="ansys",
            )

            # Verify resolve_launch_config was called with correct license type
            call_kwargs = mock_resolve_config.call_args[1]
            assert call_kwargs["license_type"] == "ansys"

            # Verify result
            assert result == ("127.0.0.1", 50052, 12345)

    def test_process_only_ignores_kwargs(self):
        """Test that launch_mapdl_process ignores unknown kwargs."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call function with unknown kwargs
            result = launch_mapdl_process(
                exec_file="/path/to/mapdl",
                unknown_param="should_be_ignored",
                another_unknown=42,
            )

            # Verify result is still correct
            assert result == ("127.0.0.1", 50052, 12345)

    def test_process_only_all_parameters_passed_through(self):
        """Test that all documented parameters are passed to resolve_launch_config."""
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config"
            ) as mock_resolve_config,
            patch("ansys.mapdl.core.launcher.validate_config") as mock_validate,
            patch("ansys.mapdl.core.launcher.prepare_environment") as mock_prep_env,
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process"
            ) as mock_launch_process,
        ):
            # Setup mocks
            mock_resolve_config.return_value = self._create_test_config()
            mock_validate.return_value = ValidationResult(
                valid=True, errors=[], warnings=[]
            )
            mock_prep_env.return_value = self._create_test_env_config()
            mock_launch_process.return_value = self._create_test_process_info()

            # Call with various parameters
            launch_mapdl_process(
                exec_file="/path/to/mapdl",
                run_location="/tmp/mapdl",
                jobname="myjob",
                nproc=8,
                port=50053,
                ram=8192,
                timeout=60,
                override=True,
                version=231,
                license_type="enterprise",
            )

            # Verify resolve_launch_config was called with all parameters
            call_kwargs = mock_resolve_config.call_args[1]
            assert call_kwargs["exec_file"] == "/path/to/mapdl"
            assert call_kwargs["run_location"] == "/tmp/mapdl"
            assert call_kwargs["jobname"] == "myjob"
            assert call_kwargs["nproc"] == 8
            assert call_kwargs["port"] == 50053
            assert call_kwargs["ram"] == 8192
            assert call_kwargs["timeout"] == 60
            assert call_kwargs["override"] is True
            assert call_kwargs["version"] == 231
            assert call_kwargs["license_type"] == "enterprise"


def _failed_launch(run_location, cmd, **config_overrides):
    """Launch ``cmd`` as MAPDL, expect a ``LaunchError`` and return it with the elapsed time."""
    config = _test_config(
        run_location=str(run_location), timeout=TIMEOUT, **config_overrides
    )
    with (
        patch("ansys.mapdl.core.launcher.resolve_launch_config", return_value=config),
        patch(
            "ansys.mapdl.core.launcher.validate_config",
            return_value=ValidationResult(valid=True, errors=[], warnings=[]),
        ),
        patch(
            "ansys.mapdl.core.launcher.prepare_environment",
            return_value=EnvironmentConfig(variables=dict(os.environ)),
        ),
        patch(
            "ansys.mapdl.core.launcher.process._generate_launch_command",
            return_value=cmd,
        ),
    ):
        start = time.time()
        with pytest.raises(LaunchError) as exc_info:
            launch_mapdl_process(exec_file="/path/to/mapdl")
    return exc_info.value, time.time() - start


class TestStartupFailure:
    """A MAPDL process that exits during startup fails the launch at once."""

    script = (
        "import sys; "
        "print('mapdl stdout line'); "
        "print('mapdl stderr line', file=sys.stderr); "
        "sys.exit(3)"
    )

    def test_early_exit_reports_mapdl_output(self, tmp_path):
        cmd = [sys.executable, "-c", self.script]

        error, elapsed = _failed_launch(tmp_path, cmd)

        assert isinstance(error, MapdlDidNotStart)
        assert isinstance(error, RuntimeError)
        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)
        message = str(error)
        assert message.startswith("Failed to launch MAPDL")
        assert " ".join(cmd) in message
        assert str(tmp_path) in message
        assert "exit code 3" in message
        assert "mapdl stdout line" in message
        assert "mapdl stderr line" in message
        assert elapsed < TIMEOUT / 2

    def test_early_exit_with_mapdl_output_names_the_file(self, tmp_path):
        output_file = tmp_path / "mapdl_output.txt"

        error, elapsed = _failed_launch(
            tmp_path,
            [sys.executable, "-c", self.script],
            mapdl_output=str(output_file),
        )

        message = str(error)
        assert str(output_file) in message
        assert "exit code 3" in message
        assert elapsed < TIMEOUT / 2

    def test_early_exit_detected_while_waiting_for_grpc_banner(self, tmp_path):
        script = (
            "import sys, time; open('file.err', 'w').close(); time.sleep(0.5); "
            "print('mapdl stdout line'); sys.exit(4)"
        )

        with (
            patch("ansys.mapdl.core.launcher.process.os.name", "posix"),
            patch("ansys.mapdl.core.launcher.process.is_wsl", return_value=False),
        ):
            error, elapsed = _failed_launch(tmp_path, [sys.executable, "-c", script])

        message = str(error)
        assert "exit code 4" in message
        assert "mapdl stdout line" in message
        assert elapsed < TIMEOUT / 2

    @pytest.mark.parametrize(
        "line, stream, cause, hint",
        [
            (
                "*** ERROR - ANSYS license not available.",
                "sys.stdout",
                NotAvailableLicenses,
                "license is not available",
            ),
            (
                "mpirun: command not found",
                "sys.stderr",
                IncorrectMPIConfigurationError,
                "'mpirun' command was not found",
            ),
        ],
    )
    def test_early_exit_names_license_and_mpi_failures(
        self, tmp_path, line, stream, cause, hint
    ):
        script = f"import sys; print({line!r}, file={stream}); sys.exit(1)"

        error, elapsed = _failed_launch(tmp_path, [sys.executable, "-c", script])

        assert isinstance(error.__cause__, cause)
        message = str(error)
        assert message.startswith("Failed to launch MAPDL")
        assert hint in message
        assert line in message
        assert "exit code 1" in message
        assert elapsed < TIMEOUT / 2


class TestLicenseServerCheck:
    """``license_server_check=True`` reports the license server on a failed launch."""

    cmd = [sys.executable, "-c", TestStartupFailure.script]

    def _failed_launch(self, tmp_path, check_effect, **config_overrides):
        with patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker:
            mock_checker.return_value.check.side_effect = check_effect
            error, _ = _failed_launch(tmp_path, self.cmd, **config_overrides)
        return error, mock_checker

    def test_default_never_creates_the_checker(self, tmp_path):
        error, mock_checker = self._failed_launch(tmp_path, None)

        mock_checker.assert_not_called()
        assert "exit code 3" in str(error)

    def test_unreachable_server_is_added_to_the_launch_error(self, tmp_path):
        error, mock_checker = self._failed_launch(
            tmp_path,
            LicenseServerConnectionError("license server 1055@nowhere unreachable"),
            license_server_check=True,
        )

        mock_checker.assert_called_once_with(timeout=TIMEOUT)
        mock_checker.return_value.start.assert_called_once_with()
        mock_checker.return_value.wait.assert_called_once_with(timeout=5)
        assert mock_checker.return_value.stop is True
        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)
        message = str(error)
        assert message.startswith("Failed to launch MAPDL")
        assert "exit code 3" in message
        assert "license server 1055@nowhere unreachable" in message

    def test_checker_crash_keeps_the_launch_error(self, tmp_path):
        baseline, _ = self._failed_launch(tmp_path, None)

        error, mock_checker = self._failed_launch(
            tmp_path, RuntimeError("checker exploded"), license_server_check=True
        )

        mock_checker.return_value.check.assert_called_once_with()
        assert str(error) == str(baseline)
        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)

    @pytest.mark.parametrize("broken", ["__init__", "start"])
    def test_checker_that_cannot_start_keeps_the_launch_error(self, tmp_path, broken):
        baseline, _ = self._failed_launch(tmp_path, None)

        with patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker:
            if broken == "__init__":
                mock_checker.side_effect = RuntimeError("no checker")
            else:
                mock_checker.return_value.start.side_effect = RuntimeError("no thread")
            error, _ = _failed_launch(tmp_path, self.cmd, license_server_check=True)

        mock_checker.return_value.check.assert_not_called()
        assert str(error) == str(baseline)
        assert isinstance(error.__cause__, MapdlDidNotStart)
        assert not isinstance(error.__cause__, SPECIFIC_CAUSES)

    def test_successful_launch_ignores_the_checker(self):
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config",
                return_value=_test_config(license_server_check=True),
            ),
            patch(
                "ansys.mapdl.core.launcher.validate_config",
                return_value=ValidationResult(valid=True, errors=[], warnings=[]),
            ),
            patch(
                "ansys.mapdl.core.launcher.prepare_environment",
                return_value=_test_env_config(),
            ),
            patch(
                "ansys.mapdl.core.launcher._launch_mapdl_process",
                return_value=_test_process_info(),
            ),
            patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker,
        ):
            result = launch_mapdl_process(license_server_check=True)

        assert result == ("127.0.0.1", 50052, 12345)
        mock_checker.return_value.start.assert_called_once_with()
        mock_checker.return_value.check.assert_not_called()
        assert mock_checker.return_value.stop is True

    def test_hpc_launch_skips_the_checker(self):
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config",
                return_value=_test_config(
                    license_server_check=True, launch_on_hpc=True
                ),
            ),
            patch(
                "ansys.mapdl.core.launcher.validate_config",
                return_value=ValidationResult(valid=True, errors=[], warnings=[]),
            ),
            patch(
                "ansys.mapdl.core.launcher.prepare_environment",
                return_value=_test_env_config(),
            ),
            patch(
                "ansys.mapdl.core.launcher.detect_slurm_environment",
                return_value=False,
            ),
            patch(
                "ansys.mapdl.core.launcher._launch_on_hpc_fn",
                side_effect=RuntimeError("sbatch failed"),
            ),
            patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker,
            pytest.raises(LaunchError, match="sbatch failed"),
        ):
            launch_mapdl_process(license_server_check=True, launch_on_hpc=True)

        mock_checker.assert_not_called()

    def test_existing_instance_skips_the_checker(self):
        with (
            patch(
                "ansys.mapdl.core.launcher.resolve_launch_config",
                return_value=_test_config(
                    license_server_check=True, start_instance=False
                ),
            ),
            patch(
                "ansys.mapdl.core.launcher.validate_config",
                return_value=ValidationResult(valid=True, errors=[], warnings=[]),
            ),
            patch("ansys.mapdl.core.launcher.LicenseChecker") as mock_checker,
            pytest.raises(LaunchError, match="requires start_instance=True"),
        ):
            launch_mapdl_process(license_server_check=True, start_instance=False)

        mock_checker.assert_not_called()
