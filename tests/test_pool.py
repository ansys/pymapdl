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
from pathlib import Path
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from conftest import ON_LOCAL, has_dependency

if has_dependency("ansys-tools-common"):
    from ansys.tools.common.path import find_mapdl

    EXEC_FILE = find_mapdl()[0]

else:
    EXEC_FILE = os.environ.get("PYMAPDL_MAPDL_EXEC")

from ansys.mapdl.core import Mapdl, MapdlPool, examples
from ansys.mapdl.core.errors import MapdlRuntimeError, VersionError
from ansys.mapdl.core.launcher import LOCALHOST, MAPDL_DEFAULT_PORT
from ansys.mapdl.core.launcher.models import PortStatus
from conftest import QUICK_LAUNCH_SWITCHES, VALID_PORTS, NullContext, requires

# skip entire module unless HAS_GRPC
pytestmark = requires("grpc")

# Check env var
IGNORE_POOL = os.environ.get("IGNORE_POOL", "").upper() == "TRUE"


skip_if_ignore_pool = pytest.mark.skipif(
    IGNORE_POOL,
    reason="Ignoring Pool tests because of the IGNORE_POOL env var.",
)


MAPDL194PATH = "/usr/ansys_inc/v194/ansys/bin/mapdl"
skip_requires_194 = pytest.mark.skipif(
    not os.path.isfile(MAPDL194PATH), reason="Requires MAPDL 194"
)

TWAIT = 100
NPROC = 1


def patch_spawn_mapdl(*args, **kwargs):
    class MockedDict(dict):
        def join(self, *args, **kwargs):
            return self

    mock_thread = MockedDict()
    mock_thread["index"] = args[0]

    for key, val in kwargs.items():
        mock_thread[key] = val
    return mock_thread


class FakeMapdlInstance:
    """Minimal stand-in for a real MAPDL gRPC instance.

    Implements just enough of the interface used by
    :class:`~ansys.mapdl.core.pool.MapdlPool` (``exit``, ``prep7``,
    ``clear``, ``post1``, ``inquire``, ``locked``, ``busy``,
    ``exited``/``_exited``, ``port``) so the pool's spawn, monitor, heal,
    and timeout logic can be exercised without launching a real MAPDL
    process.
    """

    def __init__(self, port=None, run_location=None, **kwargs):
        self._port = port
        self.port = port
        self._path = run_location
        self.directory = run_location
        self.locked = False
        self.busy = False
        self._exited = False
        self._cleanup = False

    @property
    def exited(self):
        return self._exited

    def prep7(self):
        return "PREP7"

    def clear(self):
        pass

    def post1(self):
        pass

    def inquire(self, *args, **kwargs):
        return ""

    def exit(self, *args, **kwargs):
        self._exited = True


def fake_launch_mapdl(*args, **kwargs):
    """Stand-in for ``launch_mapdl`` that returns a :class:`FakeMapdlInstance`
    instead of starting a real MAPDL process."""
    return FakeMapdlInstance(
        port=kwargs.get("port"), run_location=kwargs.get("run_location")
    )


# A dummy path matching the ``vNNN/ansys`` pattern expected by the version
# check, so ``MapdlPool`` does not need a real MAPDL installation.
FAKE_EXEC_FILE = "/usr/ansys_inc/v242/ansys/bin/mapdl"


