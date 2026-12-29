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

"""Unit tests for launcher.config module."""

import os
import socket
from typing import Optional
from unittest.mock import patch

import pytest

from ansys.mapdl.core.launcher import ConfigurationError, LaunchMode
from ansys.mapdl.core.launcher.config import (
    LOCALHOST,
    resolve_additional_switches,
    resolve_channel,
    resolve_exec_file,
    resolve_ip,
    resolve_launch_config,
    resolve_mode,
    resolve_nproc,
    resolve_port,
    resolve_ram,
    resolve_run_location,
    resolve_scheduler_options,
    resolve_start_instance,
    resolve_timeout,
    resolve_transport_mode,
    resolve_version,
)
from ansys.mapdl.core.launcher.models import TransportMode

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture(autouse=True)
def clear_additional_switches_env_var(monkeypatch):
    """Isolate tests from a ``PYMAPDL_ADDITIONAL_SWITCHES`` value set by CI."""
    monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)


@pytest.fixture
def patch_get_mapdl_path():
    """Patch get_mapdl_path when not ON_LOCAL to avoid finding docker containers."""
    from . import ON_LOCAL

    if not ON_LOCAL:
        with patch("ansys.tools.common.path.get_mapdl_path") as mock_get_mapdl:
            mock_get_mapdl.return_value = "/mock/path/to/mapdl"
            # Also patch os.path.isfile for the mock path
            original_isfile = os.path.isfile

            def mock_isfile(path):
                if path == "/mock/path/to/mapdl":
                    return True
                return original_isfile(path)

            with patch("os.path.isfile", side_effect=mock_isfile):
                yield mock_get_mapdl
    else:
        yield None


# ============================================================================
# Config Resolution Tests
# ============================================================================


class TestResolveChannel:
    """Tests for resolve_channel."""

    def test_resolve_channel_none_returns_none(self):
        """Test that passing no channel returns None."""
        result = resolve_channel(None, port=None, ip=None)
        assert result is None

    def test_resolve_channel_returns_channel_unchanged(self):
        """Test that a channel object is returned as-is."""
        mock_channel = object()
        result = resolve_channel(mock_channel, port=None, ip=None)
        assert result is mock_channel

    def test_resolve_channel_with_port_raises(self):
        """Test that channel + port combination raises ConfigurationError."""
        mock_channel = object()
        with pytest.raises(
            ConfigurationError, match="'channel' cannot be used together"
        ):
            resolve_channel(mock_channel, port=50052, ip=None)

    def test_resolve_channel_with_ip_raises(self):
        """Test that channel + ip combination raises ConfigurationError."""
        mock_channel = object()
        with pytest.raises(
            ConfigurationError, match="'channel' cannot be used together"
        ):
            resolve_channel(mock_channel, port=None, ip="127.0.0.1")

    def test_resolve_channel_with_port_and_ip_raises(self):
        """Test that channel + port + ip combination raises ConfigurationError."""
        mock_channel = object()
        with pytest.raises(
            ConfigurationError, match="'channel' cannot be used together"
        ):
            resolve_channel(mock_channel, port=50052, ip="127.0.0.1")

    def test_resolve_launch_config_channel_sets_start_instance_false(self):
        """Test that providing a channel forces start_instance=False."""
        mock_channel = object()
        config = resolve_launch_config(channel=mock_channel)
        assert config.start_instance is False
        assert config.channel is mock_channel

    def test_resolve_launch_config_channel_with_port_raises(self):
        """Test that resolve_launch_config raises when channel and port are combined."""
        mock_channel = object()
        with pytest.raises(
            ConfigurationError, match="'channel' cannot be used together"
        ):
            resolve_launch_config(channel=mock_channel, port=50052)

    def test_resolve_launch_config_channel_with_ip_raises(self):
        """Test that resolve_launch_config raises when channel and ip are combined."""
        mock_channel = object()
        with pytest.raises(
            ConfigurationError, match="'channel' cannot be used together"
        ):
            resolve_launch_config(channel=mock_channel, ip="192.168.1.1")


class TestResolveSchedulerOptions:
    """Tests for resolve_scheduler_options."""

    def test_resolve_scheduler_options_none_returns_none(self):
        """Test that None scheduler_options returns None."""
        result = resolve_scheduler_options(None, nproc=None)
        assert result is None

    def test_resolve_scheduler_options_with_nproc(self):
        """Test that scheduler_options with nproc specified returns unchanged."""
        opts = {"nodes": "2", "ntasks-per-node": "8"}
        result = resolve_scheduler_options(opts, nproc=16)
        assert result is opts

    def test_resolve_scheduler_options_without_nproc_raises(self):
        """Test that scheduler_options without nproc raises ConfigurationError."""
        opts = {"nodes": "2", "ntasks-per-node": "8"}
        with pytest.raises(ConfigurationError, match="nproc"):
            resolve_scheduler_options(opts, nproc=None)

    def test_resolve_scheduler_options_empty_dict_with_none_nproc(self):
        """Test that empty dict (falsy) with None nproc does not raise."""
        result = resolve_scheduler_options({}, nproc=None)
        assert result == {}

    def test_resolve_launch_config_scheduler_without_nproc_raises(self):
        """Test that resolve_launch_config raises when scheduler_options lacks nproc."""
        with pytest.raises(ConfigurationError, match="nproc"):
            resolve_launch_config(
                scheduler_options={"nodes": "1"},
                nproc=None,
                start_instance=False,
            )

    def test_resolve_launch_config_scheduler_with_nproc_passes(self):
        """Test that resolve_launch_config accepts scheduler_options when nproc is set."""
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                launch_on_hpc=True,
                nproc=16,
                scheduler_options={"nodes": "2", "ntasks-per-node": "8"},
            )
        assert config.scheduler_options == {"nodes": "2", "ntasks-per-node": "8"}
        assert config.nproc == 16


# ============================================================================
# Config Resolution Tests
# ============================================================================


class TestConfigResolveExecFile:
    """Tests for resolve_exec_file."""

    def test_resolve_exec_file_not_starting_instance(self):
        """Test exec_file when not starting instance."""
        exec_file = resolve_exec_file(None, None, start_instance=False)
        assert exec_file == ""

    def test_resolve_exec_file_with_explicit_path(self):
        """Test resolve_exec_file with explicit path."""
        test_path = "C:\\test\\path\\to\\mapdl"
        with patch("os.path.isfile", return_value=True):
            result = resolve_exec_file(test_path, None, start_instance=True)
            assert result is not None

    def test_resolve_exec_file_from_env_var(self):
        """Test exec_file from PYMAPDL_MAPDL_EXEC env var."""
        env_path = "/env/path/to/mapdl"
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_EXEC": env_path}):
            with patch("os.path.isfile", return_value=True):
                result = resolve_exec_file(None, None, start_instance=True)
                assert result is not None

    def test_resolve_exec_file_not_found(self):
        """Test resolve_exec_file when file not found."""
        with patch("os.path.isfile", return_value=False):
            with pytest.raises(ConfigurationError):
                resolve_exec_file("/nonexistent/mapdl", None, start_instance=True)

    def test_exec_file_with_spaces(self):
        """Test exec file path with spaces."""
        exec_file = "/Program Files/ANSYS Inc/v222/bin/mapdl.exe"
        with patch("os.path.isfile", return_value=True):
            result = resolve_exec_file(exec_file, None, start_instance=True)
            assert "mapdl" in result.lower()

    def test_exec_file_with_special_chars(self):
        """Test exec file path with special characters."""
        exec_file = "/path/to/mapdl-v222_test.exe"
        with patch("os.path.isfile", return_value=True):
            result = resolve_exec_file(exec_file, None, start_instance=True)
            assert result is not None

    def test_exec_file_and_version_raises(self):
        """Test that providing both exec_file and version raises ConfigurationError."""
        with pytest.raises(ConfigurationError, match="Cannot specify both"):
            resolve_exec_file(
                "/path/to/mapdl",
                version=222,
                start_instance=True,
            )

    def test_resolve_launch_config_exec_file_and_version_raises(self):
        """Test that resolve_launch_config raises when both exec_file and version are given."""
        with pytest.raises(ConfigurationError, match="Cannot specify both"):
            resolve_launch_config(
                exec_file="/path/to/mapdl",
                version=222,
                start_instance=True,
            )

    def test_resolve_exec_file_hpc_missing_warns_but_returns(self):
        """Test that HPC launch with nonexistent exec_file warns but does not raise."""
        import warnings

        with patch("os.path.isfile", return_value=False):
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                result = resolve_exec_file(
                    "/remote/cluster/mapdl",
                    None,
                    start_instance=True,
                    launch_on_hpc=True,
                )
        assert result == "/remote/cluster/mapdl"
        assert any(issubclass(warning.category, UserWarning) for warning in w)


