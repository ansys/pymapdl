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

"""This module is for threaded implementations of the mapdl interface"""

import os
import shutil
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Union
import warnings
import weakref

from ansys.mapdl.core import _HAS_ATC, _HAS_TQDM, LOG, launch_mapdl
from ansys.mapdl.core.constants import LOCALHOST, MAPDL_DEFAULT_PORT
from ansys.mapdl.core.errors import MapdlDidNotStart, MapdlRuntimeError, VersionError
from ansys.mapdl.core.launcher.config import resolve_start_instance
from ansys.mapdl.core.launcher.network import (
    check_port_status,
    release_port,
    reserve_port,
)
from ansys.mapdl.core.misc import (
    check_valid_ip,
    create_temp_dir,
    threaded,
    threaded_daemon,
)

if _HAS_ATC:
    from ansys.tools.common.path import get_mapdl_path, version_from_path

if _HAS_TQDM:
    from tqdm import tqdm

    DEFAULT_PROGRESS_BAR = True
else:
    DEFAULT_PROGRESS_BAR = False


def available_ports(n_ports: int, starting_port: int = MAPDL_DEFAULT_PORT) -> List[int]:
    """Reserve and return the first ``n_ports`` available ports from ``starting_port``.

    ``launch_mapdl`` releases each port once its instance is started.
    """

    LOG.debug(f"Getting {n_ports} available ports starting from {starting_port}.")
    port = starting_port
    ports: List[int] = []
    while port < 65536 and len(ports) < n_ports:
        if check_port_status(port).available and reserve_port(port):
            ports.append(port)
        port += 1

    if len(ports) < n_ports:
        for reserved in ports:
            release_port(reserved)
        raise MapdlRuntimeError(
            f"There are not {n_ports} available ports between {starting_port} and 65536"
        )

    LOG.debug(f"Retrieved the following available ports: {ports}")
    return ports