class TestMapdlPool:

    @pytest.fixture(scope="class")
    def pool_creator(self, tmpdir_factory):
        run_path = str(tmpdir_factory.mktemp("ansys_pool"))

        port = int(os.environ.get("PYMAPDL_PORT", 50056))

        if ON_LOCAL:
            mapdl_pool = MapdlPool(
                2,
                license_server_check=False,
                run_location=run_path,
                port=port,
                timeout=30,
                exec_file=EXEC_FILE,
                additional_switches=QUICK_LAUNCH_SWITCHES,
                nproc=NPROC,
                wait=True,  # make sure that the pool is ready before testing
                # Speeding up detection/restart of killed instances in the
                # tests below (default is 1.0s), since the actual restart
                # time is dominated by the real MAPDL launch anyway.
                monitor_refresh=0.1,
            )
        else:
            port2 = int(os.environ.get("PYMAPDL_PORT2", 50057))

            mapdl_pool = MapdlPool(
                2,
                license_server_check=False,
                start_instance=False,
                port=[port, port2],
                wait=True,
            )

        self._pool = mapdl_pool
        VALID_PORTS.extend(mapdl_pool._ports)

        yield mapdl_pool

        for each in mapdl_pool._ports:
            VALID_PORTS.remove(each)

        ##########################################################################
        # test exit
        mapdl_pool.exit(block=True)

        timeout = time.time() + TWAIT

        while len(mapdl_pool) != 0:
            time.sleep(0.1)
            if time.time() > timeout:
                raise TimeoutError(f"Failed to kill instance in {TWAIT} seconds")

        assert len(mapdl_pool) == 0

        # check it's been cleaned up
        if mapdl_pool[0] is not None:
            pth = mapdl_pool[0].directory
            if mapdl_pool._spawn_kwargs["remove_temp_dir_on_exit"]:
                assert not list(Path(pth).rglob("*.page*"))

    @pytest.fixture
    def pool(self, pool_creator):
        # Checks whether the pool is fine before testing
        pool_creator.wait_for_ready()
        return pool_creator

    @pytest.fixture
    def fake_pool(self, tmp_path):
        """A ``MapdlPool`` backed by :class:`FakeMapdlInstance` objects.

        This exercises the pool's spawn/monitor/heal/timeout logic
        without launching real MAPDL processes, so tests using it run
        fast and do not require a MAPDL installation.
        """
        with patch("ansys.mapdl.core.pool.launch_mapdl", fake_launch_mapdl):
            mapdl_pool = MapdlPool(
                2,
                run_location=str(tmp_path),
                # A port per instance is required here: if the 'PYMAPDL_IP'
                # env var is set (for example on remote CI runs), a single
                # int port would fail MapdlPool's ip/port validation, which
                # requires as many ports as instances when 'ip' is a string.
                port=[51100, 51101],
                exec_file=FAKE_EXEC_FILE,
                start_instance=True,
                wait=True,
                progress_bar=False,
                # Fast detection/restart of "killed" fake instances.
                monitor_refresh=0.02,
            )

            yield mapdl_pool

            mapdl_pool.exit(block=True)

    @requires("local")
    def test_invalid_exec(self, monkeypatch):
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_MAPDL_EXEC", raising=False)

        with pytest.raises(VersionError):
            MapdlPool(
                4,
                nproc=NPROC,
                exec_file="/usr/ansys_inc/v194/ansys/bin/mapdl",
                additional_switches=QUICK_LAUNCH_SWITCHES,
            )

    def test_heal(self, fake_pool):
        # Uses a pool of fake (non-MAPDL) instances so the heal logic can
        # be tested without launching real MAPDL processes.
        pool = fake_pool
        pool_sz = len(pool)
        pool_names = pool._names  # copy pool names

        # Killing one instance
        pool[0].exit()

        timeout = time.time() + 5
        while len(pool) < pool_sz:
            time.sleep(0.01)
            if time.time() > timeout:
                raise TimeoutError("Failed to restart instance in 5 seconds")

        assert pool._names == pool_names
        assert len(pool) == pool_sz
        pool._verify_unique_ports()

    @skip_if_ignore_pool
    @requires("local")
    def test_simple_map(self, pool):
        pool_sz = len(pool)
        _ = pool.map(lambda mapdl: mapdl.prep7())
        assert len(pool) == pool_sz

    @pytest.mark.flaky(reruns=1)
    def test_map_timeout(self, fake_pool):
        # Uses a pool of fake (non-MAPDL) instances: since func() runs
        # instantly against the fake, the only wall-clock time spent is
        # the (small) sleep durations below plus the fast fake restart.
        pool = fake_pool
        pool_sz = len(pool)

        def func(mapdl, tsleep):
            mapdl.clear()
            mapdl.prep7()
            time.sleep(tsleep)
            mapdl.post1()
            return tsleep

        timeout = 0.2
        times = np.array([0, 0.05, 0.3, 0.5])
        output = pool.map(func, times, timeout=timeout, wait=True)

        assert len(output) == (times < timeout).sum()

        # the timeout option kills the MAPDL instance when we reach the timeout.
        # Let's wait for the pool to heal before continuing
        pool.wait_for_ready(5)
        assert len(pool) == pool_sz

    def test_map_close_when_finished_logs_exit_error(self, fake_pool):
        pool = fake_pool
        for instance in pool:
            instance.exit = MagicMock(side_effect=RuntimeError("exit failed"))

        with patch("ansys.mapdl.core.pool.LOG") as mock_log:
            pool.map(
                lambda mapdl, x: x,
                [1, 2],
                close_when_finished=True,
                progress_bar=False,
            )

        messages = [call.args[0] for call in mock_log.error.call_args_list]
        assert any("exit failed" in message for message in messages)

    def test_next_available_raises_when_all_exited_without_restart(self, tmp_path):
        with patch("ansys.mapdl.core.pool.launch_mapdl", fake_launch_mapdl):
            pool = MapdlPool(
                2,
                run_location=str(tmp_path),
                port=[51100, 51101],
                exec_file=FAKE_EXEC_FILE,
                start_instance=True,
                wait=True,
                progress_bar=False,
                restart_failed=False,
            )
        for instance in pool._instances:
            instance.exit()

        # Run in a thread so a hang fails this test instead of the session.
        errors = []

        def call():
            try:
                pool.next_available()
            except MapdlRuntimeError as e:
                errors.append(e)

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        thread.join(5)
        hung = thread.is_alive()
        if hung:
            # Release the busy loop so it does not starve the test report.
            pool._instances[0]._exited = False
            thread.join(5)
        assert not hung, "next_available() hung"
        assert "No MAPDL instances" in str(errors[0])

    def test_next_available_timeout(self, fake_pool):
        for instance in fake_pool:
            instance.locked = True

        start = time.time()
        with pytest.raises(TimeoutError):
            fake_pool.next_available(timeout=0.3)
        assert time.time() - start < 3

    @pytest.mark.parametrize("mode", ["two_maps", "map_and_next"])
    def test_concurrent_takers_never_share_an_instance(self, fake_pool, mode):
        pool = fake_pool
        runs, tasks = 100, 20
        guard = threading.Lock()
        holders = {}
        overlaps = [0]

        def use(mapdl, x=None):
            with guard:
                holders[id(mapdl)] = holders.get(id(mapdl), 0) + 1
                if holders[id(mapdl)] > 1:
                    overlaps[0] += 1
            time.sleep(0.0005)
            with guard:
                holders[id(mapdl)] -= 1
            return x

        def one_map():
            pool.map(use, range(tasks), progress_bar=False, wait=True)

        def next_loop():
            for _ in range(tasks):
                with pool.next() as mapdl:
                    use(mapdl)

        second = one_map if mode == "two_maps" else next_loop
        old = sys.getswitchinterval()
        # Forces frequent thread switches so the race shows up reliably.
        sys.setswitchinterval(1e-6)
        try:
            for _ in range(runs):
                threads = [threading.Thread(target=f) for f in (one_map, second)]
                [t.start() for t in threads]
                [t.join() for t in threads]
        finally:
            sys.setswitchinterval(old)

        assert overlaps[0] == 0, f"{overlaps[0]} tasks shared an instance"

    def test_map_without_iterable_locks_each_instance(self, fake_pool):
        pool = fake_pool
        seen = []

        def use(mapdl):
            seen.append(mapdl.locked)

        pool.map(use, progress_bar=False, wait=True)

        assert seen == [True] * len(pool)
        assert not any(each.locked for each in pool._instances)

    def test_map_without_iterable_waits_for_held_instance(self, fake_pool):
        pool = fake_pool
        ran_on = []

        with pool.next() as held:
            pool.map(lambda m: ran_on.append(m), progress_bar=False, wait=False)
            time.sleep(0.2)
            assert held not in ran_on
            assert held.locked

        deadline = time.time() + 5
        while len(ran_on) < len(pool) and time.time() < deadline:
            time.sleep(0.01)
        assert held in ran_on

    def test_exit_during_respawn_does_not_orphan_instance(self, fake_pool):
        pool = fake_pool
        launch_started = threading.Event()
        release_launch = threading.Event()
        launched = []

        def slow_launch_mapdl(*args, **kwargs):
            launch_started.set()
            release_launch.wait(5)
            instance = fake_launch_mapdl(*args, **kwargs)
            launched.append(instance)
            return instance

        with patch("ansys.mapdl.core.pool.launch_mapdl", slow_launch_mapdl):
            pool[0].exit()
            assert launch_started.wait(5)

            # Release the launch only while exit(block=True) is waiting, so
            # it must wait for the in-flight spawn to clean up.
            threading.Timer(0.2, release_launch.set).start()
            pool.exit(block=True)

            assert release_launch.is_set()
            assert launched and launched[0].exited
            assert pool._instances[0] is None
            assert pool._spawning_i == 0

    def test_spawn_after_exit_cleans_up_on_exit_error(self, fake_pool):
        pool = fake_pool
        pool.exit(block=True)

        def failing_exit_launch(*args, **kwargs):
            instance = fake_launch_mapdl(*args, **kwargs)
            instance.exit = MagicMock(side_effect=RuntimeError("exit failed"))
            return instance

        # Simulates a spawn that passed the initial ``_active`` check right
        # before exit() ran.
        pool._active = True

        def launch_then_exit_pool(*args, **kwargs):
            pool._active = False
            return failing_exit_launch(*args, **kwargs)

        with (
            patch("ansys.mapdl.core.pool.launch_mapdl", launch_then_exit_pool),
            patch("ansys.mapdl.core.pool.LOG") as mock_log,
        ):
            pool._spawn_mapdl(0, port=51100, name="late").join(5)

        messages = [str(call.args[0]) for call in mock_log.error.call_args_list]
        assert any("exit failed" in message for message in messages)
        assert pool._instances[0] is None
        assert pool._spawning_i == 0
        assert not pool._spawn_threads

    def test_spawn_after_exit_does_not_launch(self, fake_pool):
        pool = fake_pool
        pool.exit(block=True)

        launch = MagicMock(side_effect=fake_launch_mapdl)
        with patch("ansys.mapdl.core.pool.launch_mapdl", launch):
            pool._spawn_mapdl(0, port=51100, name="late").join(5)

        launch.assert_not_called()
        assert pool._spawning_i == 0
        assert not pool._spawn_threads

    def test_respawn_balances_spawning_counter(self, fake_pool):
        pool = fake_pool
        old = pool._instances[0]
        old.exit()

        timeout = time.time() + 5
        while pool._instances[0] is old or pool._spawning_i != 0:
            time.sleep(0.01)
            assert time.time() < timeout, "respawn did not settle"

        assert pool._spawning_i == 0

    def test_exit_between_active_check_and_store_does_not_orphan(self, fake_pool):
        pool = fake_pool
        launched = []

        def recording_launch_mapdl(*args, **kwargs):
            instance = fake_launch_mapdl(*args, **kwargs)
            launched.append(instance)
            return instance

        class ExitBeforeStore(list):
            def __setitem__(self, index, value):
                if launched and value is launched[0] and pool._active:
                    pool.exit(block=True)
                super().__setitem__(index, value)

        pool._instances = ExitBeforeStore(pool._instances)

        with patch("ansys.mapdl.core.pool.launch_mapdl", recording_launch_mapdl):
            pool[0].exit()

            timeout = time.time() + 5
            while not (launched and launched[0].exited):
                time.sleep(0.01)
                if time.time() > timeout:
                    break

        assert launched and launched[0].exited

    @skip_if_ignore_pool
    @requires("local")
    def test_simple(self, pool):
        pool_sz = len(pool)

        def func(mapdl):
            mapdl.clear()
            return True

        outs = pool.map(func, wait=True)
        assert len(outs) == len(pool)
        assert len(pool) == pool_sz

    @skip_if_ignore_pool
    @requires("local")
    def test_batch(self, pool):
        input_files = [examples.vmfiles["vm%d" % i] for i in range(1, len(pool) + 1)]
        outputs = pool.run_batch(input_files)
        assert len(outputs) == len(input_files)

    @skip_if_ignore_pool
    @requires("local")
    def test_map(self, pool):
        completed_indices = []

        def func(mapdl, input_file, index):
            mapdl.clear()
            output = mapdl.input(input_file)
            completed_indices.append(index)
            return mapdl.parameters.routine

        inputs = [(examples.vmfiles["vm%d" % i], i) for i in range(1, len(pool) + 1)]
        outputs = pool.map(func, inputs, wait=True)

        assert len(outputs) == len(inputs)

    @skip_if_ignore_pool
    @requires("local")
    @requires("local")
    def test_abort(self, pool, tmpdir):
        pool_sz = len(pool)  # initial pool size

        old_paths = [mapdl.directory for mapdl in pool]

        tmp_file = str(tmpdir.join("woa.inp"))
        with open(tmp_file, "w") as f:
            f.write("EXIT")

        input_files = [examples.vmfiles["vm%d" % i] for i in range(1, 11)]
        input_files += [tmp_file]

        outputs = pool.run_batch(input_files)
        assert len(outputs) == len(input_files)

        # ensure failed instance restarts
        pool.wait_for_ready(TWAIT)
        assert len(pool) == pool_sz

        # verify the temporary directory has been cleaned up for one of the instances
        for path in old_paths:
            path_deleted = os.path.isdir(path)
            if path_deleted:
                break

        assert path_deleted

    @skip_if_ignore_pool
    @requires("local")
    def test_directory_names_default(self, pool):
        dirs_path_pool = os.listdir(pool._root_dir)
        for i, _ in enumerate(pool._instances):
            assert pool._names(i) in dirs_path_pool
            assert f"Instance_{i}" in dirs_path_pool

    def test_directory_names_default_with_restart(self, fake_pool):
        # Uses a pool of fake (non-MAPDL) instances so the restart/heal
        # logic can be exercised without launching real MAPDL processes.
        pool = fake_pool

        pool[1].exit()
        pool.wait_for_ready(5)

        dirs_path_pool = os.listdir(pool._root_dir)

        # Making sure there are not extra instances
        assert len(dirs_path_pool) == len(pool)

        for i, _ in enumerate(pool._instances):
            assert pool._names(i) in dirs_path_pool
            assert f"Instance_{i}" in dirs_path_pool

    @skip_if_ignore_pool
    @requires("local")
    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_directory_names_custom_string(self, tmpdir):
        pool = MapdlPool(
            2,
            exec_file=EXEC_FILE,
            run_location=tmpdir,
            nproc=NPROC,
            names="my_instance",
            port=50056,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )
        dirs_path_pool = os.listdir(pool._root_dir)
        time.sleep(2)
        assert all(["my_instance" in each for each in dirs_path_pool])

    @skip_if_ignore_pool
    @requires("local")
    @patch("ansys.mapdl.core.pool.launch_mapdl", lambda *args, **kwargs: kwargs)
    @patch(
        "ansys.mapdl.core.pool.MapdlPool.is_initialized", lambda *args, **kwargs: True
    )
    @patch(
        "ansys.mapdl.core.pool.MapdlPool._verify_unique_ports",
        lambda *args, **kwargs: None,
    )
    @patch(
        "ansys.mapdl.core.pool.MapdlPool.__del__",
        lambda *args, **kwargs: None,
    )
    @patch(
        "ansys.mapdl.core.pool.MapdlPool.exit",
        lambda *args, **kwargs: None,
    )
    def test_directory_names_function(self, tmpdir):
        def myfun(i):
            if i == 0:
                return "instance_zero"
            elif i == 1:
                return "instance_one"
            else:
                return "Other_instance"

        pool = MapdlPool(
            3,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            names=myfun,
            run_location=tmpdir,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=True,
            restart_failed=False,
        )

        dirs_path_pool = os.listdir(pool._root_dir)
        assert "instance_zero" in dirs_path_pool
        assert "instance_one" in dirs_path_pool
        assert "Other_instance" in dirs_path_pool

        pool.exit()
        del pool

    def test_num_instances(self):
        with pytest.raises(ValueError, match="least 1 instance"):
            pool = MapdlPool(
                0,
                exec_file=EXEC_FILE,
                nproc=NPROC,
                additional_switches=QUICK_LAUNCH_SWITCHES,
            )

    @skip_if_ignore_pool
    @requires("local")
    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_only_one_instance(self):
        pool_ = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        pool_sz = len(pool_)
        assert len([each["ip"] for each in pool_._threads]) == 1
        assert len([each["port"] for each in pool_._threads]) == 1

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_ip(self, monkeypatch):
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        ips = ["127.0.0.1", "127.0.0.2", "127.0.0.3"]
        ports = [50083, 50100, 50898]
        pool_ = MapdlPool(
            3,
            ip=ips,
            port=ports,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        assert [each["start_instance"] for each in pool_._threads] == [
            False,
            False,
            False,
        ]
        assert [each["ip"] for each in pool_._threads] == ips
        assert [each["port"] for each in pool_._threads] == ports

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch("socket.gethostbyname", lambda *args, **kwargs: args[0])
    @pytest.mark.parametrize(
        "ip,expected", [("127.0.0.5", "127.0.0.5"), (None, "123.45.67.1")]
    )
    def test_ip_argument_beats_env_var(self, monkeypatch, ip, expected):
        monkeypatch.setenv("PYMAPDL_IP", "123.45.67.1")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)

        pool_ = MapdlPool(
            1,
            ip=ip,
            port=[50052],
            start_instance=False,
            wait=False,
            restart_failed=False,
        )

        assert [each["ip"] for each in pool_._threads] == [expected]

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch(
        "ansys.mapdl.core.pool.available_ports",
        lambda n, start: list(range(start, start + n)),
    )
    @pytest.mark.parametrize(
        "exec_file,expected",
        [
            (FAKE_EXEC_FILE, FAKE_EXEC_FILE),
            (None, "/ansys_inc/v222/ansys/bin/ansys222"),
        ],
    )
    def test_exec_file_argument_beats_env_var(self, monkeypatch, exec_file, expected):
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool_ = MapdlPool(
            2,
            exec_file=exec_file,
            start_instance=True,
            wait=False,
            restart_failed=False,
        )

        assert [each["exec_file"] for each in pool_._threads] == [expected, expected]

    @skip_if_ignore_pool
    @requires("local")
    def test_next(self, pool):
        # Check the instances are free
        for each_instance in pool:
            assert not each_instance.locked
            assert not each_instance._busy

        with pool.next() as mapdl:
            assert isinstance(mapdl, Mapdl)
            assert mapdl.locked
            assert mapdl._busy
            mapdl.prep7()

        for each_instance in pool:
            assert not each_instance.locked
            assert not each_instance._busy

    @skip_if_ignore_pool
    @requires("local")
    def test_next_with_returns_index(self, pool):
        # Check the instances are free
        for each_instance in pool:
            assert not each_instance.locked
            assert not each_instance._busy

        with pool.next(return_index=True) as (mapdl, index):
            assert isinstance(mapdl, Mapdl)
            assert isinstance(index, int)

            assert mapdl.locked
            assert mapdl._busy
            mapdl.prep7()

            assert mapdl == pool[index]

        for each_instance in pool:
            assert not each_instance.locked
            assert not each_instance._busy

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch("socket.gethostbyname", lambda *args, **kwargs: args[0])
    @patch(
        "ansys.mapdl.core.pool.check_port_status",
        lambda port, host="127.0.0.1": PortStatus(
            port=port, available=True, used_by_mapdl=False
        ),
    )
    def test_multiple_ips(self, monkeypatch):
        ips = [
            "123.45.67.1",
            "123.45.67.2",
            "123.45.67.3",
            "123.45.67.4",
            "123.45.67.5",
        ]

        monkeypatch.delenv("PYMAPDL_MAPDL_EXEC", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            ip=ips,
            wait=False,
            restart_failed=False,
        )

        assert [each["ip"] for each in pool._threads] == ips
        assert [each["port"] for each in pool._threads] == [
            50052 for i in range(len(ips))
        ]
        assert [each["start_instance"] for each in pool._threads] == [
            False for i in range(len(ips))
        ]
        assert [each["exec_file"] for each in pool._threads] == [
            None for i in range(len(ips))
        ]
        assert len(pool._threads) == len(ips)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch("socket.gethostbyname", lambda *args, **kwargs: args[0])
    @patch(
        "ansys.mapdl.core.pool.check_port_status",
        lambda port, host="127.0.0.1": PortStatus(
            port=port, available=True, used_by_mapdl=False
        ),
    )
    @pytest.mark.parametrize(
        "n_instances,ip,port,exp_n_instances,exp_ip,exp_port,context",
        [
            ## n_instances not set
            pytest.param(
                None,
                None,
                None,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="The number of instances could not be inferred "
                ),
            ),
            pytest.param(
                None,
                [],
                None,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="The number of instances could not be inferred "
                ),
            ),
            pytest.param(
                None,
                [],
                [],
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="The number of instances could not be inferred "
                ),
            ),
            pytest.param(None, [], 50052, 1, [LOCALHOST], [50052], NullContext()),
            pytest.param(
                None,
                None,
                [50052, 50053],
                2,
                [None, None],
                [50052, 50053],
                NullContext(),
            ),
            pytest.param(
                None,
                None,
                set(),
                None,
                None,
                None,
                pytest.raises(TypeError, match="Argument 'port' does not support"),
            ),
            pytest.param(
                None,
                "123.0.0.1",
                [50052, 50053, 50055],
                3,
                ["123.0.0.1", "123.0.0.1", "123.0.0.1"],
                [50052, 50053, 50055],
                NullContext(),
            ),
            pytest.param(
                None,
                "123.0.0.1",
                50052,
                1,
                ["123.0.0.1"],
                [50052],
                NullContext(),
            ),
            pytest.param(
                None,
                "123.0.0.1",
                None,
                1,
                ["123.0.0.1"],
                [MAPDL_DEFAULT_PORT],
                NullContext(),
            ),
            pytest.param(
                None,
                "123.0.0.1",
                [],
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="The number of ports should be higher than"
                ),
            ),
            pytest.param(
                None,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                None,
                3,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                [50052, 50052, 50052],
                NullContext(),
            ),
            pytest.param(
                None,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                50053,
                3,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                [50053, 50053, 50053],
                NullContext(),
            ),
            pytest.param(
                None,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                [50052, 50053],
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="should be the same as the number of IPs"
                ),
            ),
            pytest.param(
                None,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                [50052, 50053, 50053],
                3,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3"],
                [50052, 50053, 50053],
                NullContext(),
            ),
            pytest.param(
                None,
                set(),
                None,
                None,
                None,
                None,
                pytest.raises(TypeError, match="Argument 'ip' does not support"),
            ),
            ## n_instances set
            # ip is none
            pytest.param(
                {},
                None,
                None,
                None,
                None,
                None,
                pytest.raises(
                    TypeError, match="Only integers are allowed for 'n_instances'"
                ),
            ),
            pytest.param(
                0,
                None,
                None,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="Must request at least 1 instance to create"
                ),
            ),
            pytest.param(
                2,
                None,
                None,
                2,
                [None, None],
                [MAPDL_DEFAULT_PORT, MAPDL_DEFAULT_PORT + 1],
                NullContext(),
            ),
            pytest.param(
                3,
                None,
                None,
                3,
                [None, None, None],
                [MAPDL_DEFAULT_PORT, MAPDL_DEFAULT_PORT + 1, MAPDL_DEFAULT_PORT + 2],
                NullContext(),
            ),
            pytest.param(
                3,
                None,
                50053,
                3,
                [None, None, None],
                [50053, 50053 + 1, 50053 + 2],
                NullContext(),
            ),
            pytest.param(
                3,
                None,
                [50052, 50053],
                None,
                None,
                None,
                pytest.raises(
                    ValueError,
                    match="If using 'n_instances' and 'port' without multiple 'ip'",
                ),
            ),
            pytest.param(
                3,
                None,
                [50052, 50053, 50054],
                3,
                [None, None, None],
                [50052, 50053, 50054],
                NullContext(),
            ),
            pytest.param(
                3,
                None,
                set(),
                None,
                None,
                None,
                pytest.raises(
                    TypeError,
                    match="Argument 'port' does not support this type of argument",
                ),
            ),
            # ip is string
            pytest.param(
                3,
                "123.0.0.1",
                None,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="If using 'n_instances' and only one 'ip'"
                ),
            ),
            pytest.param(
                3,
                "123.0.0.1",
                50053,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="If using 'n_instances' and only one 'ip'"
                ),
            ),
            pytest.param(
                3,
                "123.0.0.1",
                [50053, 50052],
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="If using 'n_instances' and only one 'ip'"
                ),
            ),
            pytest.param(
                3,
                "123.0.0.1",
                [50053, 50052, 50054],
                3,
                ["123.0.0.1", "123.0.0.1", "123.0.0.1"],
                [50053, 50052, 50054],
                NullContext(),
            ),
            # ip is list
            pytest.param(
                3,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                None,
                None,
                None,
                None,
                pytest.raises(
                    ValueError, match="should be the same as the number of instances"
                ),
            ),
            pytest.param(
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                None,
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                [
                    MAPDL_DEFAULT_PORT,
                    MAPDL_DEFAULT_PORT,
                    MAPDL_DEFAULT_PORT,
                    MAPDL_DEFAULT_PORT,
                ],
                NullContext(),
            ),
            pytest.param(
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                50053,
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                [50053, 50053, 50053, 50053],
                NullContext(),
            ),
            pytest.param(
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                [50053, 50054],
                None,
                None,
                None,
                pytest.raises(
                    ValueError,
                    match="you should provide as many ports as number of instances",
                ),
            ),
            pytest.param(
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                [50055] * 4,
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                [50055] * 4,
                NullContext(),
            ),
            pytest.param(
                4,
                ["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"],
                set(),
                None,
                None,
                None,
                pytest.raises(
                    TypeError, match="Argument 'port' does not support this type of"
                ),
            ),
            # ip type is not allowed
            pytest.param(
                4,
                set(),
                None,
                None,
                None,
                None,
                pytest.raises(
                    TypeError, match="Argument 'ip' does not support this type of"
                ),
            ),
        ],
    )
    def test_ip_port_n_instance(
        self,
        monkeypatch,
        n_instances,
        ip,
        port,
        exp_n_instances,
        exp_ip,
        exp_port,
        context,
    ):
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)
        monkeypatch.delenv("PYMAPDL_PORT", raising=False)
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")

        with context:
            pool = MapdlPool(
                n_instances=n_instances,
                ip=ip,
                port=port,
                wait=False,
                restart_failed=False,
            )

            ips = [each["ip"] for each in pool._threads]
            ports = [each["port"] for each in pool._threads]
            exec_files = [each["exec_file"] for each in pool._threads]

            assert len(pool._threads) == exp_n_instances
            assert len(ips) == exp_n_instances
            assert len(ports) == exp_n_instances
            assert ips == exp_ip
            assert ports == exp_port
            assert exec_files == [
                "/ansys_inc/v222/ansys/bin/ansys222" for i in range(exp_n_instances)
            ]

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch(
        "ansys.mapdl.core.pool.available_ports",
        lambda n, start: list(range(start, start + n)),
    )
    def test_increase_default(self, monkeypatch):
        """Test increasing pool by default (1 instance)"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            2,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        initial_count = pool._n_instances
        assert initial_count == 2

        pool.increase()

        assert pool._n_instances == 3
        assert len(pool._instances) == 3

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch(
        "ansys.mapdl.core.pool.available_ports",
        lambda n, start: list(range(start, start + n)),
    )
    def test_increase_multiple(self, monkeypatch):
        """Test increasing pool by multiple instances"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        initial_count = pool._n_instances
        assert initial_count == 1

        pool.increase(3)

        assert pool._n_instances == 4
        assert len(pool._instances) == 4

    @patch(
        "ansys.mapdl.core.pool.check_port_status",
        lambda port, host="127.0.0.1": PortStatus(
            port=port, available=True, used_by_mapdl=False
        ),
    )
    def test_available_ports_never_returns_a_port_twice(self):
        """Two pools started in one process must not get the same ports."""
        from ansys.mapdl.core.pool import available_ports

        assert available_ports(2, 60200) == [60200, 60201]
        assert available_ports(2, 60200) == [60202, 60203]

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch(
        "ansys.mapdl.core.pool.available_ports",
        lambda n, start: list(range(start, start + n)),
    )
    def test_increase_logs_instance_count(self, monkeypatch, caplog):
        """Test that the increase log message shows the number of instances"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        caplog.set_level("DEBUG", logger="pymapdl_global")
        pool.increase(3)

        assert "Increasing pool size by 3 instances" in caplog.messages

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_increase_invalid_type(self, monkeypatch):
        """Test that increase raises TypeError for non-integer input"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(TypeError, match="Argument 'n' must be an integer"):
            pool.increase("2")

        with pytest.raises(TypeError, match="Argument 'n' must be an integer"):
            pool.increase(2.5)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_increase_invalid_value(self, monkeypatch):
        """Test that increase raises ValueError for values < 1"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(ValueError, match="Must add at least 1 instance"):
            pool.increase(0)

        with pytest.raises(ValueError, match="Must add at least 1 instance"):
            pool.increase(-1)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_increase_remote_pool_error(self, monkeypatch):
        """Test that increase raises error for remote pools"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)

        pool = MapdlPool(
            1,
            ip="123.0.0.1",
            port=[50052],
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(
            ValueError,
            match="Cannot automatically increase pool when 'start_instance' is False",
        ):
            pool.increase()

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch("ansys.mapdl.core.pool.MapdlPool.exit")
    def test_reduce_default(self, mock_exit, monkeypatch):
        """Test reducing pool by default (1 instance)"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        # Create mock instances
        from ansys.mapdl.core.mapdl import MapdlBase

        mock_instances = []
        for i in range(3):
            mock_inst = MagicMock(spec=MapdlBase)
            mock_inst._exited = False
            mock_inst._port = 50052 + i
            mock_inst.exit = MagicMock()
            mock_instances.append(mock_inst)

        pool = MapdlPool(
            3,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        # Manually set instances for testing
        pool._instances = mock_instances[:]

        initial_count = pool._n_instances
        assert initial_count == 3

        pool.reduce()

        assert pool._n_instances == 2
        assert len(pool._instances) == 2

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_reduce_multiple(self, monkeypatch):
        """Test reducing pool by multiple instances"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        # Create mock instances
        from ansys.mapdl.core.mapdl import MapdlBase

        mock_instances = []
        for i in range(5):
            mock_inst = MagicMock(spec=MapdlBase)
            mock_inst._exited = False
            mock_inst._port = 50052 + i
            mock_inst.exit = MagicMock()
            mock_instances.append(mock_inst)

        pool = MapdlPool(
            5,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        # Manually set instances for testing
        pool._instances = mock_instances[:]

        initial_count = pool._n_instances
        assert initial_count == 5

        pool.reduce(3)

        assert pool._n_instances == 2
        assert len(pool._instances) == 2

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_reduce_to_zero_error(self, monkeypatch):
        """Test that reducing to 0 instances raises an error"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(
            ValueError, match="Cannot reduce pool to less than 1 instance"
        ):
            pool.reduce(1)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_reduce_to_negative_error(self, monkeypatch):
        """Test that reducing to negative instances raises an error"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            2,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(
            ValueError, match="Cannot reduce pool to less than 1 instance"
        ):
            pool.reduce(3)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_reduce_invalid_type(self, monkeypatch):
        """Test that reduce raises TypeError for non-integer input"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            3,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(TypeError, match="Argument 'n' must be an integer"):
            pool.reduce("1")

        with pytest.raises(TypeError, match="Argument 'n' must be an integer"):
            pool.reduce(1.5)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_reduce_invalid_value(self, monkeypatch):
        """Test that reduce raises ValueError for values < 1"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            3,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(ValueError, match="Must remove at least 1 instance"):
            pool.reduce(0)

        with pytest.raises(ValueError, match="Must remove at least 1 instance"):
            pool.reduce(-1)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    @patch("ansys.mapdl.core.pool.launch_mapdl")
    def test_add_existing_instance(self, mock_launch, monkeypatch):
        """Test adding an existing MAPDL instance to the pool"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        # Create a pool
        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        initial_count = pool._n_instances
        assert initial_count == 1

        # Create a mock MAPDL instance
        from ansys.mapdl.core.mapdl import MapdlBase

        mock_mapdl = MagicMock(spec=MapdlBase)
        mock_mapdl._exited = False
        mock_mapdl._port = 50053

        pool.add(mock_mapdl)

        assert pool._n_instances == 2
        assert len(pool._instances) == 2
        assert pool._instances[-1] == mock_mapdl
        assert mock_mapdl.on_pool is True

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_add_invalid_type(self, monkeypatch):
        """Test that add raises TypeError for non-MAPDL instance"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        with pytest.raises(
            TypeError, match="Argument 'mapdl' must be a MAPDL instance"
        ):
            pool.add("not a mapdl instance")

        with pytest.raises(
            TypeError, match="Argument 'mapdl' must be a MAPDL instance"
        ):
            pool.add(123)

    @patch("ansys.mapdl.core.pool.MapdlPool._spawn_mapdl", patch_spawn_mapdl)
    def test_add_exited_instance(self, monkeypatch):
        """Test that add raises ValueError for exited MAPDL instance"""
        monkeypatch.setenv("PYMAPDL_MAPDL_EXEC", "/ansys_inc/v222/ansys/bin/ansys222")
        monkeypatch.delenv("PYMAPDL_START_INSTANCE", raising=False)
        monkeypatch.delenv("PYMAPDL_IP", raising=False)

        pool = MapdlPool(
            1,
            exec_file=EXEC_FILE,
            nproc=NPROC,
            additional_switches=QUICK_LAUNCH_SWITCHES,
            wait=False,
            restart_failed=False,
        )

        # Create a mock exited MAPDL instance
        from ansys.mapdl.core.mapdl import MapdlBase

        mock_mapdl = MagicMock(spec=MapdlBase)
        mock_mapdl._exited = True

        with pytest.raises(ValueError, match="Cannot add an exited MAPDL instance"):
            pool.add(mock_mapdl)