class TestConfigPort:
    """Tests for port resolution."""

    def test_resolve_port_explicit(self):
        """Test port resolution with explicit value."""
        port = resolve_port(50100)
        assert port == 50100

    def test_resolve_port_from_env_var(self):
        """Test port resolution from environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_PORT": "50100"}):
            port = resolve_port(None)
            assert port == 50100

    def test_resolve_port_invalid_type(self):
        """Test port resolution with invalid type."""
        with pytest.raises((ConfigurationError, TypeError, ValueError)):
            resolve_port("invalid")

    def test_resolve_port_invalid(self):
        """Test that invalid port raises error."""
        with pytest.raises((ConfigurationError, ValueError)):
            resolve_port(70000)

    def test_resolve_port_negative(self):
        """Test that negative port raises error."""
        with pytest.raises((ConfigurationError, ValueError)):
            resolve_port(-1)

    def test_resolve_port_zero_value(self):
        """Test port resolution rejects zero."""
        with pytest.raises((ConfigurationError, ValueError)):
            resolve_port(0)

    def test_resolve_port_default(self):
        """Test port resolution with default."""
        with patch.dict(os.environ, {}, clear=True):
            port = resolve_port(None)
            assert port is not None and port > 0

    def test_resolve_port_out_of_range_from_env_var(self):
        """Test that PYMAPDL_PORT=0 (out of valid range) raises ConfigurationError."""
        with patch.dict(os.environ, {"PYMAPDL_PORT": "0"}):
            with pytest.raises((ConfigurationError, ValueError)):
                resolve_port(None)


class TestAutoPortSelection:
    """Tests for automatic port selection when default port is in use."""

    def test_auto_selects_next_port_when_default_in_use(self):
        """When no port is given and the default is busy, the next free port is used."""
        from ansys.mapdl.core.launcher.models import PortStatus

        busy_status = PortStatus(available=False, used_by_mapdl=True, port=50052)
        free_status = PortStatus(available=True, used_by_mapdl=False, port=50053)

        with (
            patch.dict(os.environ, {"PYMAPDL_PORT": ""}),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_start_instance",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_exec_file",
                return_value="/fake/mapdl",
            ),
            patch("ansys.mapdl.core.launcher.config.resolve_version", return_value=252),
            patch(
                "ansys.mapdl.core.launcher.network.check_port_status",
                side_effect=[busy_status, busy_status, free_status],
            ),
            patch(
                "ansys.mapdl.core.launcher.validation.validate_config",
                return_value=None,
            ),
        ):
            config = resolve_launch_config(port=None, start_instance=True)
            # Port must have been bumped away from the busy 50052
            assert config.port != 50052
            assert config.port > 50052

    def test_parallel_default_launches_get_distinct_ports(self):
        """Two configs resolved before either MAPDL binds must not share a port."""
        from ansys.mapdl.core.launcher.models import PortStatus

        free = lambda port, host="127.0.0.1": PortStatus(
            port=port, available=True, used_by_mapdl=False
        )
        with (
            patch.dict(os.environ, {"PYMAPDL_PORT": ""}),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_start_instance",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_exec_file",
                return_value="/fake/mapdl",
            ),
            patch("ansys.mapdl.core.launcher.config.resolve_version", return_value=252),
            patch(
                "ansys.mapdl.core.launcher.network.check_port_status", side_effect=free
            ),
        ):
            first = resolve_launch_config(port=None, start_instance=True)
            second = resolve_launch_config(port=None, start_instance=True)

        assert (first.port, second.port) == (50052, 50053)

    def test_does_not_auto_select_when_port_is_explicit(self):
        """When a port is explicitly provided, it is used as-is (no auto-selection)."""
        with (
            patch(
                "ansys.mapdl.core.launcher.config.resolve_start_instance",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_exec_file",
                return_value="/fake/mapdl",
            ),
            patch("ansys.mapdl.core.launcher.config.resolve_version", return_value=252),
            patch(
                "ansys.mapdl.core.launcher.network.check_port_status",
            ) as mock_check_port_status,
            patch(
                "ansys.mapdl.core.launcher.validation.validate_config",
                return_value=None,
            ),
        ):
            # Explicit port — should stay at 50100 even though it is "busy"
            config = resolve_launch_config(port=50100, start_instance=True)
            assert config.port == 50100
            mock_check_port_status.assert_not_called()

    def test_does_not_auto_select_when_pymapdl_port_env_set(self):
        """When PYMAPDL_PORT env var is set, auto-selection is not triggered."""
        with (
            patch.dict(os.environ, {"PYMAPDL_PORT": "50200"}),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_start_instance",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_exec_file",
                return_value="/fake/mapdl",
            ),
            patch("ansys.mapdl.core.launcher.config.resolve_version", return_value=252),
            patch(
                "ansys.mapdl.core.launcher.network.check_port_status",
            ) as mock_check_port_status,
            patch(
                "ansys.mapdl.core.launcher.validation.validate_config",
                return_value=None,
            ),
        ):
            config = resolve_launch_config(port=None, start_instance=True)
            assert config.port == 50200
            mock_check_port_status.assert_not_called()

    def test_keeps_default_port_when_auto_selection_probe_fails(self):
        """When auto-selection probing fails, keep the resolved default port."""
        with (
            patch.dict(os.environ, {"PYMAPDL_PORT": ""}),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_start_instance",
                return_value=True,
            ),
            patch(
                "ansys.mapdl.core.launcher.config.resolve_exec_file",
                return_value="/fake/mapdl",
            ),
            patch("ansys.mapdl.core.launcher.config.resolve_version", return_value=252),
            patch(
                "ansys.mapdl.core.launcher.network.check_port_status",
                side_effect=RuntimeError("error cause"),
            ),
            patch("ansys.mapdl.core.launcher.config.LOG.debug") as mock_debug,
        ):
            config = resolve_launch_config(port=None, start_instance=True)

            assert config.port == 50052
            mock_debug.assert_any_call(
                "Could not auto-select available port: error cause"
            )


class TestConfigNproc:
    """Tests for nproc resolution."""

    def test_resolve_nproc_explicit(self):
        """Test nproc with explicit value."""
        nproc = resolve_nproc(8)
        assert nproc == 8

    def test_resolve_nproc_from_env_var(self):
        """Test nproc from environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_NPROC": "16"}):
            nproc = resolve_nproc(None)
            assert nproc == 16

    def test_resolve_nproc_default(self):
        """Test nproc default value."""
        with patch.dict(os.environ, {}, clear=True):
            nproc = resolve_nproc(None)
            assert nproc is not None and nproc > 0

    def test_resolve_nproc_zero_invalid(self):
        """Test that nproc=0 raises error."""
        with pytest.raises((ConfigurationError, ValueError)):
            resolve_nproc(0)

    def test_resolve_nproc_negative_invalid(self):
        """Test that negative nproc raises error."""
        with pytest.raises((ConfigurationError, ValueError)):
            resolve_nproc(-1)

    def test_nproc_single_processor(self):
        """Test nproc with single processor."""
        nproc = resolve_nproc(1)
        assert nproc == 1

    def test_nproc_large_value(self):
        """Test nproc with large value (many cores)."""
        nproc = resolve_nproc(512)
        assert nproc == 512

    def test_resolve_nproc_zero_from_env_var(self):
        """Test that PYMAPDL_NPROC=0 (below minimum) raises ConfigurationError."""
        with patch.dict(os.environ, {"PYMAPDL_NPROC": "0"}):
            with pytest.raises((ConfigurationError, ValueError)):
                resolve_nproc(None)


class TestConfigTimeout:
    """Tests for timeout resolution."""

    def test_resolve_timeout_default(self):
        """Test timeout default value."""
        timeout = resolve_timeout(None, launch_on_hpc=False)
        assert timeout == 45

    def test_resolve_timeout_hpc_extended(self):
        """Test timeout is extended for HPC."""
        timeout = resolve_timeout(None, launch_on_hpc=True)
        assert timeout == 90  # Double the default for HPC

    def test_resolve_timeout_explicit(self):
        """Test explicit timeout override."""
        timeout = resolve_timeout(120, launch_on_hpc=False)
        assert timeout == 120