class MapdlPool:
    """Create a pool of MAPDL instances.

    .. note::
       Requires MAPDL 2020 R2 or later.

    Parameters
    ----------
    n_instances : int, optional
        Number of instances to create. This argument can be optional if the
        number of instances can be inferred from the ``ip`` and/or ``port``
        arguments. See these arguments documentation for more information.

    wait : bool, optional
        Wait for pool to be initialized.  Otherwise, pool will start
        in the background and all resources may not be available instantly.

    run_location : str, optional
        Base directory to create additional directories for each MAPDL
        instance.  Defaults to a temporary working directory.

    ip : str, list[str], optional
        IP address(es) to connect to where the MAPDL instances are running. You
        can use one IP, if you have multiple instances running on it, but in
        that case you must specify all the ports using the argument `port`.
        If using a list of IPs, the number of ports in 'port' argument should
        match the number of IPs.

    port : int, list[int], optional
        The ports where the MAPDL instances are started on or can be connected to.
        If you are connecting to a single remote instance (only one IP in ``ip``
        argument), you must specify a number of ports equal to the number of
        instances you want to connect to.
        If you are connecting to multiple instances (multiple IPs in ``ip``
        argument), the amount of ports, should match the number of IPs.

        If only one port is specified and you are starting the MAPDL instances
        locally (``start_instance`` is ``True``), this port is the port for the
        first instance. The rest of the instances ports are unitarian increments of
        port, as long as these ports are free from other processes usage.
        If you are not starting the MAPDL instances local, PyMAPDL does not check
        whether these ports are busy or not.
        Defaults to 50052.

    progress_bar : bool, optional
        Show a progress bar when starting the pool.  Defaults to
        ``True``.  Will not be shown when ``wait=False``.

    restart_failed : bool, optional
        Restarts any failed instances in the pool. Defaults to ``True``.

    remove_temp_dir_on_exit : bool, optional
        When ``run_location`` is ``None``, this launcher creates a new MAPDL
        working directory within the user temporary directory, obtainable with
        ``tempfile.gettempdir()``. When this parameter is
        ``True``, this directory will be deleted when MAPDL is exited. Default
        ``False``.
        If you change the working directory, PyMAPDL does not delete the original
        working directory nor the new one.

    names : str, Callable, optional
        You can specify the names of the directories where the instances are
        created. A string or a function (callable) that accepts an integer and
        return an string can be used.
        If you use a string, "_{i}" is appended to that string, where "i" is
        the index of each instance in the pool.
        By default, the instances directories are named as "Instances_{i}".

    override: bool, optional
        Attempts to delete the lock file at the run_location.
        Useful when a prior MAPDL session has exited prematurely and
        the lock file has not been deleted.

    start_instance : bool, optional
        Set it to ``False`` to make PyMAPDL to connect to remote instances instead
        of launching them. In that case, you need to supply the MAPDL instances
        ports as a list of ``int`` s.

    exec_file: str, optional
        The location of the MAPDL executable.  Will use the cached
        location when left at the default ``None``.

    monitor_refresh : float, optional
        How often, in seconds, the background monitoring thread checks
        for failed instances to restart them when ``restart_failed`` is
        ``True``. Defaults to ``1.0``. Lowering this value makes the pool
        detect and restart failed instances faster, at the cost of more
        frequent polling.

    **kwargs : dict, optional
        Additional keyword arguments. For a complete listing, see the
        description for the :func:`ansys.mapdl.core.launcher.launch_mapdl`
        method.

    Examples
    --------
    Simply create a pool of 10 instances to run in the temporary
    directory.

    >>> from ansys.mapdl.core import MapdlPool
    >>> pool = MapdlPool(10)
    Creating Pool: 100%|########| 10/10 [00:01<00:00,  1.43it/s]

    Create several instances with 1 CPU each running at the current
    directory within their own isolated directories.

    >>> import os
    >>> my_path = os.getcmd()
    >>> pool = MapdlPool(10, nproc=1, run_location=my_path)
    Creating Pool: 100%|########| 10/10 [00:01<00:00,  1.43it/s]

    Create a pool while specifying the MAPDL executable in Windows.

    >>> exec_file = 'C:/Program Files/ANSYS Inc/v212/ansys/bin/winx64/ANSYS212.exe'
    >>> pool = MapdlPool(10, exec_file=exec_file)
    Creating Pool: 100%|########| 10/10 [00:01<00:00,  1.43it/s]

    Create a pool while specifying the MAPDL executable in Linux.

    >>> exec_file = '/ansys_inc/v211/ansys/bin/ansys211'
    >>> pool = MapdlPool(10, exec_file=exec_file)
    Creating Pool: 100%|########| 10/10 [00:01<00:00,  1.43it/s]

    Create a pool of instances in multiple instances and with different ports:

    >>> pool = MapdlPool(ip=["123.0.0.1", "123.0.0.2", "123.0.0.3", "123.0.0.4"], port=[50052, 50053, 50055, 50060])
    Creating Pool: 100%|########| 4/4 [00:01<00:00,  1.23it/s]
    """

    def __init__(
        self,
        n_instances: Optional[int] = None,
        wait: bool = True,
        run_location: Optional[str] = None,
        ip: Optional[Union[str, List[str]]] = None,
        port: Union[int, List[int]] = MAPDL_DEFAULT_PORT,
        progress_bar: bool = DEFAULT_PROGRESS_BAR,
        restart_failed: bool = True,
        remove_temp_dir_on_exit: bool = True,
        names: Optional[str] = None,
        override=True,
        start_instance: Optional[bool] = None,
        exec_file: Optional[str] = None,
        timeout: int = 30,
        monitor_refresh: float = 1.0,
        **kwargs,
    ) -> None:
        """Initialize several instances of mapdl"""
        self._instances: List[None] = []
        self._n_instances = n_instances
        self._monitor_refresh = monitor_refresh

        if run_location is None:
            run_location = create_temp_dir()
        self._root_dir: str = run_location

        kwargs["remove_temp_dir_on_exit"] = remove_temp_dir_on_exit
        kwargs["mode"] = "grpc"
        self._spawn_kwargs: Dict[str, Any] = kwargs
        self._spawning_i: int = 0
        self._exiting_i: int = 0
        self._spawn_threads: set[threading.Thread] = set()
        self._claim_lock = threading.Lock()
        self._override = override

        # Getting IP from env var
        ip_env_var = os.environ.get("PYMAPDL_IP", "")
        if ip_env_var != "":
            if ip:
                warnings.warn(
                    "The env var 'PYMAPDL_IP' is set, hence the 'ip' argument is overwritten."
                )

            ip = ip_env_var
            LOG.debug(f"An IP ({ip}) has been set using 'PYMAPDL_IP' env var.")

        ip = None if ip == "" else ip  # Making sure the variable is not empty

        # Getting "start_instance" using "True" as default.
        if (ip is not None) and (start_instance is None):
            # An IP has been supplied. By default, 'start_instance' is equal
            # false, unless it is set through the env vars.
            start_instance = resolve_start_instance(False, None)
        else:
            start_instance = resolve_start_instance(start_instance, None)

        self._start_instance = start_instance
        LOG.debug(f"'start_instance' equals to '{start_instance}'")

        n_instances, ips, ports = self._set_n_instance_ip_port_args(
            n_instances, ip, port
        )

        # Update _n_instances with the resolved value
        self._n_instances = n_instances

        self._ips = ips
        LOG.debug(f"Using ports: {ports}")
        LOG.debug(f"Using IPs: {ips}")

        if not names:
            names = "Instance"

        if isinstance(names, str):
            self._names = lambda i: names + "_" + str(i)
        elif callable(names):
            self._names = names
        else:
            raise ValueError(
                "Only strings or functions are allowed in the argument 'name'."
            )

        # verify executable
        exec_file = os.getenv("PYMAPDL_MAPDL_EXEC", exec_file)

        if start_instance:
            exec_file = kwargs.get("exec_file", exec_file)

            if not exec_file:  # get default executable
                if _HAS_ATC:
                    exec_file = get_mapdl_path()
                else:
                    raise ValueError(
                        "Please use 'exec_file' argument to specify the location of the ansys installation.\n"
                        "Alternatively, PyMAPDL can detect your ansys installation if you install 'ansys-tools-common' library."
                    )

                if exec_file is None:
                    raise FileNotFoundError(
                        "Invalid exec_file path or cannot load cached "
                        "ansys path.  Enter one manually using "
                        "exec_file=<path to executable>"
                    )

            # Checking version
            if _HAS_ATC:
                if version_from_path("mapdl", exec_file) < 211:
                    raise VersionError("MapdlPool requires MAPDL 2021R1 or later.")

        self._exec_file = exec_file

        if (
            start_instance
            and self._root_dir is not None
            and not os.path.isdir(self._root_dir)
        ):
            os.makedirs(self._root_dir)

        self._instances = []
        self._active = True  # used by pool monitor

        pbar = None
        if wait and progress_bar:
            if not _HAS_TQDM:  # pragma: no cover
                raise ModuleNotFoundError(
                    "To use the keyword argument 'progress_bar', you need to have installed the 'tqdm' package. "
                    "To avoid this message you can set 'progress_bar=False'."
                )

            pbar = tqdm(total=n_instances, desc="Creating Pool")

        # initialize a list of dummy instances
        self._instances = [None for _ in range(n_instances)]

        # Converting ip or hostname to ip
        self._ips = [socket.gethostbyname(each) for each in self._ips]
        _ = [check_valid_ip(each) for each in self._ips]  # double check

        threads = [
            self._spawn_mapdl(
                i,
                ip=None if start_instance else ip,
                port=port,
                pbar=pbar,
                name=self._names(i),
                thread_name=self._names(i),
                start_instance=start_instance,
                exec_file=exec_file,
            )
            for i, (ip, port) in enumerate(zip(ips, ports))
        ]

        # Storing threads
        self._threads = threads

        if wait:
            [thread.join() for thread in self._threads]

            # make sure everything is ready
            n_instances_ready = 0
            time_end = time.time() + timeout
            while time_end > time.time():
                n_instances_ready = sum([each is not None for each in self._instances])

                if n_instances_ready == n_instances:
                    # Loaded
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError(
                    f"Only {n_instances_ready} of {n_instances} could be started after {timeout} seconds."
                )

            if pbar is not None:
                pbar.close()

        # monitor pool if requested
        if restart_failed:
            # This name is using the wrapped to specify the thread name
            self._pool_monitor_thread = self._monitor_pool(
                refresh=self._monitor_refresh, thread_name="Monitoring_Thread"
            )

        self._verify_unique_ports()

    @property
    def _spawning(self) -> bool:
        """Return true if spawning new MAPDL instance"""
        # Because spawning is threaded, we need to make sure we are approaching this
        # with counters instead of a bool.

        return self._spawning_i != 0

    @property
    def _exiting(self) -> bool:
        """Return true if exiting a MAPDL instance"""
        # Because exiting is threaded, we need to make sure we are approaching this
        # with counters instead of a bool.

        return self._exiting_i != 0

    @property
    def ready(self) -> bool:
        """Return true if all the instances are ready (not exited)"""
        return (
            sum([each is not None and not each._exited for each in self._instances])
            == self._n_instances
        )

    def wait_for_ready(self, timeout: Optional[int] = 180) -> bool:
        """Wait until pool is ready."""
        timeout_value = timeout if timeout is not None else 180
        timeout_ = time.time() + timeout_value
        while time.time() < timeout_:
            if self.ready:
                break
            time.sleep(0.1)
        else:
            raise TimeoutError(
                f"MapdlPool is not ready after waiting {timeout_value} seconds."
            )

    def _verify_unique_ports(self) -> None:
        if len(self._ports) != len(self):
            raise MapdlRuntimeError("MAPDLPool has overlapping ports")

    def map(
        self,
        func,
        iterable=None,
        progress_bar=DEFAULT_PROGRESS_BAR,
        close_when_finished=False,
        timeout=None,
        wait=True,
    ):
        """Run a function for each instance of mapdl within the pool.

        Parameters
        ----------
        func : function
            User function with an instance of ``mapdl`` as the first
            argument.  The remaining arguments should match the number
            of items in each iterable (if any).

        iterable : list, tuple, optional
            An iterable containing a set of arguments for ``func``.
            If None, will run ``func`` once for each instance of
            mapdl.

        progress_bar : bool, optional
            Show a progress bar when running the batch.  Defaults to
            ``True``.

        close_when_finished : bool, optional
            Exit the MAPDL instances when the pool is finished.
            Default ``False``.

        timeout : float, optional
            Maximum runtime in seconds for each iteration.  If
            ``None``, no timeout.  If specified, each iteration will
            be only allowed to run ``timeout`` seconds, and then
            killed and treated as a failure.

        wait : bool, optional
            Block execution until the batch is complete.  Default
            ``True``.

        Returns
        -------
        list
            A list containing the return values for ``func``.  Failed
            runs will not return an output.  Since the returns are not
            necessarily in the same order as ``iterable``, you may
            want to add some sort of tracker to the return of your
            user function``func``.

        Examples
        --------
        Run several input files while storing the final routine.  Note
        how the user function to be mapped must use ``mapdl`` as the
        first argument.  The function can have any number of
        additional arguments.

        >>> completed_indices = []
        >>> def func(mapdl, input_file, index):
                # input_file, index = args
                mapdl.clear()
                output = mapdl.input(input_file)
                completed_indices.append(index)
                return mapdl.parameters.routine
        >>> inputs = [(examples.vmfiles['vm%d' % i], i) for i in range(1, 10)]
        >>> output = pool.map(func, inputs, progress_bar=False, wait=True)
        ['Begin level',
         'Begin level',
         'Begin level',
         'Begin level',
         'Begin level',
         'Begin level',
         'Begin level',
         'Begin level',
         'Begin level']
        """

        # check if any instances are available
        if not len(self):
            # instances could still be spawning...
            if not all(v is None for v in self._instances):
                raise MapdlRuntimeError("No MAPDL instances available.")

        results = []

        if iterable is None:
            n = len(self)
        else:
            n = len(iterable)

        pbar = None
        if progress_bar:
            if not _HAS_TQDM:  # pragma: no cover
                raise ModuleNotFoundError(
                    f"To use the keyword argument 'progress_bar', you need to have installed the 'tqdm' package. "
                    "To avoid this message you can set 'progress_bar=False'."
                )

            pbar = tqdm(total=n, desc="MAPDL Running")

        # monitor thread
        @threaded_daemon
        def func_wrapper(obj, func, timeout, args=None, claim=False):
            """Expect obj to be an instance of Mapdl"""
            # Wait for this instance to be free, then lock it, so ``next()`` cannot share it.
            while claim:
                with self._claim_lock:
                    if not obj.locked:
                        obj.locked = True
                        break
                if obj._exited:
                    return
                time.sleep(0.01)

            complete = [False]

            # execution thread.
            @threaded_daemon
            def run():
                if args is not None:
                    if isinstance(args, (tuple, list)):
                        results.append(func(obj, *args))
                    else:
                        results.append(func(obj, args))
                else:
                    results.append(func(obj))
                complete[0] = True

            run_thread = run(thread_name="map.run")
            if timeout:
                tstart = time.time()
                while not complete[0]:
                    time.sleep(0.01)
                    if (time.time() - tstart) > timeout:
                        break

                if not complete[0]:
                    LOG.error("Killed instance due to timeout of %f seconds", timeout)
                    obj.exit()
            else:
                run_thread.join()
                if not complete[0]:
                    try:
                        obj.exit()
                    except MapdlRuntimeError:
                        LOG.warning(f"Unable to delete the object {obj}")

                    # ensure that the directory is cleaned up
                    if obj._cleanup:
                        # allow MAPDL to die
                        time.sleep(5)
                        if os.path.isdir(obj.directory):
                            try:
                                shutil.rmtree(obj.directory)
                            except OSError as e:
                                LOG.warning(
                                    f"Unable to remove directory at {obj.directory}:\n{e}"
                                )

            obj.locked = False
            if pbar:
                pbar.update(1)

        threads = []
        if iterable is None:
            # simply apply to all
            for instance in self._instances:
                if instance:
                    threads.append(func_wrapper(instance, func, timeout, claim=True))

            # wait for all threads to complete
            if wait:
                [thread.join() for thread in threads]

        else:
            threads = []
            for args in iterable:
                # grab the next available instance of mapdl
                instance = self._claim_next_available()
                threads.append(
                    func_wrapper(
                        instance, func, timeout, args, thread_name="Map_Thread"
                    )
                )

            if close_when_finished:
                # start closing any instances that are not in execution
                while not all(v is None for v in self._instances):
                    # grab the next available instance of mapdl and close it
                    instance, i = self._claim_next_available(return_index=True)
                    self._instances[i] = None

                    try:
                        self._exiting_i += 1
                        instance.exit()
                    except Exception as e:
                        LOG.error(
                            f"Failed to close instance due to:\n{e}", exc_info=True
                        )
                    finally:
                        self._exiting_i -= 1

            else:
                # wait for all threads to complete
                if wait:
                    [thread.join() for thread in threads]

        return results

    def run_batch(
        self,
        files,
        clear_at_start=True,
        progress_bar=DEFAULT_PROGRESS_BAR,
        close_when_finished=False,
        timeout=None,
        wait=True,
    ):
        """Run a batch of input files on the pool.

        Parameters
        ----------
        files : list
            List of input files to run.

        clear_at_start : bool, optional
            Clear MAPDL at the start of execution.  By default this is
            ``True``, and setting this to ``False`` may lead to
            instability.

        progress_bar : bool, optional
            Show a progress bar when starting the pool.  Defaults to
            ``True``.  Will not be shown when ``wait=False``

        progress_bar : bool, optional
            Show a progress bar when running the batch.  Defaults to
            ``True``.

        close_when_finished : bool, optional
            Exit the MAPDL instances when the pool is finished.
            Default ``False``.

        timeout : float, optional
            Maximum runtime in seconds for each iteration.  If
            ``None``, no timeout.  If specified, each iteration will
            be only allowed to run ``timeout`` seconds, and then
            killed and treated as a failure.

        wait : bool, optional
            Block execution until the batch is complete.  Default
            ``True``.

        Returns
        -------
        list
            List of text outputs from MAPDL for each batch run.  Not
            necessarily in the order of the inputs. Failed runs will
            not return an output.  Since the returns are not
            necessarily in the same order as ``iterable``, you may
            want to add some sort of tracker or note within the input files.

        Examples
        --------
        Run 20 verification files on the pool

        >>> from ansys.mapdl import examples
        >>> files = [examples.vmfiles['vm%d' % i] for i in range(1, 21)]
        >>> outputs = pool.run_batch(files)
        >>> len(outputs)
        20
        """
        # check all files exist before running
        for filename in files:
            if not os.path.isfile(filename):
                raise FileNotFoundError("Unable to locate file %s" % filename)

        def run_file(mapdl, input_file):
            if clear_at_start:
                mapdl.finish(mute=True)
                mapdl.clear(mute=True)
            return mapdl.input(input_file)

        return self.map(
            run_file,
            files,
            progress_bar=progress_bar,
            timeout=timeout,
            wait=wait,
            close_when_finished=close_when_finished,
        )

    class _mapdl_pool_ctx:
        """Provides the context manager for the ``MapdlPool`` class.

        This context manager sets the MAPDL instance as ``busy`` and ``locked`` when
        entering and then unsets the instance state when exiting.
        """

        def __init__(self, parent: "MapdlPool", return_index: bool = False):
            self._parent = weakref.ref(parent)
            self._instance = None
            self._return_index = return_index

        def __enter__(self):
            mapdl, i = self._parent()._claim_next_available(return_index=True)
            if self._return_index:
                self._index = i

            self._instance = mapdl
            mapdl._busy = True

            if self._return_index:
                return mapdl, i
            else:
                return mapdl

        def __exit__(self, *args):
            mapdl = self._instance
            mapdl.locked = False
            mapdl._busy = False

    def next(self, return_index: bool = False):
        """Return a context manager that returns available instances.

        This method manages the instance state (`locked` and `busy`) when the code enters
        and exits the code block.

        Parameters
        ----------
        return_index : bool, optional
            Whether to return the index along with the instance.  The default is ``False``.

        Returns
        -------
        ctx
            Context manager to manage ``MapdlPool`` instances.
        """
        return self._mapdl_pool_ctx(self, return_index)

    def next_available(
        self,
        return_index: bool = False,
        as_ctx: bool = False,
        timeout: Optional[float] = None,
    ):
        """Wait until an instance of MAPDL is available and return that instance.

        Parameters
        ----------
        return_index : bool, optional
            Return the index along with the instance.  Default ``False``.

        as_ctx : bool, optional
            Return a context manager instead of the instance.  Default ``False``.

        timeout : float, optional
            Maximum time in seconds to wait for an instance.  If ``None``
            (default), wait without limit.  Ignored when ``as_ctx=True``.

        Returns
        -------
        MapdlGrpc
            Instance of MAPDL.

        int
            Index within the pool of the instance of MAPDL.  By
            default this is not returned.

        Examples
        --------
        >>> mapdl = pool.next_available()
        >>> print(mapdl)
        Product:             Ansys Mechanical Enterprise
        MAPDL Version:       24.1
        ansys.mapdl Version: 0.68.dev0
        """
        if as_ctx:
            return self.next(return_index)
        else:
            return self._next_available(return_index, timeout=timeout)

    def _claim_next_available(self, return_index: bool = False):
        # Check and set ``locked`` under one lock so two threads never take the same instance.
        while True:
            instance, i = self._next_available(return_index=True)
            with self._claim_lock:
                if not instance.locked:
                    instance.locked = True
                    return (instance, i) if return_index else instance

    def _next_available(
        self, return_index: bool = False, timeout: Optional[float] = None
    ):
        deadline = None if timeout is None else time.time() + timeout
        # loop until the next instance is available
        while True:
            for i, instance in enumerate(self._instances):
                if not instance:  # if encounter placeholder
                    continue

                if not instance.locked and not instance._exited:
                    # any instance that is not running or exited
                    # should be available
                    if not instance.busy:
                        # double check that this instance is alive:
                        try:
                            instance.inquire("", "JOBNAME")
                        except MapdlRuntimeError:
                            instance.exit()
                            continue

                        if return_index:
                            return instance, i
                        else:
                            return instance

            can_restart = self._active and getattr(self, "_pool_monitor_thread", None)
            if not can_restart and not self._spawning:
                if all(each is None or each._exited for each in self._instances):
                    raise MapdlRuntimeError(
                        "No MAPDL instances available: all instances have exited "
                        "and the pool does not restart them."
                    )

            if deadline is not None and time.time() > deadline:
                raise TimeoutError(
                    f"No MAPDL instance became available within {timeout} seconds."
                )
            time.sleep(0.01)

    def __del__(self):
        self.exit()

    def exit(self, block=False):
        """Close out all instances in the pool.

        Parameters
        ----------
        block : bool, optional
            When ``True``, wait until all processes are closed before
            returning.  Default is ``False``.

        Examples
        --------
        >>> pool.exit()
        """
        self._active = False  # kills any active instance restart

        @threaded
        def threaded_exit(index, instance):
            if instance:
                self._exiting_i += 1
                try:
                    instance.exit()
                except MapdlRuntimeError as e:
                    LOG.warning(
                        f"Unable to exit instance {index} because of the following reason:\n{str(e)}"
                    )
                self._instances[index] = None
                LOG.debug(f"Exited instance: {instance}")
                self._exiting_i -= 1

        threads = []
        for i, instance in enumerate(self):
            threads.append(threaded_exit(i, instance))

        if block:
            [thread.join() for thread in threads]
            # In-flight spawns exit their own instance once they see ``_active``
            # is False; wait for them so no MAPDL outlives a blocking exit.
            # The monitor goes first because it can still start a spawn.
            # Skipped when called from the monitor or a spawn: the monitor joins
            # its spawn, so waiting on it from there would deadlock.
            monitor = getattr(self, "_pool_monitor_thread", None)
            current = threading.current_thread()
            if current is not monitor and current not in self._spawn_threads:
                if monitor:
                    monitor.join()
                for thread in list(self._spawn_threads):
                    thread.join()

    def increase(self, n: int = 1) -> None:
        """Add instances to the pool.

        Parameters
        ----------
        n : int, optional
            Number of instances to add. Default is 1.

        Raises
        ------
        ValueError
            If trying to increase pool when start_instance is False.

        Examples
        --------
        >>> pool = MapdlPool(2)
        >>> pool.increase()  # add 1 instance
        >>> pool.increase(2)  # add 2 more instances
        """
        if not isinstance(n, int):
            raise TypeError(
                f"Argument 'n' must be an integer, got {type(n).__name__} instead"
            )
        if n < 1:
            raise ValueError(f"Must add at least 1 instance. Got n={n}")

        # Runtime check for pool initialization (also helps mypy)
        if self._n_instances is None:
            raise RuntimeError("Pool must be initialized before calling increase()")

        if not self._start_instance:
            raise ValueError(
                "Cannot automatically increase pool when 'start_instance' is False. "
                "Use the 'add()' method to add existing MAPDL instances instead."
            )

        LOG.debug("Increasing pool size by {n} instances")

        # Determine starting index for new instances
        current_count = self._n_instances

        # Extend the instances list with None placeholders
        self._instances.extend([None for _ in range(n)])

        # Update the total count
        self._n_instances += n

        # Get available ports for new instances
        # Find the highest current port and start from there
        current_ports = [inst._port for inst in self if inst is not None]
        if current_ports:
            starting_port = max(current_ports) + 1
        else:
            starting_port = MAPDL_DEFAULT_PORT

        new_ports = available_ports(n, starting_port)

        # Spawn new instances
        threads = []
        for i in range(n):
            index = current_count + i
            port = new_ports[i]
            ip = None if self._start_instance else LOCALHOST

            thread = self._spawn_mapdl(
                index,
                ip=ip,
                port=port,
                name=self._names(index),
                thread_name=self._names(index),
                start_instance=self._start_instance,
                exec_file=self._exec_file,
            )
            threads.append(thread)

        # Wait for all threads to complete
        for thread in threads:
            thread.join()

        LOG.debug(f"Successfully increased pool size to {self._n_instances} instances")

    def reduce(self, n: int = 1) -> None:
        """Remove instances from the pool.

        Parameters
        ----------
        n : int, optional
            Number of instances to remove. Default is 1.

        Raises
        ------
        ValueError
            If trying to reduce to 0 or negative instances.

        Examples
        --------
        >>> pool = MapdlPool(3)
        >>> pool.reduce()  # remove 1 instance
        >>> pool.reduce(1)  # remove 1 more instance
        """
        if not isinstance(n, int):
            raise TypeError(
                f"Argument 'n' must be an integer, got {type(n).__name__} instead"
            )
        if n < 1:
            raise ValueError(f"Must remove at least 1 instance. Got n={n}")

        # Runtime check for pool initialization (also helps mypy)
        if self._n_instances is None:
            raise RuntimeError("Pool must be initialized before calling reduce()")

        if self._n_instances - n < 1:
            raise ValueError(
                f"Cannot reduce pool to less than 1 instance. "
                f"Current instances: {self._n_instances}, trying to remove: {n}"
            )

        LOG.debug(f"Reducing pool size by {n} instances")

        # Exit the last n instances
        instances_to_exit: List[tuple] = []
        for i in range(self._n_instances - 1, self._n_instances - n - 1, -1):
            instance = self._instances[i]
            if instance is not None:
                instances_to_exit.append((i, instance))

        # Exit instances in threads
        @threaded
        def threaded_exit(index, instance):
            self._exiting_i += 1
            try:
                instance.exit()
            except MapdlRuntimeError as e:
                LOG.warning(
                    f"Unable to exit instance {index} because of the following reason:\n{str(e)}"
                )
            self._instances[index] = None
            LOG.debug(f"Exited instance: {instance}")
            self._exiting_i -= 1

        threads = []
        for index, instance in instances_to_exit:
            threads.append(threaded_exit(index, instance))

        # Wait for all exits to complete
        for thread in threads:
            thread.join()

        # Remove the last n entries from instances list
        self._instances = self._instances[:-n]

        # Update the total count
        self._n_instances -= n

        LOG.debug(f"Successfully reduced pool size to {self._n_instances} instances")

    def add(self, mapdl) -> None:
        """Add an existing MAPDL instance to the pool.

        Parameters
        ----------
        mapdl : ansys.mapdl.core.Mapdl
            An existing MAPDL instance to add to the pool.

        Examples
        --------
        >>> from ansys.mapdl.core import launch_mapdl, MapdlPool
        >>> mapdl = launch_mapdl()
        >>> pool = MapdlPool(1)
        >>> pool.add(mapdl)
        """
        from ansys.mapdl.core.mapdl import MapdlBase

        if not isinstance(mapdl, MapdlBase):
            raise TypeError(
                f"Argument 'mapdl' must be a MAPDL instance, got {type(mapdl).__name__} instead"
            )

        if mapdl._exited:
            raise ValueError("Cannot add an exited MAPDL instance to the pool")

        # Runtime check for pool initialization (also helps mypy)
        if self._n_instances is None:
            raise RuntimeError("Pool must be initialized before calling add()")

        LOG.debug("Adding existing MAPDL instance to pool")

        # Add to instances list
        self._instances.append(mapdl)

        # Update the total count
        self._n_instances += 1

        # Mark instance as part of pool
        mapdl.on_pool = True

        LOG.debug(f"Successfully added instance. Pool size now: {self._n_instances}")

    def __len__(self):
        count = 0
        for instance in self._instances:
            if instance:
                if not instance._exited:
                    count += 1
        return count

    def __getitem__(self, key: int):
        """Return an instance by an index"""

        # Regarding issue 2173.
        # there are two options here:
        # * the MAPDL instance hasn't be created yet. It is threaded.
        # * it died and it hasn't been relaunched.
        # Because we are seeing some random errors, I would bet on the first
        time0 = time.time()
        timeout = 10  # seconds
        while (
            self._instances[key] is None
            and time.time() < (time0 + timeout)
            and self._spawning
        ):
            time.sleep(0.1)
            # We could respawn an instance here, but later at some parts of the code,
            # we do check if the instance is None.

        return self._instances[key]

    def __iter__(self):
        """Iterate through active instances"""
        for instance in self._instances:
            if instance:
                yield instance

    @threaded_daemon
    def _spawn_mapdl(
        self,
        index: int,
        ip: Optional[str] = None,
        port: Optional[int] = None,
        pbar: Optional[bool] = None,
        name: str = "",
        start_instance=True,
        exec_file=None,
        timeout: int = 30,
        run_location: Optional[str] = None,
    ):
        """Spawn a mapdl instance at an index"""
        # Register before checking ``_active``: a concurrent exit(block=True)
        # either joins this thread or this thread sees the pool is inactive.
        self._spawn_threads.add(threading.current_thread())
        self._spawning_i += 1
        try:
            if not self._active:
                return

            # create a new temporary directory for each instance
            if not run_location:
                run_location = create_temp_dir(self._root_dir, name=name)

            mapdl = launch_mapdl(
                exec_file=exec_file,
                run_location=run_location,
                port=port,
                ip=ip,
                override=True,
                start_instance=start_instance,
                on_pool=True,
                **self._spawn_kwargs,
            )

            # Store before checking: an exit() racing with this spawn then either
            # sees the instance or leaves ``_active`` False for the check below.
            self._instances[index] = mapdl
            if not self._active:
                try:
                    mapdl.exit()
                except Exception as e:
                    LOG.error(
                        f"Failed to exit instance {index} spawned after pool exit:\n{e}",
                        exc_info=True,
                    )
                self._instances[index] = None
                return

            # Waiting for the instance being fully initialized.
            # This is introduce to mitigate #2173
            timeout_end = time.time() + timeout

            while timeout_end > time.time():
                if self.is_initialized(index):
                    break
                time.sleep(0.1)
            else:
                if not self.is_initialized(index):
                    raise TimeoutError(
                        f"The instance running at {ip}:{port} could not be started."
                    )

            # LOG.debug("Spawned instance %d. Name '%s'", index, name)
            if pbar is not None:
                pbar.update(1)  # type: ignore[attr-defined]
        finally:
            self._spawning_i -= 1
            self._spawn_threads.discard(threading.current_thread())

    def is_initialized(self, index):
        """Check if the instance is initialized"""
        if self._instances[index] is not None:
            if self._instances[index].exited:
                raise MapdlRuntimeError("The instance is already exited!")
            if "PREP" not in self._instances[index].prep7().upper():
                raise MapdlDidNotStart("Error while processing PREP7 signal.")
            return True
        return False

    @threaded_daemon
    def _monitor_pool(self, refresh=1.0):
        """Checks if instances within a pool have exited (failed) and
        restarts them.
        """
        while self._active:
            for index, instance in enumerate(self._instances):
                name = self._names(index)
                if not instance:  # encountered placeholder
                    continue

                if instance._exited:
                    self._spawning_i += 1
                    try:
                        self._spawn_mapdl(
                            index,
                            port=instance.port,
                            name=name,
                            thread_name=name,
                            exec_file=self._exec_file,
                            start_instance=self._start_instance,
                            run_location=instance._path,
                        ).join()

                    except Exception as e:
                        LOG.error(e, exc_info=True)
                    finally:
                        self._spawning_i -= 1

            time.sleep(refresh)

    @property
    def _ports(self):
        return [inst._port for inst in self if inst is not None]

    def __repr__(self):
        return "MAPDL Pool with %d active instances" % len(self)

    def _set_n_instance_ip_port_args(self, n_instances, ip, port):
        LOG.debug(f"Input n_instances ({n_instances}), ip ({ip}), and port ({port})")
        if n_instances is None:
            if ip is None or (isinstance(ip, list) and len(ip) == 0):
                if port is None or (isinstance(port, list) and len(port) < 1):
                    raise ValueError(
                        "The number of instances could not be inferred "
                        "from arguments 'n_instances', 'ip' nor 'port'."
                    )

                elif isinstance(port, int):
                    n_instances = 1
                    ports = [port]
                    ips = [LOCALHOST]

                elif isinstance(port, list):
                    n_instances = len(port)
                    ports = port
                    ips = [LOCALHOST for i in range(n_instances)]
                else:
                    raise TypeError(
                        "Argument 'port' does not support this type of argument."
                    )

            elif isinstance(ip, str):
                # only one IP
                ips = [ip]
                if isinstance(port, list):

                    if len(port) > 0:
                        n_instances = len(port)
                        ports = port
                        ips = [ip for each in range(n_instances)]
                    else:
                        raise ValueError(
                            "The number of ports should be higher than"
                            " zero if using only one IP address."
                        )

                else:
                    if port is None or isinstance(port, int):
                        n_instances = 1
                        ports = [port if port is not None else MAPDL_DEFAULT_PORT]
                    else:
                        raise TypeError(
                            "Argument 'port' does not support this type of argument."
                        )

            elif isinstance(ip, list):
                n_instances = len(ip)
                ips = ip

                if self._start_instance:
                    raise ValueError(
                        "If using 'start_instance', 'ip' cannot be"
                        "a list of IPs since PyMAPDL cannot start instances remotely."
                    )

                if port is None or isinstance(port, int):
                    ports = [port or MAPDL_DEFAULT_PORT for i in range(n_instances)]

                elif isinstance(port, list):
                    if len(port) != len(ips):
                        raise ValueError(
                            f"The number of ports ({len(port)}) should be the same as the number of IPs ({len(ips)})."
                        )
                    ports = port

                else:
                    raise TypeError(
                        "Argument 'port' does not support this type of argument."
                    )
            else:
                raise TypeError(
                    f"Argument 'ip' does not support this type of argument ({type(ip)})."
                )

        else:

            if not isinstance(n_instances, int):
                raise TypeError("Only integers are allowed for 'n_instances' argument.")

            if n_instances < 1:
                raise ValueError("Must request at least 1 instance to create a pool.")

            if ip is None:
                ips = [LOCALHOST for i in range(n_instances)]

                if port is None or isinstance(port, int):
                    port = port or MAPDL_DEFAULT_PORT
                    if self._start_instance:
                        ports = available_ports(n_instances, port)
                    else:
                        ports = [port + i for i in range(n_instances)]

                elif isinstance(port, list) and len(port) != n_instances:
                    raise ValueError(
                        "If using 'n_instances' and 'port' without multiple 'ip', "
                        "you should provide as many ports as number of instances requested."
                    )
                elif isinstance(port, list):
                    ports = port
                else:
                    raise TypeError(
                        f"Argument 'port' does not support this type of argument ({type(port)})."
                    )

            elif isinstance(ip, str):
                ips = [ip for i in range(n_instances)]
                if (isinstance(port, list) and len(port) != n_instances) or (
                    (isinstance(port, int) or port is None) and n_instances > 1
                ):
                    raise ValueError(
                        "If using 'n_instances' and only one 'ip', "
                        "you should provide as many ports as number of instances requested."
                    )
                else:
                    if isinstance(port, list):
                        ports = port
                    else:
                        if port is None or isinstance(port, int):
                            ports = [port if port is not None else MAPDL_DEFAULT_PORT]
                        else:
                            raise TypeError(
                                "Argument 'port' does not support this type of argument."
                            )

            elif isinstance(ip, list):
                if len(ip) != n_instances:
                    raise ValueError(
                        f"The number of IPs ({len(ip)}) should be the same as the number of instances ({n_instances})."
                    )

                ips = ip
                if port is None or isinstance(port, int):
                    ports = [
                        port if port is not None else MAPDL_DEFAULT_PORT
                        for i in range(n_instances)
                    ]

                elif isinstance(port, list):
                    if len(port) != n_instances:
                        raise ValueError(
                            "If using 'n_instances', and multiple ips and ports, "
                            "you should provide as many ports as number of instances requested."
                        )
                    ports = port
                else:
                    raise TypeError(
                        "Argument 'port' does not support this type of argument."
                    )

            else:
                raise TypeError("Argument 'ip' does not support this type of argument.")

        return n_instances, ips, ports