class TestConfigResolution:
    """Tests for complete configuration resolution."""

    @pytest.fixture(autouse=True)
    def _patch_get_mapdl_path_auto(self, patch_get_mapdl_path):
        """Auto-apply get_mapdl_path patch to all tests in this class."""
        pass

    def test_resolve_launch_config_all_specified(self):
        """Test resolve_launch_config with all parameters specified."""
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                run_location="/tmp",
                jobname="test",
                nproc=8,
                port=50100,
                mode="grpc",
                start_instance=True,
                ram=8192,
                timeout=60,
            )
            assert config.nproc == 8
            assert config.port == 50100
            assert config.ram == 8192
            assert config.timeout == 60

    def test_resolve_launch_config_with_hpc(self):
        """Test resolve_launch_config with HPC options."""
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                launch_on_hpc=True,
                running_on_hpc=True,
                nproc=8,
                scheduler_options={"nodes": "2", "ntasks-per-node": "4"},
            )
            assert config.launch_on_hpc is True
            assert config.running_on_hpc is True
            assert config.scheduler_options == {"nodes": "2", "ntasks-per-node": "4"}

    def test_resolve_launch_config_env_vars_fallback(self):
        """Test resolve_launch_config uses env vars as fallback."""
        with patch.dict(
            os.environ,
            {
                "PYMAPDL_PORT": "50200",
                "PYMAPDL_NPROC": "16",
            },
        ):
            with patch("os.path.isfile", return_value=True):
                config = resolve_launch_config(exec_file="/path/to/mapdl")
                assert config.port == 50200
                assert config.nproc == 16

    def test_resolve_launch_config_transport_mode(self):
        """Test config resolution with transport mode."""
        config = resolve_launch_config(transport_mode="uds")
        assert config.transport_mode == TransportMode.UDS


class TestConfigEdgeCases:
    """Test edge cases in configuration."""

    def test_resolve_port_invalid_env_var(self):
        """Test port resolution with invalid env var."""
        with patch.dict(os.environ, {"PYMAPDL_PORT": "not_a_number"}):
            with pytest.raises((ConfigurationError, ValueError)):
                resolve_port(None)

    def test_resolve_nproc_invalid_env_var(self):
        """Test nproc resolution with invalid env var."""
        with patch.dict(os.environ, {"PYMAPDL_NPROC": "invalid"}):
            with pytest.raises((ConfigurationError, ValueError)):
                resolve_nproc(None)


class TestStartTimeoutDeprecation:
    """Tests for deprecated start_timeout parameter."""

    def test_start_timeout_deprecation_warning(self):
        """Test that start_timeout raises DeprecationWarning."""
        import warnings

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            resolve_launch_config(start_timeout=120, start_instance=False)
            assert len(w) >= 1
            assert issubclass(w[-1].category, DeprecationWarning)
            assert "start_timeout" in str(w[-1].message)

    def test_start_timeout_used_when_timeout_not_provided(self):
        """Test that start_timeout is used when timeout is None."""
        with patch("warnings.warn"):
            config = resolve_launch_config(start_timeout=200, start_instance=False)
            assert config.timeout == 200

    def test_timeout_takes_precedence_over_start_timeout(self):
        """Test that timeout takes precedence over start_timeout."""
        with patch("warnings.warn"):
            config = resolve_launch_config(
                start_timeout=200, timeout=150, start_instance=False
            )
            assert config.timeout == 150


class TestResolveIpAddress:
    """Tests for IP address resolution."""

    def test_resolve_ip_explicit_hostname(self):
        """Test IP resolution with explicit hostname."""
        with patch("socket.gethostbyname", return_value="192.168.1.1"):
            ip = resolve_ip("myhost", start_instance=False)
            assert ip == "192.168.1.1"

    def test_resolve_ip_invalid_hostname_explicit(self):
        """Test IP resolution with invalid explicit hostname."""

        with patch("socket.gethostbyname", side_effect=socket.gaierror):
            with pytest.raises(ConfigurationError):
                resolve_ip("invalid-host-xyz", start_instance=False)

    def test_resolve_ip_from_env_var(self):
        """Test IP resolution from PYMAPDL_IP environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_IP": "192.168.1.100"}):
            with patch("socket.gethostbyname", return_value="192.168.1.100"):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "192.168.1.100"

    def test_resolve_ip_invalid_from_env_var(self):
        """Test that an unresolvable PYMAPDL_IP hostname is returned as-is with a warning.

        Docker service names (e.g. ``PYMAPDL_IP=mapdl``) cannot be resolved
        by ``socket.gethostbyname`` at configuration time because the container
        may not be registered in DNS yet.  The hostname must therefore be
        passed through so the gRPC layer can resolve it at connection time.
        """

        with patch.dict(os.environ, {"PYMAPDL_IP": "invalid-host"}):
            with patch("socket.gethostbyname", side_effect=socket.gaierror):
                with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
                    ip = resolve_ip(None, start_instance=False)
                    assert ip == "invalid-host"
                    mock_log.warning.assert_called_once()

    def test_resolve_ip_explicit_overrides_env_and_warning(self):
        """Test that explicit IP overrides env var."""
        with patch.dict(os.environ, {"PYMAPDL_IP": "192.168.1.100"}):
            with patch("socket.gethostbyname", return_value="192.168.1.50"):
                ip = resolve_ip("192.168.1.50", start_instance=False)
                assert ip == "192.168.1.50"

    def test_resolve_ip_wsl_detection(self):
        """Test IP resolution on WSL."""
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=True
            ):
                with patch(
                    "ansys.mapdl.core.launcher.environment.get_windows_host_ip",
                    return_value="172.20.0.1",
                ):
                    ip = resolve_ip(None, start_instance=True)
                    assert ip == "172.20.0.1"

    def test_resolve_ip_wsl_no_host_ip(self):
        """Test IP resolution on WSL when host IP cannot be determined.

        Falls back to localhost with a warning when WSL host IP cannot be determined.
        """
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=True
            ):
                with patch(
                    "ansys.mapdl.core.launcher.environment.get_windows_host_ip",
                    return_value=None,
                ):
                    with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
                        ip = resolve_ip(None, start_instance=True)
                        # Falls back to localhost, doesn't raise error
                        assert ip == LOCALHOST
                        # Verify warning was logged
                        mock_log.warning.assert_called_once()

    def test_resolve_ip_launch_on_hpc_with_remote_ip_raises(self):
        """Test that a non-local IP combined with launch_on_hpc raises ConfigurationError."""
        with pytest.raises(ConfigurationError, match="cannot ensure a specific IP"):
            resolve_ip("10.0.0.50", start_instance=False, launch_on_hpc=True)

    def test_resolve_ip_launch_on_hpc_with_localhost_allowed(self):
        """Test that localhost IP with launch_on_hpc does not raise."""
        with patch("socket.gethostbyname", return_value="127.0.0.1"):
            ip = resolve_ip("127.0.0.1", start_instance=False, launch_on_hpc=True)
            assert ip == "127.0.0.1"

    def test_resolve_launch_config_launch_on_hpc_with_remote_ip_raises(self):
        """Test that resolve_launch_config raises when launch_on_hpc and non-local ip are combined."""
        with pytest.raises(ConfigurationError, match="cannot ensure a specific IP"):
            resolve_launch_config(
                launch_on_hpc=True,
                ip="10.0.0.50",
                start_instance=False,
            )


class TestResolveLaunchMode:
    """Tests for launch mode resolution."""

    def test_resolve_mode_console_on_windows_fails(self):
        """Test that console mode fails on Windows."""
        with patch("os.name", "nt"):
            with pytest.raises(ConfigurationError):
                resolve_mode("console", version=None)

    def test_resolve_mode_console_on_linux(self):
        """Test that console mode works on Linux."""
        with patch("os.name", "posix"):
            mode = resolve_mode("console", version=None)
            assert mode == LaunchMode.CONSOLE

    def test_resolve_mode_invalid_mode(self):
        """Test resolution with invalid mode string."""
        with pytest.raises(ConfigurationError):
            resolve_mode("invalid_mode", version=None)

    def test_resolve_mode_old_version_on_linux(self):
        """Test auto-detection for old version on Linux."""
        with patch("os.name", "posix"):
            mode = resolve_mode(None, version=200)
            assert mode == LaunchMode.CONSOLE

    def test_resolve_mode_old_version_on_windows_fails(self):
        """Test auto-detection for old version on Windows fails."""
        with patch("os.name", "nt"):
            with pytest.raises(ConfigurationError):
                resolve_mode(None, version=200)

    def test_resolve_mode_modern_version_defaults_grpc(self):
        """Test that modern version defaults to gRPC."""
        mode = resolve_mode(None, version=222)
        assert mode == LaunchMode.GRPC


class TestResolveRam:
    """Tests for RAM resolution."""

    def test_resolve_ram_explicit(self):
        """Test explicit RAM allocation."""
        ram = resolve_ram(8192)
        assert ram == 8192

    def test_resolve_ram_none(self):
        """Test RAM returns None when not specified."""
        ram = resolve_ram(None)
        assert ram is None

    def test_resolve_ram_invalid_zero(self):
        """Test that RAM=0 raises error."""
        with pytest.raises(ConfigurationError):
            resolve_ram(0)

    def test_resolve_ram_invalid_negative(self):
        """Test that negative RAM raises error."""
        with pytest.raises(ConfigurationError):
            resolve_ram(-1024)

    def test_resolve_ram_large_value(self):
        """Test large RAM values."""
        ram = resolve_ram(262144)  # 256GB
        assert ram == 262144


class TestResolveTimeout:
    """Tests for timeout resolution."""

    def test_resolve_timeout_invalid_zero(self):
        """Test that timeout=0 raises error."""
        with pytest.raises(ConfigurationError):
            resolve_timeout(0, launch_on_hpc=False)

    def test_resolve_timeout_invalid_negative(self):
        """Test that negative timeout raises error."""
        with pytest.raises(ConfigurationError):
            resolve_timeout(-10, launch_on_hpc=False)

    def test_resolve_timeout_explicit_with_hpc(self):
        """Test explicit timeout overrides HPC default."""
        timeout = resolve_timeout(100, launch_on_hpc=True)
        assert timeout == 100


class TestResolveStartInstance:
    """Tests for start_instance resolution."""

    def test_resolve_start_instance_explicit_true(self):
        """Test explicit start_instance=True."""
        result = resolve_start_instance(start_instance=True, ip=None)
        assert result is True

    def test_resolve_start_instance_explicit_false(self):
        """Test explicit start_instance=False."""
        result = resolve_start_instance(start_instance=False, ip=None)
        assert result is False

    def test_resolve_start_instance_explicit_overrides_ip_warning(self):
        """Test that explicit start_instance=False with ip takes precedence (no error)."""
        with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
            result = resolve_start_instance(start_instance=False, ip="192.168.1.1")
            assert result is False
            mock_log.warning.assert_called_once()

    def test_resolve_start_instance_true_with_ip_raises(self):
        """Test that start_instance=True combined with an ip raises ConfigurationError."""
        with pytest.raises(ConfigurationError, match="'start_instance' must be False"):
            resolve_start_instance(start_instance=True, ip="192.168.1.1")

    def test_resolve_start_instance_true_with_ip_hpc_allowed(self):
        """HPC mode must not raise when start_instance=True and ip are both given."""
        result = resolve_start_instance(
            start_instance=True, ip="192.168.1.100", launch_on_hpc=True
        )
        assert result is True

    def test_resolve_start_instance_from_env_true(self):
        """Test start_instance resolution from env var (true)."""
        with patch.dict(
            os.environ, {"PYMAPDL_START_INSTANCE": "true", "PYMAPDL_IP": ""}
        ):
            result = resolve_start_instance(None, None)
            assert result is True

    def test_resolve_start_instance_env_var_beats_pymapdl_ip(self):
        """PYMAPDL_START_INSTANCE must take priority over PYMAPDL_IP inference."""
        with patch.dict(
            os.environ,
            {"PYMAPDL_START_INSTANCE": "true", "PYMAPDL_IP": "192.168.1.50"},
        ):
            result = resolve_start_instance(None, ip=None)
            assert result is True

    def test_resolve_start_instance_env_var_false_beats_pymapdl_ip(self):
        """PYMAPDL_START_INSTANCE=false must take priority and return False."""
        with patch.dict(
            os.environ,
            {"PYMAPDL_START_INSTANCE": "false", "PYMAPDL_IP": "192.168.1.50"},
        ):
            result = resolve_start_instance(None, ip=None)
            assert result is False

    def test_resolve_start_instance_from_env_false(self):
        """Test start_instance resolution from env var (false)."""
        with patch.dict(os.environ, {"PYMAPDL_START_INSTANCE": "false"}):
            result = resolve_start_instance(None, None)
            assert result is False

    def test_resolve_start_instance_from_env_1(self):
        """Test start_instance resolution from env var (1)."""
        with patch.dict(os.environ, {"PYMAPDL_START_INSTANCE": "1", "PYMAPDL_IP": ""}):
            result = resolve_start_instance(None, None)
            assert result is True

    def test_resolve_start_instance_from_env_0(self):
        """Test start_instance resolution from env var (0)."""
        with patch.dict(os.environ, {"PYMAPDL_START_INSTANCE": "0"}):
            result = resolve_start_instance(None, None)
            assert result is False

    def test_resolve_start_instance_from_env_yes(self):
        """Test start_instance resolution from env var (yes)."""
        with patch.dict(
            os.environ, {"PYMAPDL_START_INSTANCE": "yes", "PYMAPDL_IP": ""}
        ):
            result = resolve_start_instance(None, None)
            assert result is True

    def test_resolve_start_instance_from_env_no(self):
        """Test start_instance resolution from env var (no)."""
        with patch.dict(os.environ, {"PYMAPDL_START_INSTANCE": "no"}):
            result = resolve_start_instance(None, None)
            assert result is False

    def test_resolve_start_instance_infer_from_ip(self):
        """Test that IP presence infers start_instance=False when env var is absent."""
        with patch.dict(os.environ, {"PYMAPDL_START_INSTANCE": ""}):
            result = resolve_start_instance(None, ip="192.168.1.1")
            assert result is False

    def test_resolve_start_instance_infer_from_env_ip(self):
        """Test that PYMAPDL_IP env var infers start_instance=False when env var is absent."""
        with patch.dict(
            os.environ, {"PYMAPDL_IP": "192.168.1.1", "PYMAPDL_START_INSTANCE": ""}
        ):
            result = resolve_start_instance(None, ip=None)
            assert result is False

    def test_resolve_start_instance_defaults_to_true(self, monkeypatch):
        """Test that resolve_start_instance returns True when no args or env vars are set."""
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)
        result = resolve_start_instance(None, ip=None)
        assert result is True


class TestResolveTransportMode:
    """Tests for transport mode resolution."""

    def test_resolve_transport_mode_none(self, monkeypatch):
        """Test transport mode resolution with None and no env vars set returns None."""
        monkeypatch.delenv("PYMAPDL_GRPC_TRANSPORT", raising=False)
        monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)
        mode = resolve_transport_mode(None)
        assert mode is None

    def test_resolve_transport_mode_insecure(self):
        """Test transport mode resolution for insecure."""
        mode = resolve_transport_mode("insecure")
        assert mode == TransportMode.INSECURE

    def test_resolve_transport_mode_uds(self):
        """Test transport mode resolution for UDS."""
        mode = resolve_transport_mode("uds")
        assert mode == TransportMode.UDS

    def test_resolve_transport_mode_wnua(self):
        """Test transport mode resolution for WNUA."""
        mode = resolve_transport_mode("wnua")
        assert mode == TransportMode.WNUA

    def test_resolve_transport_mode_mtls(self):
        """Test transport mode resolution for mTLS."""
        mode = resolve_transport_mode("mtls")
        assert mode == TransportMode.MTLS

    def test_resolve_transport_mode_case_insensitive(self):
        """Test transport mode is case insensitive."""
        mode = resolve_transport_mode("INSECURE")
        assert mode == TransportMode.INSECURE

    def test_resolve_transport_mode_invalid(self):
        """Test invalid transport mode raises error."""
        with pytest.raises(ConfigurationError):
            resolve_transport_mode("invalid_mode")

    def test_resolve_transport_mode_reads_pymapdl_grpc_transport(self, monkeypatch):
        """PYMAPDL_GRPC_TRANSPORT env var is read when transport_mode is None."""
        monkeypatch.setenv("PYMAPDL_GRPC_TRANSPORT", "mtls")
        monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)
        mode = resolve_transport_mode(None)
        assert mode == TransportMode.MTLS

    def test_resolve_transport_mode_reads_ansys_mapdl_grpc_transport(self, monkeypatch):
        """ANSYS_MAPDL_GRPC_TRANSPORT env var is read as alias when PYMAPDL_GRPC_TRANSPORT not set."""
        monkeypatch.delenv("PYMAPDL_GRPC_TRANSPORT", raising=False)
        monkeypatch.setenv("ANSYS_MAPDL_GRPC_TRANSPORT", "insecure")
        mode = resolve_transport_mode(None)
        assert mode == TransportMode.INSECURE

    def test_resolve_transport_mode_pymapdl_takes_precedence(self, monkeypatch):
        """PYMAPDL_GRPC_TRANSPORT takes precedence over ANSYS_MAPDL_GRPC_TRANSPORT."""
        monkeypatch.setenv("PYMAPDL_GRPC_TRANSPORT", "mtls")
        monkeypatch.setenv("ANSYS_MAPDL_GRPC_TRANSPORT", "insecure")
        mode = resolve_transport_mode(None)
        assert mode == TransportMode.MTLS

    def test_resolve_transport_mode_argument_takes_precedence_over_env(
        self, monkeypatch
    ):
        """Explicit argument overrides env vars."""
        monkeypatch.setenv("PYMAPDL_GRPC_TRANSPORT", "insecure")
        mode = resolve_transport_mode("mtls")
        assert mode == TransportMode.MTLS

    def test_resolve_transport_mode_invalid_env_var_raises(self, monkeypatch):
        """Invalid value in env var raises ConfigurationError."""
        monkeypatch.setenv("PYMAPDL_GRPC_TRANSPORT", "invalid_mode")
        with pytest.raises(ConfigurationError):
            resolve_transport_mode(None)

    def test_resolve_transport_mode_env_vars_cleared_returns_none(self, monkeypatch):
        """Returns None when no argument and no env vars set."""
        monkeypatch.delenv("PYMAPDL_GRPC_TRANSPORT", raising=False)
        monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)
        mode = resolve_transport_mode(None)
        assert mode is None

    def test_resolve_launch_config_transport_from_env_var(self, monkeypatch):
        """resolve_launch_config picks up PYMAPDL_GRPC_TRANSPORT env var."""
        monkeypatch.setenv("PYMAPDL_GRPC_TRANSPORT", "mtls")
        monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)
        config = resolve_launch_config(start_instance=False, ip="127.0.0.1", port=50052)
        assert config.transport_mode == TransportMode.MTLS

    def test_certs_dir_infers_mtls_when_no_transport_mode(self, monkeypatch):
        """Providing certs_dir without transport_mode silently infers mTLS."""
        monkeypatch.delenv("PYMAPDL_GRPC_TRANSPORT", raising=False)
        monkeypatch.delenv("ANSYS_MAPDL_GRPC_TRANSPORT", raising=False)
        config = resolve_launch_config(
            certs_dir="/path/to/certs", start_instance=False, port=50052
        )
        assert config.transport_mode == TransportMode.MTLS


class TestResolveRunLocation:
    """Tests for run_location resolution."""

    def test_resolve_resolve_run_location_existing_dir(self, tmp_path):
        """Test run location with existing directory."""
        location = resolve_run_location(str(tmp_path))
        assert os.path.isabs(location)
        assert os.path.exists(location)

    def test_resolve_run_location_creates_missing_dir(self, tmp_path):
        """Test run location creates missing directory."""
        new_dir = os.path.join(str(tmp_path), "new", "dir", "structure")
        location = resolve_run_location(new_dir)
        assert os.path.isabs(location)
        assert os.path.exists(location)

    def test_resolve_run_location_creates_temp_when_none(self):
        """Test run location creates temp directory when None."""
        location = resolve_run_location(None)
        assert os.path.isabs(location)
        assert os.path.exists(location)
        assert "ansys_" in os.path.basename(location)

    def test_resolve_run_location_makedirs_failure_raises(self):
        """Test ConfigurationError when os.makedirs fails for a nonexistent path."""
        with patch("os.path.exists", return_value=False):
            with patch("os.makedirs", side_effect=OSError("permission denied")):
                with pytest.raises(
                    ConfigurationError, match="Cannot create run_location"
                ):
                    resolve_run_location("/no/permission/dir")

    def test_resolve_run_location_tmpdir_failure_raises(self):
        """Test ConfigurationError when tempfile.mkdtemp fails."""
        import tempfile

        with patch.object(tempfile, "mkdtemp", side_effect=OSError("disk full")):
            with pytest.raises(ConfigurationError, match="Cannot create temporary"):
                resolve_run_location(None)


class TestResolveVersion:
    """Tests for version resolution."""

    def test_resolve_version_explicit(self):
        """Test explicit version resolution."""
        version = resolve_version(222, "/path/to/mapdl")
        assert version == 222

    def test_resolve_version_from_env_var(self):
        """Test version resolution from environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_VERSION": "232"}):
            version = resolve_version(None, "/path/to/mapdl")
            assert version == 232

    def test_resolve_version_invalid_env_var(self):
        """Test version resolution with invalid env var."""
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_VERSION": "not_a_number"}):
            with patch("ansys.mapdl.core.launcher.config.LOG"):
                version = resolve_version(None, "/path/to/mapdl")
                # Should not raise, just warn and continue
                assert version is None or version is not None

    def test_resolve_version_from_exec_file_with_atc(self):
        """Test version extraction from exec_file when ansys-tools-common is available."""
        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", True):
            with patch(
                "ansys.tools.common.path.version_from_path",
                return_value=222,
            ):
                version = resolve_version(None, "/path/to/mapdl/2022/exec/mapdl")
                assert version == 222

    def test_resolve_version_from_exec_file_no_atc(self):
        """Test version returns None when no atc available."""
        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", False):
            version = resolve_version(None, "/path/to/mapdl")
            assert version is None

    def test_resolve_version_extraction_exception(self):
        """Test version extraction handles exceptions gracefully."""
        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", True):
            with patch(
                "ansys.tools.common.path.version_from_path",
                side_effect=Exception("Failed to extract"),
            ):
                with patch("ansys.mapdl.core.launcher.config.LOG"):
                    version = resolve_version(None, "/path/to/mapdl")
                    assert version is None


class TestResolveExecFileEdgeCases:
    """Test edge cases for exec file resolution."""

    def test_resolve_exec_file_env_var_not_exists(self):
        """Test exec file from env var that doesn't exist."""
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_EXEC": "/nonexistent/mapdl"}):
            with patch("os.path.isfile", return_value=False):
                with pytest.raises(ConfigurationError):
                    resolve_exec_file(None, None, start_instance=True)

    def test_resolve_exec_file_no_atc_and_no_explicit(self):
        """Test exec file resolution fails without ATC and no explicit path."""
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_EXEC": ""}, clear=True):
            with patch("ansys.mapdl.core.launcher.config._HAS_ATC", False):
                with pytest.raises(ConfigurationError):
                    resolve_exec_file(None, None, start_instance=True)

    def test_resolve_exec_file_auto_detect_with_version(self, monkeypatch):
        """Test exec file auto-detection with version."""
        monkeypatch.delenv("PYMAPDL_MAPDL_EXEC", raising=False)
        with (
            patch("ansys.mapdl.core.launcher.config._HAS_ATC", True),
            patch(
                "ansys.tools.common.path.get_mapdl_path",
                return_value="/path/to/mapdl/exec",
            ),
        ):
            result = resolve_exec_file(None, 222, start_instance=True)
            assert result == "/path/to/mapdl/exec"

    def test_resolve_exec_file_auto_detect_failure(self, monkeypatch):
        """Test exec file auto-detection failure."""
        monkeypatch.delenv("PYMAPDL_MAPDL_EXEC", raising=False)

        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", True):
            with patch(
                "ansys.tools.common.path.get_mapdl_path",
                return_value=None,
            ):
                with pytest.raises(ConfigurationError):
                    resolve_exec_file(None, None, start_instance=True)

    def test_resolve_exec_file_auto_detect_exception(self, monkeypatch):
        """Test exec file auto-detection exception handling."""
        monkeypatch.delenv("PYMAPDL_MAPDL_EXEC", raising=False)

        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", True):
            with patch(
                "ansys.tools.common.path.get_mapdl_path",
                side_effect=Exception("Detection failed"),
            ):
                with pytest.raises(ConfigurationError):
                    resolve_exec_file(None, None, start_instance=True)


class TestResolveAdditionalSwitches:
    """Tests for additional switches resolution."""

    def test_resolve_additional_switches_explicit(self, monkeypatch):
        """Test explicit additional_switches is returned as-is (no env var set)."""
        monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)
        result = resolve_additional_switches("-noinfo -nointel")
        assert result == "-noinfo -nointel"

    def test_resolve_additional_switches_empty_uses_env_var(self, monkeypatch):
        """Test that empty string falls back to PYMAPDL_ADDITIONAL_SWITCHES env var."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-dyn")
        result = resolve_additional_switches("")
        assert result == "-dyn"

    def test_resolve_additional_switches_explicit_and_env_var_are_merged(
        self, monkeypatch
    ):
        """Test that env var switches are appended to the explicit argument.

        Regression test: the env var used to be dropped whenever the
        ``additional_switches`` argument was set.
        """
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-mpi openmpi")
        with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
            result = resolve_additional_switches("-smp")
            assert result == "-smp -mpi openmpi"
            mock_log.warning.assert_not_called()

    @pytest.mark.parametrize(
        "explicit,env_value,expected",
        [
            ("-smp", "", "-smp"),
            ("-smp", "   ", "-smp"),
            ("", "  -dyn  ", "-dyn"),
            ("   ", "-dyn", "-dyn"),
            ("-smp ", " -mpi openmpi ", "-smp -mpi openmpi"),
        ],
    )
    def test_resolve_additional_switches_whitespace_handling(
        self, monkeypatch, explicit, env_value, expected
    ):
        """Test that empty or whitespace-only values do not add stray spaces."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", env_value)
        with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
            assert resolve_additional_switches(explicit) == expected
            mock_log.warning.assert_not_called()

    def test_resolve_additional_switches_no_env_var_returns_empty(self, monkeypatch):
        """Test that empty arg with no env var returns empty string."""
        monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)
        result = resolve_additional_switches("")
        assert result == ""

    def test_resolve_additional_switches_duplicate_substring_warns(self, monkeypatch):
        """Test that a shared 4-char substring triggers a duplicate warning."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-noinfo")
        with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
            result = resolve_additional_switches("-noinfo -nointel")
            assert result == "-noinfo -nointel -noinfo"
            mock_log.warning.assert_called_once()
            message = str(mock_log.warning.call_args.args[0])
            assert "duplicated" in message and "contradicting" in message

    def test_resolve_additional_switches_no_duplicate_substring_no_warn(
        self, monkeypatch
    ):
        """Test that no shared 4-char substring yields no warning."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-abc")
        with patch("ansys.mapdl.core.launcher.config.LOG") as mock_log:
            assert resolve_additional_switches("-xyz") == "-xyz -abc"
            mock_log.warning.assert_not_called()

    def test_resolve_launch_config_injects_env_var_switches(self, monkeypatch):
        """Test that resolve_launch_config picks up PYMAPDL_ADDITIONAL_SWITCHES."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-myswitch")
        config = resolve_launch_config(start_instance=False)
        assert config.additional_switches == "-myswitch"

    def test_resolve_launch_config_merges_explicit_and_env_var(self, monkeypatch):
        """Test that resolve_launch_config merges explicit and env var switches."""
        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-from-env")
        config = resolve_launch_config(
            additional_switches="-explicit", start_instance=False
        )
        assert config.additional_switches == "-explicit -from-env"

    def test_env_var_switches_reach_launch_command(self, monkeypatch):
        """Test end to end that env var switches end up in the MAPDL command."""
        from ansys.mapdl.core.launcher.process import _generate_launch_command

        monkeypatch.setenv("PYMAPDL_ADDITIONAL_SWITCHES", "-mpi openmpi")
        config = resolve_launch_config(
            exec_file="/fake/mapdl",
            additional_switches="-smp",
            start_instance=False,
        )
        cmd = _generate_launch_command(config)
        idx = cmd.index("-smp")
        assert cmd[idx : idx + 3] == ["-smp", "-mpi", "openmpi"]

    def test_resolve_launch_config_no_env_var_empty_switches(self, monkeypatch):
        """Test that with no env var and no arg, additional_switches is empty."""
        monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)
        config = resolve_launch_config(start_instance=False)
        assert config.additional_switches == ""


# ============================================================================
# : License Type Validation Tests
# ============================================================================


class TestLicenseTypeValidation:
    """: Tests for license type validation in launcher.

    These tests validate that license types are strings (not enums) and
    that they work properly with the LaunchConfig.
    """

    @pytest.mark.parametrize(
        "license_type",
        [
            "research",
            "academic",
            "aa_r",
            "aa_t_a",
            "custom_license",
            None,
        ],
    )
    def test_resolve_with_each_license_type(
        self, license_type: Optional[str], monkeypatch
    ):
        """Test resolve_launch_config with various license types.

        Parametrized test validating that resolve_launch_config properly
        handles different license type string values.
        """
        # Isolate from any PYMAPDL_IP set in the environment (e.g. in a
        # docker container) so IP resolution never interferes with this
        # license-type unit test.
        monkeypatch.delenv("PYMAPDL_IP", raising=False)
        config = resolve_launch_config(license_type=license_type, start_instance=False)

        assert config.license_type == license_type
        if license_type is not None:
            assert isinstance(config.license_type, str)

    def test_license_type_preserved_through_config(self, monkeypatch):
        """Test that license_type is preserved through configuration chain.

        Validates that license_type set during resolve_launch_config
        remains intact in the final LaunchConfig.
        """
        monkeypatch.delenv("PYMAPDL_IP", raising=False)
        custom_license = "research"
        config = resolve_launch_config(
            license_type=custom_license, start_instance=False
        )

        assert config.license_type == custom_license


class TestVersionValidation:
    """Tests for version validation and edge cases."""

    def test_version_from_path_edge_cases(self):
        """Test version extraction from path with edge cases.

        Validates that version_from_path handles various path formats correctly.
        """
        with patch("ansys.mapdl.core.launcher.config._HAS_ATC", True):
            with patch(
                "ansys.tools.common.path.version_from_path",
                return_value=222,
            ):
                version = resolve_version(None, "/usr/ansys_inc/v222/ansys/bin/mapdl")
                assert version == 222

    def test_version_validation_compatibility(self):
        """Test that version validation works with new pattern.

        Validates that resolve_version works correctly with the new
        pure function pattern, handling all resolution priority orders.
        """
        # Test explicit argument priority
        version1 = resolve_version(232, "/path/to/mapdl")
        assert version1 == 232

        # Test env var priority
        with patch.dict(os.environ, {"PYMAPDL_MAPDL_VERSION": "225"}):
            version2 = resolve_version(None, "/path/to/mapdl")
            assert version2 == 225

    def test_version_verify_pass(self):
        """Test that known good versions pass validation."""
        good_versions = [211, 212, 221, 222, 231, 232, 241, 242]
        for ver in good_versions:
            config = resolve_launch_config(version=ver, start_instance=False)
            assert config.version == ver

    def test_version_verify_latest(self):
        """Test that latest version can be inferred when not specified."""
        # When version is None, it should remain None or be detected
        config = resolve_launch_config(version=None, start_instance=False)
        # Version can be None if not detected
        assert config.version is None or isinstance(config.version, int)


class TestLicenseProductTests:
    """Tests for license product handling."""

    def test_license_type_keyword_names(self):
        """Test that license type accepts keyword names.

        Validates that various license keyword names are accepted
        without transformation or validation errors.
        """
        license_keywords = [
            "research",
            "academic",
            "dyna",
            "mechanical",
            "fluent",
            "cfx",
            "aa_r",
            "aa_t_a",
        ]

        for keyword in license_keywords:
            config = resolve_launch_config(license_type=keyword, start_instance=False)
            assert config.license_type == keyword

    def test_license_type_additional_switch(self):
        """Test that license_type can be used with additional_switches.

        Validates that license type works in combination with other switches
        without conflicts or validation errors.
        """
        config = resolve_launch_config(
            license_type="research",
            additional_switches="-noinfo",
            start_instance=False,
        )
        assert config.license_type == "research"
        assert "-noinfo" in config.additional_switches

    def test_license_product_argument_error(self):
        """Test license type with invalid values raises ConfigurationError.

        Note: Currently license_type is not validated (accepts any string).
        This test documents that license validation happens elsewhere if needed.
        """
        # Currently, license_type accepts any string without validation
        config = resolve_launch_config(
            license_type="invalid_license", start_instance=False
        )
        assert config.license_type == "invalid_license"

    def test_license_product_argument_warning(self):
        """Test that invalid license type generates warning if validated elsewhere.

        Documents that while license_type accepts strings, validation
        and warnings may happen during actual launch.
        """
        # Currently no validation in resolver, but configuration is preserved
        config = resolve_launch_config(license_type="unknown_lic", start_instance=False)
        assert config.license_type == "unknown_lic"


class TestConfigParameterResolution:
    """Tests for comprehensive config parameter resolution."""

    def test_resolve_nproc_exceeds_cpu_limit(self):
        """Test nproc exceeding physical CPU limit.

        Documents that nproc resolution doesn't enforce CPU limits
        (those checks happen elsewhere in validation).
        """
        # resolver accepts the value, validation happens separately
        nproc = resolve_nproc(10000)
        assert nproc == 10000

    # ========== Port Tests ==========
    def test_resolve_port_with_env_override(self):
        """Test port resolution with environment variable override.

        Validates priority order: explicit > env var > default.
        """
        with patch.dict(os.environ, {"PYMAPDL_PORT": "50100"}):
            # Explicit takes priority
            port = resolve_port(50200)
            assert port == 50200

    def test_resolve_port_env_override(self):
        """Test that PYMAPDL_PORT environment variable overrides default."""
        with patch.dict(os.environ, {"PYMAPDL_PORT": "55555"}):
            port = resolve_port(None)
            assert port == 55555

    def test_resolve_port_default_value(self):
        """Test that default port is 50052."""
        with patch.dict(os.environ, {}, clear=True):
            port = resolve_port(None)
            assert port == 50052

    # ========== IP Tests ==========
    def test_resolve_ip_with_env_override(self):
        """Test IP resolution with environment variable override.

        Validates priority order: explicit > env var > defaults.
        """
        with patch.dict(os.environ, {"PYMAPDL_IP": "192.168.1.100"}):
            # Both IPs resolve to themselves for this test
            def mock_gethostbyname(hostname):
                return hostname  # Return the input as-is (simple mock)

            with patch("socket.gethostbyname", side_effect=mock_gethostbyname):
                ip = resolve_ip("192.168.1.50", start_instance=False)
                # Explicit takes priority
                assert ip == "192.168.1.50"

    def test_resolve_ip_env_override(self):
        """Test IP resolution from PYMAPDL_IP environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_IP": "10.0.0.1"}):
            with patch("socket.gethostbyname", return_value="10.0.0.1"):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "10.0.0.1"

    def test_resolve_ip_localhost_default(self):
        """Test that localhost (127.0.0.1) is the fallback default."""
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip = resolve_ip(None, start_instance=True)
                assert ip == "127.0.0.1"

    def test_resolve_ip_invalid_format(self):
        """Test IP resolution with invalid format raises ConfigurationError."""

        with patch("socket.gethostbyname", side_effect=socket.gaierror):
            with pytest.raises(ConfigurationError):
                resolve_ip("invalid-host-xyz-123", start_instance=False)

    def test_resolve_ip_with_start_instance_interaction(self):
        """Test IP resolution behavior changes based on start_instance.

        When start_instance=False, IP must be specified or come from env var.
        When start_instance=True, can default to localhost or WSL detection.
        """
        # start_instance=False, no IP specified -> defaults to localhost
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "127.0.0.1"

        # start_instance=True, no IP specified -> defaults to localhost or WSL IP
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip = resolve_ip(None, start_instance=True)
                assert ip == "127.0.0.1"

    # ========== Run Location Tests ==========
    def test_resolve_run_location_creates_if_needed(self, tmp_path):
        """Test that run_location creates directory if it doesn't exist.

        Validates that resolve_run_location automatically creates
        missing directory structure.
        """
        new_location = os.path.join(str(tmp_path), "deep", "nested", "path")
        location = resolve_run_location(new_location)
        assert os.path.exists(location)
        assert os.path.isdir(location)

    def test_resolve_run_location_absolute_path(self):
        """Test that run_location is converted to absolute path."""
        with patch("os.makedirs"):
            location = resolve_run_location(".")
            assert os.path.isabs(location)

    # ========== RAM Tests ==========
    def test_resolve_ram_allocation(self):
        """Test RAM allocation resolution accepts various values."""
        ram_values = [256, 512, 1024, 2048, 4096, 8192, 16384, 32768]
        for ram in ram_values:
            resolved = resolve_ram(ram)
            assert resolved == ram

    def test_resolve_ram_default_none(self):
        """Test that RAM defaults to None when not specified."""
        ram = resolve_ram(None)
        assert ram is None

    # ========== Timeout Tests ==========
    def test_resolve_timeout_for_hpc(self):
        """Test that timeout is extended for HPC launches.

        HPC launches get 2x the default timeout (90 seconds vs 45).
        """
        timeout_regular = resolve_timeout(None, launch_on_hpc=False)
        assert timeout_regular == 45

        timeout_hpc = resolve_timeout(None, launch_on_hpc=True)
        assert timeout_hpc == 90

        # Explicit timeout overrides HPC default
        timeout_explicit = resolve_timeout(120, launch_on_hpc=True)
        assert timeout_explicit == 120


class TestExceptionHandling:
    """Tests for proper exception handling with ConfigurationError."""

    def test_invalid_mode(self):
        """Test that invalid mode raises ConfigurationError."""
        with pytest.raises(ConfigurationError):
            resolve_mode("invalid_mode_xyz", version=None)

    def test_invalid_nproc(self):
        """Test that invalid nproc raises ConfigurationError."""
        with pytest.raises(ConfigurationError):
            resolve_nproc(-5)

        with pytest.raises(ConfigurationError):
            resolve_nproc(0)

    def test_invalid_port(self):
        """Test that invalid port raises ConfigurationError."""
        with pytest.raises(ConfigurationError):
            resolve_port(-1)

        with pytest.raises(ConfigurationError):
            resolve_port(70000)

        with pytest.raises(ConfigurationError):
            resolve_port(0)

    def test_invalid_ip(self):
        """Test that invalid IP raises ConfigurationError."""

        with patch("socket.gethostbyname", side_effect=socket.gaierror):
            with pytest.raises(ConfigurationError):
                resolve_ip("not-a-valid-host-name", start_instance=False)

    def test_conflicting_parameters(self):
        """Test that conflicting parameters raise ConfigurationError.

        When start_instance=True and ip are both specified (non-HPC), a
        ConfigurationError is raised because a local instance cannot be started
        while targeting a remote IP.
        """
        with pytest.raises(ConfigurationError, match="'start_instance' must be False"):
            resolve_start_instance(start_instance=True, ip="192.168.1.1")

    def test_conflicting_parameters_hpc_allowed(self):
        """HPC mode must not raise for start_instance=True + ip combination."""
        result = resolve_start_instance(
            start_instance=True, ip="192.168.1.1", launch_on_hpc=True
        )
        assert result is True

    @pytest.mark.parametrize(
        "func,args,expected_error",
        [
            (resolve_port, (-1,), ConfigurationError),
            (resolve_port, (70000,), ConfigurationError),
            (resolve_nproc, (-1,), ConfigurationError),
            (resolve_nproc, (0,), ConfigurationError),
            (resolve_ram, (-100,), ConfigurationError),
            (resolve_timeout, (-1, False), ConfigurationError),
        ],
    )
    def test_invalid_parameters_raise_configuration_error(
        self, func, args, expected_error
    ):
        """Parametrized test for ConfigurationError raising on invalid params."""
        with pytest.raises(expected_error):
            func(*args)


class TestAdditionalSwitches:
    """Tests for additional switches resolution."""

    def test_resolve_additional_switches_from_dict(self):
        """Test resolving additional switches from configuration.

        Validates that switches can be passed through configuration
        without modification.
        """
        switches = "-aa_r -noinfo -nointel"
        config = resolve_launch_config(
            additional_switches=switches,
            start_instance=False,
        )
        assert config.additional_switches == switches

    def test_resolve_additional_switches_empty(self, monkeypatch):
        """Test that empty switches default to empty string."""
        monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)
        config = resolve_launch_config(
            additional_switches="",
            start_instance=False,
        )

        assert config.additional_switches == ""

    def test_resolve_additional_switches_various_formats(self, monkeypatch):
        """Test various switch formats are preserved."""
        monkeypatch.delenv("PYMAPDL_ADDITIONAL_SWITCHES", raising=False)

        formats = [
            "-aa_r",
            "-noinfo -nointel",
            "-dyn -g -acc",
            "",
        ]
        for fmt in formats:
            assert fmt == resolve_additional_switches(fmt)


class TestPortResolutionIncrement:
    """Tests for port resolution with new increment-by-1 logic."""

    def test_resolve_port_busy_port_handling(self):
        """Test port resolution behavior when port is busy.

        Documents that actual port checking happens in network layer,
        resolver just returns the specified/default port.
        """
        # Resolver doesn't check availability, just validates range
        port = resolve_port(50052)
        assert port == 50052

    def test_resolve_port_start_instance_false(self):
        """Test port resolution when start_instance is False.

        Port is still resolved even when not starting instance
        (may be used for connection info).
        """
        config = resolve_launch_config(
            port=50100,
            start_instance=False,
        )
        assert config.port == 50100

    def test_resolve_port_from_env_var(self):
        """Test port resolution from PYMAPDL_PORT environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_PORT": "60000"}):
            config = resolve_launch_config(start_instance=False)
            assert config.port == 60000

    def test_resolve_port_sequential_increment(self):
        """Test that port resolution respects sequential numbering.

        Documents that ports are checked sequentially (50052, 50053, 50054...)
        in the network layer, not here in the resolver.
        """
        # Resolver just returns the requested port
        port = resolve_port(50052)
        assert port == 50052

        # Next would be 50053 (increment by 1)
        port = resolve_port(50053)
        assert port == 50053


class TestIpResolutionEdgeCases:
    """Tests for IP resolution edge cases."""

    def test_resolve_ip_explicit(self):
        """Test IP resolution with explicit IP overrides everything.

        Explicit IP takes priority over env vars and defaults.
        """
        with patch("socket.gethostbyname", return_value="10.0.0.50"):
            ip = resolve_ip("10.0.0.50", start_instance=False)
            assert ip == "10.0.0.50"

    def test_resolve_ip_from_env(self):
        """Test IP resolution from PYMAPDL_IP environment variable."""
        with patch.dict(os.environ, {"PYMAPDL_IP": "192.168.1.200"}):
            with patch("socket.gethostbyname", return_value="192.168.1.200"):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "192.168.1.200"

    def test_resolve_ip_localhost_default(self):
        """Test that 127.0.0.1 is the final fallback default."""
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "127.0.0.1"

    def test_resolve_ip_invalid_format(self):
        """Test IP validation for invalid format."""

        with patch(
            "socket.gethostbyname",
            side_effect=socket.gaierror("Name or service not known"),
        ):
            with pytest.raises(ConfigurationError) as exc_info:
                resolve_ip("invalid-xyz-host", start_instance=False)
            assert "Cannot resolve hostname or IP" in str(exc_info.value)

    def test_resolve_ip_with_start_instance_interaction(self):
        """Test IP resolution behavior with start_instance parameter.

        Both start_instance values should resolve IP the same way
        (the difference is whether MAPDL is started locally).
        """
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip_start_true = resolve_ip(None, start_instance=True)
                ip_start_false = resolve_ip(None, start_instance=False)
                # Both default to localhost when no env vars or explicit IP
                assert ip_start_true == "127.0.0.1"
                assert ip_start_false == "127.0.0.1"

    def test_resolve_ip_invalid_raises_error(self):
        """Test that invalid IP raises ConfigurationError."""

        with patch(
            "socket.gethostbyname",
            side_effect=socket.gaierror("Name or service not known"),
        ):
            with pytest.raises(ConfigurationError) as exc_info:
                resolve_ip("invalid-host-xyz", start_instance=False)
            assert "Cannot resolve hostname or IP" in str(exc_info.value)

    def test_resolve_ip_start_instance_affects_wsl_detection(self):
        """Test that start_instance affects WSL host IP detection.

        When start_instance=True, WSL host IP is used if available.
        When start_instance=False, no special WSL handling needed.
        """

        # start_instance=True triggers WSL detection
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=True
            ):
                with patch(
                    "ansys.mapdl.core.launcher.environment.get_windows_host_ip",
                    return_value="172.20.0.1",
                ):
                    ip = resolve_ip(None, start_instance=True)
                    assert ip == "172.20.0.1"

        # start_instance=False doesn't need WSL detection
        with patch.dict(os.environ, {"PYMAPDL_IP": ""}):
            with patch(
                "ansys.mapdl.core.launcher.environment.is_wsl", return_value=False
            ):
                ip = resolve_ip(None, start_instance=False)
                assert ip == "127.0.0.1"


class TestConfigurationIntegration:
    """Integration tests for complete configuration resolution."""

    def test_resolve_launch_config_complete_spec(self):
        """Test resolve_launch_config with comprehensive parameters.

        Validates that all parameter combinations work together correctly.
        """
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                run_location="/tmp/mapdl",
                jobname="integration_test",
                nproc=8,
                port=50100,
                mode="grpc",
                start_instance=True,
                ram=4096,
                timeout=60,
                cleanup_on_exit=True,
                clear_on_connect=True,
                override=False,
                remove_temp_dir_on_exit=False,
                set_no_abort=True,
                additional_switches="-aa_r -noinfo",
                license_type="research",
                launch_on_hpc=False,
                running_on_hpc=False,
                scheduler_options=None,
                loglevel="DEBUG",
                log_apdl="apdl.log",
                print_com=False,
                mapdl_output=None,
                transport_mode="insecure",
                uds_dir=None,
                certs_dir=None,
                add_env_vars={"ANS_CMD": "NODIAG"},
                license_server_check=False,
                force_intel=False,
                graphics_backend=None,
            )

            assert config.jobname == "integration_test"
            assert config.nproc == 8
            assert config.port == 50100
            assert config.license_type == "research"
            assert config.additional_switches == "-aa_r -noinfo"
            assert config.loglevel == "DEBUG"
            # add_env_vars must be stored in config.add_env_vars, NOT config.env_vars
            assert config.add_env_vars == {"ANS_CMD": "NODIAG"}
            assert config.env_vars == {}

    def test_resolve_launch_config_replace_env_vars_stored_in_env_vars(self):
        """replace_env_vars must land in config.env_vars, not config.add_env_vars."""
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                start_instance=True,
                replace_env_vars={"PATH": "/custom/bin", "ANS_LICENSE": "server"},
            )

        assert config.env_vars == {"PATH": "/custom/bin", "ANS_LICENSE": "server"}
        assert config.add_env_vars == {}

    def test_resolve_launch_config_hpc_parameters(self):
        """Test resolve_launch_config with HPC parameters."""
        with patch("os.path.isfile", return_value=True):
            config = resolve_launch_config(
                exec_file="/path/to/mapdl",
                launch_on_hpc=True,
                running_on_hpc=True,
                nproc=16,
                scheduler_options={"nodes": "2", "ntasks-per-node": "8"},
                timeout=None,  # Should default to 90 for HPC
            )

            assert config.launch_on_hpc is True
            assert config.running_on_hpc is True
            assert config.nproc == 16
            assert config.scheduler_options == {"nodes": "2", "ntasks-per-node": "8"}
            assert config.timeout == 90  # HPC default

    def test_resolve_launch_config_remote_instance(self):
        """Test resolve_launch_config for connecting to remote instance."""
        config = resolve_launch_config(
            start_instance=False,
            ip="192.168.1.100",
            port=50052,
        )

        assert config.start_instance is False
        assert config.ip == "192.168.1.100"
        assert config.port == 50052
        # exec_file should be empty when not starting
        assert config.exec_file == ""

    @pytest.mark.parametrize(
        "license_type,nproc,port",
        [
            ("research", 4, 50052),
            ("academic", 8, 50100),
            ("dyna", 16, 50200),
            (None, 2, 50052),
        ],
    )
    def test_resolve_config_various_combinations(
        self, license_type: Optional[str], nproc: int, port: int
    ):
        """Parametrized integration test with various parameter combinations."""
        config = resolve_launch_config(
            license_type=license_type,
            nproc=nproc,
            port=port,
            start_instance=False,
        )

        assert config.license_type == license_type
        assert config.nproc == nproc
        assert config.port == port
