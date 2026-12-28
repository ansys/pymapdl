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

"""Test MAPDL interface"""

from datetime import datetime
import gc
from importlib import reload
import logging
import os
import pathlib
import re
import shutil
import tempfile
import time
from unittest.mock import MagicMock, PropertyMock, call, patch
from warnings import catch_warnings

import grpc
import numpy as np
import psutil
import pytest

from conftest import (
    IS_SMP,
    ON_CI,
    ON_LOCAL,
    PATCH_MAPDL,
    PATCH_MAPDL_START,
    QUICK_LAUNCH_SWITCHES,
    TEST_DPF_BACKEND,
    NullContext,
    clear,
    has_dependency,
    requires,
)

if has_dependency("pyvista"):
    from pyvista import MultiBlock

from ansys.mapdl import core as pymapdl
from ansys.mapdl.core import USER_DATA_PATH
from ansys.mapdl.core.commands import CommandListingOutput
from ansys.mapdl.core.contexts.chain_commands import _ChainCommandsContext
from ansys.mapdl.core.contexts.force_output import _ForceOutputContext
from ansys.mapdl.core.contexts.loops import MAX_DO_LOOP_LEVEL
from ansys.mapdl.core.contexts.muted import _MutedContext
from ansys.mapdl.core.contexts.plotting import _InteractivePlottingContext
from ansys.mapdl.core.contexts.run_as_routine import _RunAsRoutineContext
from ansys.mapdl.core.contexts.save_selection import _SaveSelectionContext
from ansys.mapdl.core.errors import (
    CommandDeprecated,
    IncorrectWorkingDirectory,
    MapdlCommandBlockedError,
    MapdlCommandIgnoredError,
    MapdlConnectionError,
    MapdlDoLoopLimitError,
    MapdlExitedError,
    MapdlgRPCError,
    MapdlRuntimeError,
)
from ansys.mapdl.core.helpers import is_installed
from ansys.mapdl.core.launcher import launch_mapdl, launch_mapdl_process
from ansys.mapdl.core.lazy_array import LazyArray
from ansys.mapdl.core.mapdl_core import SESSION_ID_NAME, _MapdlCore
from ansys.mapdl.core.mapdl_extended import _MapdlExtended
from ansys.mapdl.core.misc import random_string, stack
from ansys.mapdl.core.plotting import GraphicsBackend

# Path to files needed for examples
PATH = os.path.dirname(os.path.abspath(__file__))
TEST_FILES = os.path.join(PATH, "test_files")
FIRST_TIME_FILE = os.path.join(USER_DATA_PATH, ".firstime")
VERIFICATION_BANNER = "MAPDL VERIFICATION RUN ONLY"

DEPRECATED_COMMANDS = [
    "edadapt",
    "edale",
    "edasmp",
    "edbound",
    "edbvis",
    "edbx",
    "edcadapt",
    "edcgen",
    "edclist",
    "edcmore",
    "edcnstr",
    "edcontact",
    "edcpu",
    "edcrb",
    "edcsc",
    "edcts",
    "edcurve",
    "eddamp",
    "eddbl",
    "eddc",
    "eddrelax",
    "eddump",
    "edenergy",
    "edfplot",
    "edgcale",
    "edhgls",
    "edhist",
    "edhtime",
    "edint",
    "edipart",
    "edis",
    "edlcs",
    "edload",
    "edmp",
    "ednb",
    "edndtsd",
    "ednrot",
    "edopt",
    "edout",
    "edpart",
    "edpc",
    "edpl",
    "edpvel",
    "edrc",
    "edrd",
    "edri",
    "edrst",
    "edrun",
    "edshell",
    "edsolv",
    "edsp",
    "edstart",
    "edterm",
    "edtp",
    "edvel",
    "edweld",
    "edwrite",
    "rexport",
]

CMD_BLOCK = """/prep7
! Mat
MP,EX,1,200000
MP,NUXY,1,0.3
MP,DENS,1,7.85e-09
! Elements
et,1,186
et,2,154
! Geometry
BLC4,0,0,1000,100,10
! Mesh
esize,5
vmesh,all
"""

## Testing CDREAD and CDWRITE
# DB file generated locally with ANSYS.
# Many of the commands could be deleted, but for the sake of good
# testing we are going to leave them.

CDB_FILE = """                                                                        S      1
/COM,ANSYS RELEASE 12.1BETAUP20090531       10:26:32    06/01/2009      S      2
/NOPR                                                                   S      3
/PREP7                                                                  S      4
/TITLE,                                                                 S      5
1H,,1H;,,18Hdisc_pad_model.cdb,                                         G      1
5HANSYS,22H  12.1BETA  UP20090531,,,,,,,1.0,,,,,13H000601.102632,       G      2
1.0000E-04,,,,9,,;                                                      G      3
S     29G      3D      0P      0                                        T      1
:CDWRITE      ! START OF CDWRITE DATA
/COM,ANSYS RELEASE 2021 R2           BUILD 21.2
/PREP7
/NOPR
/TITLE,'CDREAD and CDWRITE tests'
*IF,_CDRDOFF,EQ,1,THEN     !if solid model was read in
_CDRDOFF=             !reset flag, numoffs already performed
*ELSE              !offset database for the following FE model
*ENDIF
*SET,T_PAR,'asdf1234'
*SET,_RETURN ,  0.000000000000
*SET,_STATUS ,  0.000000000000
*SET,_UIQR   ,  1.000000000000
DOF,DELETE
EXTOPT,ATTR,      0,      0,      0
EXTOPT,ESIZE,  0,  0.0000
EXTOPT,ACLEAR,      0
TREF,  0.00000000
IRLF,  0
BFUNIF,TEMP,_TINY
ACEL,  0.00000000    ,  0.00000000    ,  0.00000000
OMEGA,  0.00000000    ,  0.00000000    ,  0.00000000
DOMEGA,  0.00000000    ,  0.00000000    ,  0.00000000
CGLOC,  0.00000000    ,  0.00000000    ,  0.00000000
CGOMEGA,  0.00000000    ,  0.00000000    ,  0.00000000
DCGOMG,  0.00000000    ,  0.00000000    ,  0.00000000

KUSE,     0
TIME,  0.00000000
ALPHAD,  0.00000000
BETAD,  0.00000000
DMPRAT,  0.00000000
DMPSTR,  0.00000000
CRPLIM, 0.100000000    ,   0
CRPLIM,  0.00000000    ,   1
NCNV,     1,  0.00000000    ,     0,  0.00000000    ,  0.00000000
NEQIT,     0

ERESX,DEFA
/GO
FINISH
"""


def clearing_cdread_cdwrite_tests(mapdl):
    with mapdl.muted:
        mapdl.finish()
        # *MUST* be NOSTART.  With START fails after 20 calls...
        # this has been fixed in later pymapdl and MAPDL releases
        mapdl.clear("NOSTART")
        mapdl.header("DEFA")
        mapdl.format("DEFA")
        mapdl.page("DEFA")

        mapdl.prep7()


@requires("grpc")
def test_clear_resets_database_and_postprocessing_state(mapdl, cleared):
    mapdl.n(1, 0, 0, 0)
    mapdl.parameters["RESET_MARKER"] = 1
    mapdl.finish()
    mapdl.post1()

    with mapdl.muted:
        clear(mapdl)
        assert mapdl.mute is True

    assert mapdl.mute is False
    assert mapdl.parameters.routine == "PREP7"
    assert "RESET_MARKER" not in mapdl.parameters
    mapdl.n(2, 1, 0, 0)
    assert mapdl.mesh.nnum.tolist() == [2]


def asserting_cdread_cdwrite_tests(mapdl):
    # Using ``in`` because of the padding APDL does on strings.
    return "asdf1234" in mapdl.parameters["T_PAR"]


def warns_in_cdread_error_log(mapdl, tmpdir):
    """Check for specific warns in the error log associated with using /INPUT with CDB files
    instead of CDREAD command."""
    if mapdl.is_local:
        pth = mapdl.directory

    else:
        list_files = mapdl.list_files()
        error_files = [each for each in list_files if each.endswith(".err")]
        pth = str(tmpdir.mkdir(random_string()))

        for each_file in error_files:
            mapdl.download(each_file, pth)

    list_files = os.listdir(pth)
    error_files = [each for each in list_files if each.endswith(".err")]

    # "S 1", "1 H" and "5 H Ansys" are character at the end of lines in the CDB_FILE variable.
    # They are allowed in the CDREAD command, but it gives warnings in the /INPUT command.
    warn_cdread_1 = "S1 is not a recognized"
    warn_cdread_2 = "1H is not a recognized"
    warn_cdread_3 = "5HANSYS is not a recognized"

    warns = []
    for each in error_files:
        with open(os.path.join(pth, each), errors="ignore") as fid:
            error_log = "".join(fid.readlines())
        warns.append(
            (warn_cdread_1 in error_log)
            or (warn_cdread_2 in error_log)
            or (warn_cdread_3 in error_log)
        )
        return any(warns)


class FakeMapdl(_MapdlExtended):
    """Lightweight double implementing just enough of ``Mapdl`` for testing.

    It bypasses :class:`_MapdlCore.__init__ <ansys.mapdl.core.mapdl_core._MapdlCore>`
    entirely, since that requires a real (or gRPC) connection, but keeps the
    real composed ``non_interactive`` context and its shared
    ``_store_commands``/``_stored_commands`` state so the actual buffering
    and discarding behavior is exercised.
    """

    def __init__(self):
        self._do_loop_level = 0
        self._store_commands = False
        self._stored_commands = []
        # Commands that were actually "sent" to MAPDL, either directly or
        # through a flush of ``_stored_commands``.
        self.sent_commands = []
        self._log = MagicMock()
        # Avoid the ``self._parent().com(...)`` debug-only branch in
        # ``_non_interactive.__enter__``, since ``com`` is not implemented
        # on this fake.
        self._log.logger.level = logging.WARNING

    def run(self, command, **kwargs):
        if self._store_commands:
            self._stored_commands.append(command)
            return None
        self.sent_commands.append(command)
        return command

    def _flush_stored(self):
        """Mimic ``_MapdlCore._flush_stored`` without touching real MAPDL."""
        self.sent_commands.extend(self._stored_commands)
        self._store_commands = False
        self._stored_commands = []


@pytest.fixture
def fake_mapdl():
    return FakeMapdl()


@pytest.mark.parametrize("command", DEPRECATED_COMMANDS)
def test_deprecated_commands(mapdl, command):
    with pytest.raises(CommandDeprecated):
        method = getattr(mapdl, command)
        method()


@requires("grpc")
def test_internal_name_grpc(mapdl):
    assert str(mapdl._ip) in mapdl.name
    assert str(mapdl._port) in mapdl.name
    assert "GRPC" in mapdl.name

    assert mapdl.name
    assert mapdl.name == mapdl._name

    with pytest.raises(AttributeError):
        mapdl.name = "asfd"


def test_jobname(mapdl, cleared):
    jobname = "abcdefg"
    assert mapdl.jobname != jobname
    mapdl.finish()
    mapdl.filname(jobname)
    assert mapdl.jobname == jobname

    other_jobname = "gfedcba"
    mapdl.jobname = other_jobname
    assert mapdl.jobname == other_jobname


@requires("grpc")
def test_server_version(mapdl):
    if mapdl.version == 20.2:
        assert mapdl._server_version == (0, 0, 0)
    elif mapdl.version == 21.1:
        assert mapdl._server_version == (0, 3, 0)
    elif mapdl.version == 21.2:
        assert mapdl._server_version in [(0, 4, 0), (0, 4, 1)]
    else:
        # untested future version
        assert isinstance(mapdl._server_version, tuple)
        assert mapdl._server_version[1] >= 4
        assert mapdl._server_version[0] >= 0


@requires("grpc")
def test_global_mute(mapdl):
    previous_mute = mapdl.mute
    previous_jobname = mapdl.jobname
    try:
        mapdl.mute = True
        assert mapdl.mute is True
        assert mapdl.prep7() is None

        # commands like /INQUIRE must always return something
        jobname = "file"
        mapdl.jobname = jobname
        assert mapdl.inquire("", "JOBNAME") == jobname
    finally:
        mapdl.mute = previous_mute
        mapdl.jobname = previous_jobname


def test_parsav_parres(mapdl, cleared, tmpdir):
    arr = np.random.random((10, 3))

    mapdl.parameters["MYARR"] = arr
    mapdl.parsav("ALL", "db.txt")
    mapdl.download("db.txt")

    # Restoring
    mapdl.clear()
    mapdl.parres("ALL", "db.txt")
    assert np.allclose(mapdl.parameters["MYARR"], arr)

    # test no filename
    mapdl.clear()
    mapdl.parameters["MYARR"] = arr
    mapdl.parsav("ALL")

    mapdl.clear()
    mapdl.parres("ALL")
    assert np.allclose(mapdl.parameters["MYARR"], arr)

    # Test upload local
    mapdl.clear()
    if "db.txt" in mapdl.list_files():
        mapdl.slashdelete("db.txt")

    mapdl.parres("NEW", "db", "txt")
    assert np.allclose(mapdl.parameters["MYARR"], arr)

    # Test directory error
    mapdl.clear()
    with pytest.raises(FileNotFoundError):
        mapdl.parres("NEW", os.getcwd())

    # Test non-existing file
    mapdl.clear()
    with pytest.raises(FileNotFoundError):
        mapdl.parres("change", "mydummy", "file")

    os.remove("db.txt")


@requires("grpc")
def test_no_results(mapdl, cleared, tmpdir):
    pth = str(tmpdir.mkdir("tmpdir"))
    mapdl.jobname = random_string()
    with pytest.raises(FileNotFoundError):
        mapdl.download_result(pth)


def test_empty(mapdl):
    with pytest.raises(ValueError):
        mapdl.run("")


def test_multiline_fail_value_error(mapdl):
    with pytest.raises(ValueError, match="Use ``input_strings``"):
        mapdl.run(CMD_BLOCK)


def test_multiline_fail_deprecation_warning(mapdl, cleared):
    with pytest.warns(DeprecationWarning):
        resp = mapdl.run_multiline(CMD_BLOCK)
        assert "IS SOLID186" in resp, "not capturing the beginning of the block"
        assert (
            "GENERATE NODES AND ELEMENTS" in resp
        ), "not capturing the end of the block"


def test_input_strings_fail(mapdl, clear_at_start_and_end):
    resp = mapdl.input_strings(CMD_BLOCK)
    assert "IS SOLID186" in resp, "not capturing the beginning of the block"
    assert "GENERATE NODES AND ELEMENTS" in resp, "not capturing the end of the block"


def test_input_strings(mapdl, clear_at_start_and_end):
    assert isinstance(mapdl.input_strings(CMD_BLOCK), str)
    assert isinstance(mapdl.input_strings(CMD_BLOCK.splitlines()), str)


def test_str(mapdl):
    mapdl_str = str(mapdl)
    assert "Product:" in mapdl_str
    assert "MAPDL Version" in mapdl_str
    assert str(mapdl.version) in mapdl_str


def test_version(mapdl):
    assert isinstance(mapdl.version, float)  # Checking MAPDL version
    expected_version = float(
        datetime.now().year - 2000 + 1 + 1
    )  # the second +1 is to give some tolerance.
    assert 20.0 < mapdl.version < expected_version  # Some upper bound.


def test_pymapdl_version():
    from ansys.mapdl.core._version import __version__ as pymapdl_version

    assert isinstance(pymapdl_version, str)
    version_ = pymapdl_version.split(".")

    assert len(version_) == 3
    assert version_[0].isnumeric()
    assert version_[1].isnumeric()
    assert version_[2].isnumeric() or "dev" in version_[2]


def test_comment(mapdl):
    comment = "Testing..."
    resp = mapdl.com(comment)
    assert comment in resp


def test_basic_command(mapdl):
    resp = mapdl.finish()
    assert "ROUTINE COMPLETED" in resp


def test_allow_ignore(mapdl, clear_at_start_and_end):
    previous_ignore_errors = mapdl.ignore_errors
    try:
        with pytest.warns(DeprecationWarning):
            mapdl.allow_ignore = True

        assert mapdl.allow_ignore is True

        with pytest.warns(DeprecationWarning):
            mapdl.allow_ignore = False

        assert mapdl.allow_ignore is False
        mapdl.finish()

        with pytest.raises(pymapdl.errors.MapdlInvalidRoutineError):
            mapdl.k()

        # Does not create keypoints and yet does not raise error
        with pytest.warns(DeprecationWarning):
            mapdl.allow_ignore = True
        assert mapdl.allow_ignore is True

        mapdl.finish()
        mapdl.k()  # Raise an error because we are not in PREP7.
        assert mapdl.get_value("KP", 0, "count") == 0.0  # Effectively no KP created.
    finally:
        mapdl.ignore_errors = previous_ignore_errors


def test_chaining(mapdl, clear_at_start_and_end):
    # test chaining with distributed only
    if mapdl._distributed:
        with pytest.raises(MapdlRuntimeError):
            with mapdl.chain_commands:
                mapdl.prep7()
    else:
        n_kp = 1000
        with mapdl.chain_commands:
            for i in range(1, 1 + n_kp):
                mapdl.k(i, i, i, i)

        assert mapdl.geometry.n_keypoint == 1000


def test_chain_commands_restores_state_on_body_error():
    parent = MagicMock()
    parent._store_commands = False
    parent._stored_commands = []

    with pytest.raises(RuntimeError, match="body failure"):
        with _ChainCommandsContext(parent):
            parent._stored_commands.append("incomplete command")
            raise RuntimeError("body failure")

    assert parent._store_commands is False
    assert parent._stored_commands == []


def test_chain_commands_preserves_nested_state():
    parent = MagicMock()
    parent._store_commands = True
    parent._stored_commands = ["outer command"]

    with _ChainCommandsContext(parent):
        parent._stored_commands.append("inner command")

    assert parent._store_commands is True
    assert parent._stored_commands == ["outer command", "inner command"]


def test_restore_plot_device_handles_restore_failure():
    parent = MagicMock()
    parent.show.side_effect = RuntimeError("restore failure")

    _MapdlCore._restore_plot_device(parent, "PNG", RuntimeError("primary failure"))

    parent._log.exception.assert_called_once()


def test_save_selection_preserves_body_error_when_cleanup_fails():
    parent = MagicMock()
    context = _SaveSelectionContext(parent)
    context.selection = [{"cmsel": {}}]
    parent.allsel.side_effect = RuntimeError("cleanup failure")

    context.__exit__(ValueError, ValueError("body failure"), None)

    parent._log.exception.assert_called_once()


def test_interactive_plotting_skips_noninteractive_mode():
    parent = MagicMock()
    parent._store_commands = True
    context = _InteractivePlottingContext(parent, 1600)

    type(context).__enter__.__wrapped__(context)
    type(context).__exit__.__wrapped__(context, None, None, None)

    parent.show.assert_not_called()


def test_muted_restores_state_on_body_error():
    parent = MagicMock()
    parent.mute = False

    with pytest.raises(RuntimeError, match="body failure"):
        with _MutedContext(parent):
            assert parent.mute is True
            raise RuntimeError("body failure")

    assert parent.mute is False


def test_force_output_restores_state_on_body_error():
    parent = MagicMock()
    parent._mute = True
    parent.wrinqr.return_value = 0

    with pytest.raises(RuntimeError, match="body failure"):
        with _ForceOutputContext(parent):
            assert parent._mute is False
            raise RuntimeError("body failure")

    assert parent._mute is True
    assert parent._run.call_args_list == [call("/gopr"), call("/nopr")]


def test_run_as_routine_restores_state_on_body_error():
    parent = object.__new__(_MapdlCore)
    parent._cached_routine = None
    parent._parameters = MagicMock()
    parent._parameters.routine = "PREP7"
    parent._log = MagicMock()
    parent.run = MagicMock()

    with pytest.raises(RuntimeError, match="body failure"):
        with _RunAsRoutineContext(parent, "POST26"):
            raise RuntimeError("body failure")

    assert parent._cached_routine is None
    assert parent.run.call_args_list == [
        call("/POST26", mute=True),
        call("/PREP7", mute=True),
    ]


def test_error(mapdl, clear_at_end):
    with pytest.raises(MapdlRuntimeError):
        mapdl.a(0, 0, 0, 0)


def test_ignore_errors(mapdl):
    previous_ignore_errors = mapdl.ignore_errors
    try:
        mapdl.prep7()
        mapdl.ignore_errors = False
        assert not mapdl.ignore_errors
        mapdl.ignore_errors = True
        assert mapdl.ignore_errors is True

        # verify that an error is not raised
        out = mapdl._run("A, 0, 0, 0")
        assert "*** ERROR ***" in out
    finally:
        mapdl.ignore_errors = previous_ignore_errors
    assert mapdl.ignore_errors is False


@requires("grpc")
def test_list(mapdl, tmpdir):
    """Added for backwards compatibility"""
    fname = "tmp.txt"
    filename = str(tmpdir.mkdir("tmpdir").join(fname))
    txt = "this is a test"
    with open(filename, "w") as fid:
        fid.write(txt)
    mapdl.upload(filename)

    output = mapdl.list(fname)
    assert output == txt


@requires("grpc")
def test_invalid_input(mapdl):
    with pytest.raises(FileNotFoundError):
        mapdl.input("thisisnotafile")


def test_keypoints(mapdl, cleared, clear_at_end):
    assert mapdl.geometry.n_keypoint == 0
    kps = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]

    i = 1
    knum = []
    for i, (x, y, z) in enumerate(kps):
        mapdl.k(i + 1, x, y, z)
        knum.append(i + 1)

    assert mapdl.geometry.n_keypoint == 4
    assert np.allclose(knum, mapdl.geometry.knum)

    if has_dependency("pyvista"):
        assert isinstance(mapdl.geometry.keypoints, MultiBlock)
        assert np.allclose(kps, mapdl.geometry.get_keypoints(return_as_array=True))


@requires("pyvista")
def test_lines(mapdl, clear_at_start_and_end):
    assert mapdl.geometry.n_line == 0

    k0 = mapdl.k("", 0, 0, 0)
    k1 = mapdl.k("", 1, 0, 0)
    k2 = mapdl.k("", 1, 1, 0)
    k3 = mapdl.k("", 0, 1, 0)
    l0 = mapdl.l(k0, k1)
    l1 = mapdl.l(k1, k2)
    l2 = mapdl.l(k2, k3)
    l3 = mapdl.l(k3, k0)

    lines = mapdl.geometry.lines
    assert np.allclose(mapdl.geometry.lnum, [l0, l1, l2, l3])
    assert mapdl.geometry.n_line == 4

    if has_dependency("pyvista"):
        assert isinstance(lines, MultiBlock)


@requires("local")
@pytest.mark.xfail(
    reason="temporarily fails on CI due to not implemented debug_no_launch mechanism in the launcher"
)
def test_apdl_logging_start(tmpdir, mapdl, clear_at_start_and_end):
    filename = str(tmpdir.mkdir("tmpdir").join("tmp.inp"))

    launch_options = launch_mapdl(
        port=mapdl.port - 1,  # It normally goes up, so 50051 should be free
        timeout=30,
        log_apdl=filename,
        additional_switches=QUICK_LAUNCH_SWITCHES,
        _debug_no_launch=True,
    )

    assert filename in launch_options["log_apdl"]

    # remove logger first
    mapdl._apdl_log = None

    # activating logger
    mapdl.open_apdl_log(filename, mode="w")

    mapdl.prep7()
    mapdl.run("!comment test")
    mapdl.k(1, 0, 0, 0)
    mapdl.k(2, 1, 0, 0)
    mapdl.k(3, 1, 1, 0)
    mapdl.k(4, 0, 1, 0)

    with open(filename, "r") as fid:
        text = "".join(fid.readlines())

    assert "PREP7" in text
    assert "!comment test" in text
    assert "K,1,0,0,0" in text
    assert "K,2,1,0,0" in text
    assert "K,3,1,1,0" in text
    assert "K,4,0,1,0" in text

    mapdl._close_apdl_log()


def test_apdl_logging(mapdl, clear_at_start_and_end, tmpdir):
    tmp_dir = tmpdir.mkdir("tmpdir")
    file_name = "tmp_logger.log"
    file_path = str(tmp_dir.join(file_name))

    # Checking there is no apdl_logger
    if mapdl._apdl_log is not None:
        mapdl._close_apdl_log()

    assert mapdl._apdl_log is None
    assert file_name not in os.listdir()

    # Setting logger
    mapdl.open_apdl_log(file_path, "w")
    assert file_name in os.listdir(tmp_dir)

    # don't allow double logger:
    with pytest.raises(MapdlRuntimeError):
        mapdl.open_apdl_log(file_name, mode="w")

    # Testing
    mapdl.prep7()
    mapdl.com("This is a comment")

    # Testing non-interactive
    with mapdl.non_interactive:
        mapdl.com("This is a non-interactive command")
        mapdl.slashsolu()
        mapdl.prep7()

    file_input = str(tmp_dir.join("input.inp"))
    str_not_in_apdl_logger = "/com, this input should not appear"
    with open(file_input, "w") as fid:
        fid.write(str_not_in_apdl_logger)

    mapdl._apdl_log.flush()
    with open(file_path, "r") as fid:
        log = fid.read()

    assert "APDL" in log
    assert "ansys.mapdl.core" in log
    assert "PyMAPDL" in log
    assert "/COM" in log
    assert "This is a comment" in log
    assert "This is a non-interactive command" in log
    assert "/SOLU" in log

    # The input of the ``non_interactive`` should not write to the apdl_logger.
    assert "/INP," not in log
    assert "'input.inp'" not in log
    assert "/OUT,_input_tmp_" not in log
    assert str_not_in_apdl_logger not in log

    # Testing /input, i
    mapdl.input(file_input)
    mapdl._apdl_log.flush()
    with open(file_path, "r") as fid:
        log = fid.read()

    # Testing /input PR #1455
    assert "/INP," in log
    assert "input.inp'" in log
    assert "/OUT,_input_tmp_" in log
    assert str_not_in_apdl_logger not in log

    # Closing
    mapdl._close_apdl_log()
    mapdl.com("This comment should not appear in the logger")

    with open(file_path, "r") as fid:
        log = fid.read()

    assert "This comment should not appear in the logger" not in log
    assert file_name in os.listdir(tmp_dir)


def test_nodes(tmpdir, clear_at_start_and_end, mapdl):
    mapdl.n(1, 1, 1, 1)
    mapdl.n(11, 10, 1, 1)
    mapdl.fill(1, 11, 9)

    basename = "tmp.nodes"
    target_dir = tmpdir.mkdir("tmpdir")
    filename = str(target_dir.join(basename))
    if mapdl.is_local:
        mapdl.nwrite(filename)
    else:
        mapdl.nwrite(basename)
        mapdl.download(basename, target_dir=str(target_dir))

    assert np.allclose(mapdl.mesh.nodes, np.loadtxt(filename)[:, 1:])
    assert mapdl.mesh.n_node == 11
    assert np.allclose(mapdl.mesh.nnum, range(1, 12))

    # test clear mapdl
    mapdl.clear()
    assert not mapdl.mesh.nodes.size
    assert not mapdl.mesh.n_node
    assert not mapdl.mesh.nnum.size


def test_enum(mapdl, make_block):
    assert mapdl.mesh.n_elem
    assert np.allclose(mapdl.mesh.enum, range(1, mapdl.mesh.n_elem + 1))


def test_elements(clear_at_start_and_end, mapdl):
    mapdl.et(1, 185)

    # two basic cells
    cell1 = [
        [0, 0, 0],
        [1, 0, 0],
        [1, 1, 0],
        [0, 1, 0],
        [0, 0, 1],
        [1, 0, 1],
        [1, 1, 1],
        [0, 1, 1],
    ]

    cell2 = [
        [0, 0, 2],
        [1, 0, 2],
        [1, 1, 2],
        [0, 1, 2],
        [0, 0, 3],
        [1, 0, 3],
        [1, 1, 3],
        [0, 1, 3],
    ]

    with mapdl.non_interactive:
        for cell in [cell1, cell2]:
            for x, y, z in cell:
                mapdl.n(x=x, y=y, z=z)

    mapdl.e(*list(range(1, 9)))
    mapdl.e(*list(range(9, 17)))
    expected = np.array(
        [
            [1, 1, 1, 1, 0, 0, 0, 0, 1, 0, 1, 2, 3, 4, 5, 6, 7, 8],
            [1, 1, 1, 1, 0, 0, 0, 0, 2, 0, 9, 10, 11, 12, 13, 14, 15, 16],
        ]
    )

    assert np.allclose(np.array(mapdl.mesh.elem), expected)


@pytest.mark.parametrize(
    "parm",
    (
        "my_string",
        1,
        10.0,
        [1, 2, 3],
        [[1, 2, 3], [1, 2, 3]],
        np.random.random((2000)),  # fails on gRPC at 100000
        np.random.random((10, 3)),
        np.random.random((10, 3, 3)),
    ),
)
def test_set_get_parameters(mapdl, parm):
    parm_name = pymapdl.misc.random_string(20)
    mapdl.parameters[parm_name] = parm

    if isinstance(parm, str):
        assert mapdl.parameters[parm_name] == parm
    elif isinstance(parm, (int, float)):
        assert np.allclose(mapdl.parameters[parm_name], parm)
    else:
        # For the cases where shape is (X,) # Empty second dimension
        parm = np.array(parm)
        if parm.ndim == 1:
            parm = parm.reshape((parm.shape[0], 1))
        assert np.allclose(mapdl.parameters[parm_name], parm)


def test_set_parameters_arr_to_scalar_overwrite(mapdl, clear_at_end):
    mapdl.parameters["PARM"] = np.arange(10)
    assert "PARM" in mapdl.parameters
    assert np.allclose(mapdl.parameters["PARM"], np.arange(10).reshape((10, -1)))

    mapdl.parameters["PARM"] = 2
    assert "PARM" in mapdl.parameters
    assert mapdl.parameters["PARM"] == 2


def test_set_parameters_string_spaces(mapdl, clear_at_end):
    mapdl.parameters["PARM"] = "string with spaces"
    assert "PARM" in mapdl.parameters
    assert mapdl.parameters["PARM"] == "string with spaces"


def test_set_parameters_too_long(mapdl):
    from ansys.mapdl.core.mapdl_core import MAX_PARAM_CHARS

    parm_name = "a" * (MAX_PARAM_CHARS + 1)
    with pytest.raises(
        ValueError,
        match=f"The parameter name `{parm_name}` is an invalid parameter name.* {MAX_PARAM_CHARS} characters long",
    ):
        mapdl.parameters[parm_name] = 2

    with pytest.raises(
        ValueError,
        match=f"Length of ``value`` must be {MAX_PARAM_CHARS} characters or less",
    ):
        mapdl.parameters["asdf"] = "a" * (MAX_PARAM_CHARS + 1)


def test_builtin_parameters(mapdl, clear_at_end):
    assert mapdl.parameters.routine == "PREP7"

    mapdl.units("SI")
    assert mapdl.parameters.units == "SI"

    assert isinstance(mapdl.parameters.revision, float)

    # Platform could be either windows or Linux, without regards to
    # the testing OS.
    plat = mapdl.parameters.platform
    assert "L" in plat or "W" in plat

    mapdl.csys(1)
    assert mapdl.parameters.csys == 1

    mapdl.dsys(1)
    assert mapdl.parameters.dsys == 1

    mapdl.esys(0)
    assert mapdl.parameters.esys == 0
    assert mapdl.parameters.material == 1
    assert mapdl.parameters.section == 1
    assert mapdl.parameters.real == 1


def test_partial_mesh_nnum(mapdl, make_block, clear_at_end):
    allsel_nnum_old = mapdl.mesh.nnum
    mapdl.nsel("S", "NODE", vmin=100, vmax=200)
    allsel_nnum_now = mapdl.mesh.nnum_all
    assert np.allclose(allsel_nnum_old, allsel_nnum_now)

    mapdl.allsel()
    assert np.allclose(allsel_nnum_old, mapdl.mesh.nnum)


@requires("pyvista")
def test_partial_mesh_nnum2(mapdl, make_block):
    # mapdl.nsel("S", "NODE", vmin=1, vmax=10)  #See #3782
    mapdl.esel("S", "ELEM", vmin=10, vmax=20)
    assert mapdl.mesh._grid.n_cells == 11


def test_cyclic_solve(mapdl, clear_at_start_and_end):
    # build the cyclic model
    mapdl.shpp("off")
    mapdl.cdread("db", os.path.join(TEST_FILES, "sector.cdb"))
    mapdl.prep7()
    time.sleep(1.0)
    mapdl.cyclic()

    # set material properties
    mapdl.mp("NUXY", 1, 0.31)
    mapdl.mp("DENS", 1, 4.1408e-04)
    mapdl.mp("EX", 1, 16900000)
    mapdl.emodif("ALL", "MAT", 1)

    # setup and solve
    mapdl.modal_analysis("LANB", 1, 1, 100000, elcalc=True)
    mapdl.finish()

    # expect 16 result sets (1 mode, 16 blades, 16 modes in mode family)
    mapdl.post1()
    assert mapdl.post_processing.nsets == 16


# Using ``np.ones(5)*2`` to test specifically the case for two columns #883
@pytest.mark.parametrize("dim_rows", np.random.randint(2, 100, size=4, dtype=int))
@pytest.mark.parametrize(
    "dim_cols",
    np.concatenate(
        (
            np.ones(2, dtype=int) * 2,
            np.random.randint(2, 100, size=2, dtype=int),
        )
    ),
)
@pytest.mark.parametrize("col_header", [False, True])
def test_load_table(mapdl, clear_at_end, dim_rows, dim_cols, col_header):
    my_conv = np.random.rand(dim_rows, dim_cols)
    my_conv[:, 0] = np.arange(dim_rows)  # "time" values

    mapdl.load_table("my_conv", my_conv, "TIME", col_header=col_header)

    if col_header and dim_cols > 2:
        # Assertion when col_header is True and more than two columns
        assert np.allclose(mapdl.parameters["my_conv"], my_conv[1:, 1:], atol=1e-7)
    else:
        assert np.allclose(mapdl.parameters["my_conv"], my_conv[:, 1:], atol=1e-7)


def test_load_array_negative_and_floats(mapdl, clear_at_end):
    my_array = np.array(
        [
            [0, 0.001],
            [120, 0.001],
            [130, 0.005],
            [-700, 0.005],
            [710, 0.002],
            [1000, -0.002],
        ]
    )

    mapdl.load_array("MY_ARRAY", my_array)
    assert np.allclose(mapdl.parameters["MY_ARRAY"], my_array)


def test_load_table_negative_and_floats(mapdl, clear_at_end):
    my_array = np.array(
        [
            [-100, 0.001],
            [-20, 0.001],
            [10, -0.005],
            [700, 0.005],
            [710, 0.200001],
            [1000, -0.002],
        ]
    )

    mapdl.load_table("MY_ARRAY", my_array)
    assert np.allclose(mapdl.parameters["MY_ARRAY"].ravel(), my_array[:, 1].ravel())


def test_load_table_error_ascending_row(mapdl):
    my_conv = np.ones((3, 3))
    my_conv[1, 0] = 4
    with pytest.raises(ValueError, match="requires that the first column is in"):
        mapdl.load_table("my_conv", my_conv)


@pytest.mark.parametrize("dimx", [1, 3, 10])
@pytest.mark.parametrize("dimy", [1, 3, 10])
def test_load_array(mapdl, cleared, dimx, dimy):
    my_conv = np.random.rand(dimx, dimy)
    mapdl.load_array("my_conv", my_conv)

    # flatten as MAPDL returns flat arrays when one dimension is 1.
    assert np.allclose(mapdl.parameters["my_conv"], my_conv, rtol=1e-7)


@pytest.mark.parametrize(
    "array",
    [
        np.zeros(
            3,
        ),
        np.zeros((3, 1)),
        np.zeros((3, 3)),
    ],
)
def test_load_array_types(mapdl, clear_at_end, array):
    mapdl.load_array("myarr", array)
    assert np.allclose(mapdl.parameters["myarr"], array, rtol=1e-7)


@pytest.mark.parametrize("array", [[1, 3, 10], np.random.randint(1, 20, size=(5,))])
def test_load_array_failure_types(mapdl, cleared, array):
    array[0] = array[0] + 1  # This is to avoid having all elements equal #1061
    mapdl.load_array("myarr", array)
    array = np.array(array)
    assert not np.allclose(mapdl.parameters["myarr"], array, rtol=1e-7)
    assert mapdl.parameters["myarr"].shape != array.shape
    assert mapdl.parameters["myarr"].shape[0] == array.shape[0]
    assert (mapdl.parameters["myarr"].ravel() == array.ravel()).all()
    assert mapdl.parameters["myarr"].ndim == array.ndim + 1


@requires("grpc")
def test_lssolve(mapdl, cleared):
    with mapdl.muted:
        mapdl.run("/units,user,0.001,0.001,1,1,0,1,1,1")
        mapdl.et(1, 182)
        mapdl.mp("ex", 1, 210e3)
        mapdl.mp("nuxy", 1, 0.33)
        mapdl.mp("dens", 1, 7.81e-06)
        mapdl.k(1, 0, 0)
        mapdl.k(2, 5, 0)
        mapdl.k(3, 5, 1)
        mapdl.k(4, 0, 1)
        mapdl.l(1, 2)
        mapdl.l(2, 3)
        mapdl.l(3, 4)
        mapdl.l(4, 1)
        mapdl.al(1, 2, 3, 4)
        mapdl.lsel("s", "", "", 1, 4)
        mapdl.lesize("all", 0.5)
        mapdl.amesh(1)
        mapdl.allsel()
        mapdl.finish()
        mapdl.run("/solu")
        mapdl.antype("static'")
        mapdl.kbc(0)
        mapdl.lsel("s", "", "", 4)
        mapdl.nsll("s", 1)
        mapdl.d("all", "all", 0)
        mapdl.ksel("s", "", "", 3)
        mapdl.nslk("s")
        mapdl.f("all", "fy", 5)
        mapdl.allsel()
        mapdl.lswrite(1)
        mapdl.fdele("all", "all")
        mapdl.ksel("s", "", "", 3)
        mapdl.nslk("s")
        mapdl.f("all", "fy", -5)
        mapdl.allsel()

        lsnum = 2
        mapdl.lswrite(lsnum)

    out = mapdl.lssolve(1, lsnum)
    assert f"Load step file number {lsnum}.  Begin solution ..." in out


def test_coriolis(mapdl):
    """Simply test that we're formatting the input parm for coriolis"""
    # must be v190 or newer
    mapdl.prep7()
    resp = mapdl.coriolis(True, True, True, True)
    assert "CORIOLIS IN STATIONARY REFERENCE FRAME" in resp
    assert "GYROSCOPIC DAMPING MATRIX WILL BE CALCULATED" in resp
    assert "ROTATING DAMPING MATRIX ACTIVATED" in resp
    assert "PRINT ROTOR MASS SUMMARY ACTIVATED" in resp


def test_title(mapdl, clear_at_end):
    title = "title1"  # the title cannot be longer than 7 chars. Check *get,parm,active,0,title for more info.
    mapdl.title(title)
    assert title == mapdl.get("par", "active", "0", "title")


def test_cdread(mapdl, clear_at_end):
    random_letters = random_string(4)

    mapdl.run(f"PARMTEST='{random_letters}'")
    mapdl.cdwrite("all", "model2", "cdb")

    mapdl.clear()
    mapdl.cdread("db", "model2", "cdb")
    assert random_letters in mapdl.parameters["PARMTEST"]

    # Testing arguments
    mapdl.clear()
    mapdl.cdread(option="db", fname="model2", extension="cdb")
    assert random_letters in mapdl.parameters["PARMTEST"]

    # Testing arguments
    mapdl.clear()
    mapdl.cdread("db", fname="model2", extension="cdb")
    assert random_letters in mapdl.parameters["PARMTEST"]

    # Testing arguments
    mapdl.clear()
    mapdl.cdread("db", "model2", extension="cdb")
    assert random_letters in mapdl.parameters["PARMTEST"]

    mapdl.clear()
    mapdl.cdread("all", "model2", "cdb")
    assert random_letters in mapdl.parameters["PARMTEST"]

    with pytest.raises(ValueError):
        mapdl.cdread("test", "model2", "cdb")


@requires("local")
def test_cdread_different_location(mapdl, clear_at_end, tmpdir):
    random_letters = random_string(4)
    dirname = "tt" + random_letters

    curdir = mapdl.directory
    subdir = tmpdir.mkdir(dirname)

    mapdl.run(f"parmtest='{random_letters}'")
    mapdl.cdwrite("all", subdir.join("model2"), "cdb")

    mapdl.clear()
    mapdl.cwd(subdir)
    mapdl.cdread("db", "model2", "cdb")
    mapdl.cwd(curdir)  # Going back

    assert random_letters == mapdl.parameters["parmtest"]


def test_cdread_in_python_directory(mapdl, cleared, tmpdir):
    # Writing db file in python directory.
    # Pyansys should upload it when it detects it is not in the APDL directory.
    fullpath = str(tmpdir.join("model.cdb"))
    with open(fullpath, "w") as fid:
        fid.write(CDB_FILE)

    # check if pymapdl is smart enough to determine if it can access
    # the archive from the current working directory.
    old_cwd = os.getcwd()
    try:
        # We are not checking yet if the file is read correctly, just if the file
        # can be read.
        os.chdir(tmpdir)
        mapdl.cdread(
            "COMB", "model", "cdb"
        )  # 'COMB' is needed since we use the CDB with the strange line endings.
        assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
            mapdl, tmpdir
        )

        clearing_cdread_cdwrite_tests(mapdl)
        mapdl.cdread("COMB", "model.cdb")
        assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
            mapdl, tmpdir
        )

        clearing_cdread_cdwrite_tests(mapdl)
        mapdl.cdread("COMB", "model")
        assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
            mapdl, tmpdir
        )

    finally:
        # always change back to the previous directory
        os.chdir(old_cwd)

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = str(tmpdir.join("model.cdb"))
    mapdl.cdread("COMB", fullpath)
    assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
        mapdl, tmpdir
    )

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = str(tmpdir.join("model"))
    mapdl.cdread("COMB", fullpath, "cdb")
    assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
        mapdl, tmpdir
    )

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = str(tmpdir.join("model"))
    mapdl.cdread("COMB", fullpath)
    assert asserting_cdread_cdwrite_tests(mapdl) and not warns_in_cdread_error_log(
        mapdl, tmpdir
    )


def test_cdread_in_apdl_directory(mapdl, cleared):
    # Writing a db file in apdl directory, using APDL.
    # Using APDL to write the archive as there are be cases where the
    # python code cannot reach the APDL execution directory because it
    # is remote.
    mapdl.run("*SET,T_PAR,'asdf1234'")
    mapdl.run("CDWRITE,'DB','model','cdb'")

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread("db", "model", "cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread("db", "model.cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread("db", "model")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = mapdl.directory / "model.cdb"
    mapdl.cdread("db", fullpath)
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = mapdl.directory / "model"
    mapdl.cdread("db", fullpath, "cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    fullpath = mapdl.directory / "model"
    mapdl.cdread("db", fullpath)
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread(option="db", fname="model", ext="cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread("db", fname="model", ext="cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)

    clearing_cdread_cdwrite_tests(mapdl)
    mapdl.cdread("db", "model", ext="cdb")
    assert asserting_cdread_cdwrite_tests(mapdl)


@pytest.mark.parametrize(
    "each_cmd", ["*END", "*vwrite", "/eof", "cmatrix", "*REpeAT", "lSread", "*mwrite"]
)
def test_inval_commands(mapdl, cleared, each_cmd):
    """Test the output of invalid commands"""
    with pytest.raises(MapdlRuntimeError):
        mapdl.run(each_cmd)


def test_inval_commands_silent(mapdl, tmpdir, cleared):
    assert mapdl.run("parm = 'asdf'")  # assert it is not empty
    mapdl.nopr()
    assert mapdl.run("parm = 'asdf'")  # assert it is not empty

    assert not mapdl._run("/nopr")  # setting /nopr and assert it is empty
    assert not mapdl.run("parm = 'asdf'")  # assert it is not empty

    mapdl._run("/gopr")  # getting settings back


@requires("local")
def test_path_without_spaces(mapdl, cleared, path_tests):
    old_path = mapdl.directory
    try:
        resp = mapdl.cwd(path_tests.path_without_spaces)
        assert resp is None
    finally:
        mapdl.directory = old_path


@requires("local")
def test_path_with_spaces(mapdl, cleared, path_tests):
    old_path = mapdl.directory
    try:
        resp = mapdl.cwd(path_tests.path_with_spaces)
        assert resp is None
    finally:
        mapdl.directory = old_path


@requires("local")
def test_path_with_single_quote(mapdl, cleared, path_tests):
    with pytest.raises(MapdlRuntimeError):
        mapdl.cwd(path_tests.path_with_single_quote)


def test_cwd(mapdl, cleared, tmpdir):
    old_path = mapdl.directory
    if mapdl.is_local:
        tempdir_ = tmpdir
    else:
        tempdir_ = mapdl.directory / "tmp"
        mapdl.sys(f"mkdir tmp")

    try:
        mapdl.directory = tempdir_
        assert pathlib.Path(mapdl.directory) == pathlib.Path(tempdir_)

        wrong_path = "wrong_path"
        with pytest.raises(IncorrectWorkingDirectory, match="working directory"):
            mapdl.directory = wrong_path

    finally:
        mapdl.cwd(old_path)

    # we need to flush the error output
    mapdl.slashdelete("anstmp")


def test_inquire_apdl(mapdl, cleared):
    # Testing basic functions (First block: Functions)
    # Returns the path to MAPDL
    assert "apdl" in mapdl.inquire("", "apdl").lower()


@pytest.mark.skipif(
    os.name != "posix", reason="Needed printenv, so Linux only for the moment"
)
@pytest.mark.parametrize(
    "envvar", ["HOME", "USER", "PATH", "HOSTNAME", "LD_LIBRARY_PATH"]
)
def test_inquire_env(mapdl, cleared, envvar):
    env_vars = {
        line.split("=")[0]: line.split("=")[1]
        for line in mapdl.sys("printenv").splitlines()
    }
    if envvar not in env_vars:
        pytest.skip(f"Environment variable {envvar} not found")

    value = env_vars[envvar]
    if envvar in ["PATH", "LD_LIBRARY_PATH"] and len(value) >= 248:
        # MAPDL warns about long environment variables because it trims them to
        # 248
        with pytest.warns(UserWarning):
            assert mapdl.inquire("", "ENV", envvar, 0) == value[:248]

    else:
        assert mapdl.inquire("", "ENV", envvar, 0) == value


def test_inquire_title(mapdl, cleared):
    # **Returning the Value of a Title to a Parameter**
    title = "This is the title"
    mapdl.title(title)
    assert title == mapdl.inquire("", "title")


def test_inquire_jobname(mapdl, cleared):
    # **Returning Information About a File to a Parameter**
    jobname = mapdl.inquire("", "jobname")
    assert isinstance(jobname, str)
    assert jobname


def test_inquire_exist(mapdl, cleared, tmpdir):
    try:
        existing_file = tempfile.mkstemp(suffix=".log")[1]

        with open(existing_file, "w") as f:
            f.write("This is a test file for inquire exist.")

        mapdl.upload(existing_file)

        basename = os.path.basename(existing_file)
        if mapdl.is_local:
            assert isinstance(mapdl.inquire("", "exist", existing_file), bool)
            assert mapdl.inquire("", "exist", basename)
        else:
            assert isinstance(mapdl.inquire("", "exist", basename), bool)
            assert mapdl.inquire("", "exist", basename)

        assert isinstance(mapdl.inquire("", "exist", "unexisting_file.myext"), bool)

        assert not mapdl.inquire("", "exist", "unexisting_file.myext")

    finally:
        # Clean up the temporary file
        mapdl.slashdelete(basename)


def test_inquire_non_interactive(mapdl, cleared):
    with mapdl.non_interactive:
        # Testing the case where the file does not exist
        assert mapdl.inquire("", "exist", "unexisting_file.myext") is None


def test_ksel(mapdl, cleared):
    mapdl.k(1, 0, 0, 0)
    assert "SELECTED" in mapdl.ksel("S", "KP", vmin=1, return_mapdl_output=True)
    assert "SELECTED" in mapdl.ksel("S", "KP", "", 1, return_mapdl_output=True)

    assert 1 in mapdl.ksel("S", "KP", vmin=1)


def test_get_file_path(mapdl, cleared, tmpdir):
    fname = "dummy.txt"
    fobject = tmpdir.join(fname)
    fobject.write("Dummy file for testing")

    assert fobject not in mapdl.list_files()
    assert fobject not in os.listdir()

    prev = mapdl._local
    try:
        mapdl._local = True
        fname_ = mapdl._get_file_path(fobject)
        assert fname in fname_
        assert fobject not in mapdl.list_files()
        assert os.path.exists(fname_)

        mapdl._local = False
        fname_ = mapdl._get_file_path(fobject)
        # If we are not in local, now it should have been uploaded
        assert fname in mapdl.list_files()
    finally:
        mapdl._local = prev


@pytest.mark.parametrize(
    "option2,option3,option4",
    [
        ("expdata.dat", "", ""),
        ("expdata", ".dat", ""),
        ("expdata", "dat", "DIR"),
    ],
)
def test_tbft(mapdl, cleared, tmpdir, option2, option3, option4):
    fname = "expdata.dat"
    dirpath = tmpdir.mkdir("tmpdir")
    fpath = dirpath.join(fname)

    with open(fpath, "w") as fid:
        fid.write("""0.819139E-01 0.82788577E+00
        0.166709E+00 0.15437247E+01
        0.253960E+00 0.21686152E+01
        0.343267E+00 0.27201819E+01
        0.434257E+00 0.32129833E+0""")

    if option4 == "DIR":
        option4 = dirpath
    else:
        option2 = os.path.join(dirpath, option2)

    mapdl.prep7()
    mat_id = mapdl.get_value("MAT", 0, "NUM", "MAX") + 1
    output = mapdl.tbft("FADD", mat_id, "HYPER", "MOONEY", "3")
    assert "Successfully Constructed Material Model" in output
    output = mapdl.tbft("EADD", mat_id, "UNIA", option2, option3, option4, "", "", "")
    assert "Successfully Constructed Material Model" in output

    # with pytest.warns(UserWarning):
    #     # checking warning if overwriting
    #     mapdl.tbft("FADD", mat_id, "HYPER", "MOONEY", "3")


def test_tbft_not_found(mapdl, cleared):
    with pytest.raises(FileNotFoundError):
        mat_id = mapdl.get_value("MAT", 0, "NUM", "MAX") + 1
        mapdl.tbft("FADD", mat_id, "HYPER", "MOONEY", "3", mute=True)
        mapdl.tbft("EADD", mat_id, "UNIA", "non_existing.file", "", "", mute=True)


def test_rescontrol(mapdl, cleared):
    # Making sure we have the maximum number of arguments.
    mapdl.solution()
    mapdl.rescontrol("DEFINE", "", "", "", "", "XNNN")  # This is default


def test_get_with_gopr(mapdl, cleared):
    """Get should work independently of the /gopr state."""

    mapdl._run("/gopr")
    assert mapdl.wrinqr(1) == 1
    par = mapdl.get("__par__", "ACTIVE", "", "TIME", "WALL")
    assert mapdl.scalar_param("__par__") is not None
    assert par is not None
    assert np.allclose(mapdl.scalar_param("__par__"), par)

    mapdl._run("/nopr")
    assert mapdl.wrinqr(1) == 0
    par = mapdl.get("__par__", "ACTIVE", "", "TIME", "WALL")
    assert mapdl.scalar_param("__par__") is not None
    assert par is not None
    assert np.allclose(mapdl.scalar_param("__par__"), par)

    mapdl._run("/gopr")  # Going back
    assert mapdl.wrinqr(1) == 1


def test_print_com(mapdl, cleared, capfd):
    mapdl.print_com = True
    string_ = "Testing print"
    mapdl.com(string_)
    out, err = capfd.readouterr()
    assert string_ in out

    mapdl.print_com = False
    string_ = "Testing disabling print"
    mapdl.com(string_)
    out, err = capfd.readouterr()
    assert string_ not in out

    mapdl.print_com = True
    with mapdl.muted:
        mapdl.com(string_)
        out, err = capfd.readouterr()
        assert string_ not in out

        mapdl.print_com = True
        mapdl.mute = False

        mapdl.com(string_, mute=True)
        out, err = capfd.readouterr()
        assert string_ not in out

        mapdl.print_com = True
        mapdl.mute = True
        mapdl.com(string_, mute=True)
        out, err = capfd.readouterr()
        assert string_ not in out

    mapdl.print_com = True
    mapdl.com(string_, mute=False)
    out, err = capfd.readouterr()
    assert string_ in out

    # Not allowed type for mapdl.print_com
    for each in ["asdf", (1, 2), 2, []]:
        with pytest.raises(ValueError):
            mapdl.print_com = each


def test_extra_argument_in_get(mapdl, make_block):
    assert isinstance(
        mapdl.get("_MAXNODENUM_", "node", 0, "NUM", "MAX", "", "", "INTERNAL"),
        float,
    )


@pytest.mark.parametrize("value", [1e-6, 1e-5, 1e-3, None])
def test_seltol(mapdl, cleared, value):
    if value:
        assert "SELECT TOLERANCE=" in mapdl.seltol(value)
    else:
        assert "SELECT TOLERANCE SET TO DEFAULT" == mapdl.seltol(value)


def test_mpfunctions(mapdl, cube_solve, capsys):
    # check writing to file
    fname = "test"
    ext = "mp1"

    mapdl.prep7()
    mapdl.slashdelete(fname, ext)  # remove file if it exists

    assert "WRITE OUT MATERIAL PROPERTY" in mapdl.mpwrite(fname, ext, mat=1)
    assert f"{fname}.{ext}" in mapdl.list_files()

    # asserting downloading
    ext = "mp2"
    mapdl.slashdelete(fname, ext)  # remove file if it exists

    assert "WRITE OUT MATERIAL PROPERTY" in mapdl.mpwrite(
        fname, ext, download_file=True, mat=1
    )
    assert f"{fname}.{ext}" in mapdl.list_files()
    assert os.path.exists(f"{fname}.{ext}")

    ## Checking reading
    # Uploading a local file
    with open(f"{fname}.{ext}", "r") as fid:
        content = fid.read()

    os.remove(f"{fname}.{ext}")  # remove temp file

    ext = ext + "2"
    mapdl.slashdelete(fname, ext)  # remove file if it exists

    fname_ = f"{fname}.{ext}"
    nuxy = float(0.40000)
    ex = 0.2100000e12

    with open(fname_, "w") as fid:
        fid.write(content.replace("0.30000", str(nuxy)))

    # file might be left behind from a previous test
    if fname_ in mapdl.list_files():
        mapdl.slashdelete(fname_)
        assert fname_ not in mapdl.list_files()

    mapdl.clear()
    mapdl.prep7()
    _ = capsys.readouterr()  # To flush it
    output = mapdl.mpread(fname, ext)
    captured = capsys.readouterr()

    assert mapdl.get_value("NUXY", "1", "TEMP", 0) == nuxy
    assert np.allclose(mapdl.get_value("EX", 1, "TEMP", 0), ex)

    # Reading file in remote
    fname_ = f"{fname}.{ext}"
    mapdl.upload(fname_)
    os.remove(fname_)
    assert not os.path.exists(fname_)
    assert f"{fname}.{ext}" in mapdl.list_files()

    mapdl.clear()
    mapdl.prep7()
    output = mapdl.mpread(fname, ext)
    assert np.allclose(mapdl.get_value("NUXY", "1", "TEMP", 0), nuxy)
    assert np.allclose(mapdl.get_value("EX", 1, "TEMP", 0), ex)

    # Test non-existing file
    with pytest.raises(FileNotFoundError):
        mapdl.mpread(fname="dummy", ext="dummy")

    # Test not implemented error
    with pytest.raises(NotImplementedError):
        mapdl.mpread(fname="dummy", ext="dummy", lib="something")

    # Test suppliying a dir path when in remote
    if not ON_LOCAL:
        with pytest.raises(IOError):
            mapdl.mpwrite("/test_dir/test", "mp")

    mapdl.slashdelete(fname, ext)  # remove file if it exists


def test_mpread_lib(mapdl):
    mapdl.input_strings("""
        /prep7
        /units,si
        TB,BH  ,_MATL   ,   1,  20
        TBTEM,  0.00000000    ,   1
        TBPT,,  59.5238095    , 0.200000000
        TBPT,,  119.047619    , 0.400000000
        TBPT,,  158.730159    , 0.550000000
        TBPT,,  396.825397    ,  1.15000000
        TBPT,,  555.555556    ,  1.30000000
        TBPT,,  793.650794    ,  1.40000000
        TBPT,,  1587.30159    ,  1.55000000
        TBPT,,  3968.25397    ,  1.63500000
        TBPT,,  7936.50794    ,  1.65500000
        TBPT,,  15873.0159    ,  1.67500000
        TBPT,,  31746.0317    ,  1.70138960
        TBPT,,  63492.0635    ,  1.75000000
        TBPT,,  95238.0952    ,  1.79000000
        TBPT,,  190476.190    ,  1.90980000
        TBPT,,  285714.286    ,  2.02960000
        TBPT,,  380952.381    ,  2.14950000
    """)
    mapdl.slashdelete("database", "mp")
    mapdl.mpwrite("database", "mp", mat=1)

    mapdl.clear()
    mapdl.prep7()
    mapdl.mpread("database", "mp")
    mapdl.mplist()
    assert mapdl.get_value("MAT", 0, "count") == 1.0


def test_mapdl_str(mapdl, cleared):
    out = str(mapdl)
    assert "ansys" in out.lower()
    assert "Product" in out
    assert "MAPDL Version" in out


def test_equal_in_comments_and_title(mapdl, cleared):
    mapdl.com("=====")
    mapdl.title("This is = ")
    mapdl.title("This is '=' ")


def test_result_file(mapdl, solved_box):
    assert mapdl.result_file
    assert isinstance(mapdl.result_file, (str, pathlib.PurePath))


@requires("local")
def test_file_command_local(mapdl, cube_solve, tmpdir):
    rst_file = mapdl.result_file

    # check for raise of non-exising file
    with pytest.raises(FileNotFoundError):
        mapdl.file("potato")

    assert os.path.basename(rst_file) in mapdl.list_files()
    rst_fpath = str(mapdl.directory / rst_file)

    # change directory
    old_path = mapdl.directory
    tmp_dir = tmpdir.mkdir("asdf")
    mapdl.directory = str(tmp_dir)
    assert pathlib.Path(mapdl.directory) == tmp_dir

    mapdl.clear()
    mapdl.post1()
    assert "DATA FILE CHANGED TO FILE" in mapdl.file(rst_fpath)

    mapdl.clear()
    mapdl.post1()
    assert "DATA FILE CHANGED TO FILE" in mapdl.file(
        rst_fpath.replace(".rst", ""), "rst"
    )

    # always revert to preserve state
    mapdl.directory = old_path


@requires("local")
def test_file_command_local_path_with_spaces(mapdl, cube_solve, tmp_path):
    rst_file = os.path.basename(mapdl.result_file)
    dir_with_space = tmp_path / "dir with space"
    dir_with_space.mkdir()
    shutil.copy(mapdl.directory / rst_file, dir_with_space / rst_file)

    mapdl.post1()
    assert "DATA FILE CHANGED TO FILE" in mapdl.file(str(dir_with_space / rst_file))


@requires("local")
def test_file_command_local_path_with_single_quote(mapdl, cleared, tmp_path):
    dir_with_quote = tmp_path / "dir o'quote"
    dir_with_quote.mkdir()
    rst_file = dir_with_quote / "partb.rst"
    rst_file.write_text("")

    mapdl.post1()
    with pytest.raises(ValueError, match="single quote"):
        mapdl.file(str(rst_file))


@requires("local")
def test_mpread_local_path_with_spaces(mapdl, cleared, tmp_path):
    mapdl.prep7()
    mapdl.mp("EX", 1, 123456)
    mapdl.mpwrite("spacemats", "mp", mat=1)
    dir_with_space = tmp_path / "dir with space"
    dir_with_space.mkdir()
    shutil.copy(mapdl.directory / "spacemats.mp", dir_with_space / "spacemats.mp")
    mapdl.slashdelete("spacemats", "mp")
    mapdl.mpdele("ALL", 1)

    mapdl.mpread(str(dir_with_space / "spacemats.mp"))

    assert np.isclose(mapdl.get_value("EX", 1, "TEMP", 0), 123456)
    mapdl.mpdele("ALL", 1)
    mapdl.slashdelete("spacemats", "mp")


@requires("local")
def test_mpread_local_file_name_with_spaces(mapdl, cleared, tmp_path):
    mapdl.prep7()
    mapdl.mp("EX", 1, 654321)
    mapdl.mpwrite("spacename", "mp", mat=1)
    local_dir = tmp_path / "nospace"
    local_dir.mkdir()
    shutil.copy(mapdl.directory / "spacename.mp", local_dir / "my mats.mp")
    mapdl.slashdelete("spacename", "mp")
    mapdl.mpdele("ALL", 1)

    try:
        mapdl.mpread(str(local_dir / "my mats.mp"))
        assert np.isclose(mapdl.get_value("EX", 1, "TEMP", 0), 654321)
    finally:
        mapdl.mpdele("ALL", 1)
        mapdl.slashdelete("my_mats", "mp")


@requires("local")
def test_mpread_local_path_with_single_quote(mapdl, cleared, tmp_path):
    quoted_dir = tmp_path / "dir_o'q"
    quoted_dir.mkdir()
    mp_file = quoted_dir / "user.mp"
    mp_file.write_text("")

    with pytest.raises(ValueError, match="single quote"):
        mapdl.mpread(str(mp_file))


@requires("local")
def test_lgwrite_local_path_with_spaces(mapdl, cleared, tmp_path):
    mapdl.k(1, 0, 0, 0)
    dir_with_space = tmp_path / "dir with space"
    dir_with_space.mkdir()
    log_file = dir_with_space / "mylog.lgw"

    mapdl.lgwrite(str(log_file))

    assert "LGWRITE" in log_file.read_text()


def test_file_command_remote(mapdl, cube_solve, tmpdir):
    with pytest.raises(FileNotFoundError):
        mapdl.file("potato")

    mapdl.post1()
    # this file should exist remotely
    rst_file_name = mapdl.result_file
    if not rst_file_name in mapdl.list_files():
        mapdl.solution()
        mapdl.solve()

        mapdl.finish()
        mapdl.save()

    rst_file_name = os.path.basename(rst_file_name)
    assert (
        rst_file_name in mapdl.list_files()
    ), f"File {os.path.basename(rst_file_name)} is not in {mapdl.list_files()}"

    mapdl.post1()
    mapdl.file(rst_file_name)  # checking we can read it.

    with pytest.raises(FileNotFoundError):
        mapdl.file()

    # We are going to download the rst, rename it and
    # tell PyMAPDL to read (it will upload it then)
    tmpdir = str(tmpdir)
    mapdl.download(rst_file_name, tmpdir)
    local_file = os.path.join(tmpdir, rst_file_name)
    new_local_file = os.path.join(tmpdir, "myrst.rst")
    os.rename(local_file, new_local_file)
    assert os.path.exists(new_local_file)
    output = mapdl.file(new_local_file)
    assert "DATA FILE CHANGED TO FILE" in output

    new_local_file2 = os.path.join(tmpdir, "myrst2.rst")
    os.rename(new_local_file, new_local_file2)
    assert os.path.exists(new_local_file2)
    output = mapdl.file(new_local_file2.replace(".rst", ""), "rst")
    assert "DATA FILE CHANGED TO FILE" in output


@pytest.mark.parametrize("value", [2, np.array([1, 2, 3]), "asdf"])
def test_parameter_deletion(mapdl, cleared, value):
    mapdl.parameters["mypar"] = value
    assert "mypar".upper() in mapdl.starstatus()
    del mapdl.parameters["mypar"]

    assert "mypar" not in mapdl.starstatus()
    assert "mypar" not in mapdl.parameters


def test_get_variable_nsol_esol_wrappers(mapdl, coupled_example):
    mapdl.post26()
    nsol_1 = mapdl.nsol(2, 1, "U", "X")
    assert nsol_1[0] > 0
    assert nsol_1[1] > 0

    variable = mapdl.get_variable(2)
    assert isinstance(variable, LazyArray)
    parameter_name = variable._parameter_name
    assert parameter_name in mapdl._lazy_array_parameters
    assert np.allclose(variable, nsol_1)
    assert parameter_name not in mapdl._lazy_array_parameters
    assert parameter_name not in mapdl.parameters

    variable = mapdl.get_nsol(1, "U", "X")
    assert np.allclose(variable, nsol_1)

    esol_1 = mapdl.esol(3, 1, 1, "S", "Y")
    assert esol_1[0] > 0
    assert esol_1[1] > 0
    variable = mapdl.get_variable(3)
    assert np.allclose(variable, esol_1)

    variable = mapdl.get_esol(1, 1, "S", "Y")
    assert isinstance(variable, np.ndarray)
    assert np.allclose(variable, esol_1)


def test_retain_routine(mapdl, cleared):
    routine = "POST26"
    with mapdl.run_as_routine(routine):
        assert mapdl.parameters.routine == routine
    assert mapdl.parameters.routine == "PREP7"


def test_non_interactive(mapdl, cleared):
    with mapdl.non_interactive:
        mapdl.k(1, 1, 1, 1)
        mapdl.k(2, 2, 2, 2)

    assert mapdl.get_value("KP", 0, "count") == 2


def test_ignored_command(mapdl, cleared):
    mapdl.ignore_errors = False
    mapdl.n(mute=True)
    with pytest.raises(MapdlCommandIgnoredError, match="command is ignored"):
        mapdl.f(1, 1, 1, 1)


def test_lsread(mapdl, cleared):
    mapdl.n(1, mute=True)
    mapdl.n(2, 1, 0, 0, mute=True)
    mapdl.et(1, 188, mute=True)
    mapdl.e(1, 2, mute=True)
    mapdl.slashsolu(mute=True)
    mapdl.f("all", "FX", 1, mute=True)
    mapdl.lswrite(mute=True)
    mapdl.fdele("all", "all", mute=True)
    assert "No nodal" in mapdl.flist()
    mapdl.lsread(mute=True)
    assert "No nodal" not in mapdl.flist()


def test_get_fallback(mapdl, cleared):
    # This queries runs through the fallback
    mapdl.get_value("node", 0, "num", "maxd")
    mapdl.get_value("elem", 0, "num", "maxd")


def test_use_uploading(mapdl, cleared, tmpdir):
    mymacrofile_name = "mymacrofile.mac"
    msg = "My macros is being executed"
    # Checking does not exits in remote
    assert mymacrofile_name not in mapdl.list_files()

    # Creating macro
    mymacrofile = tmpdir.join(mymacrofile_name)
    with open(mymacrofile, "w") as fid:
        fid.write(f"/prep7\n/com, {msg}\n/eof")

    with pytest.raises(ValueError, match="Missing `name` argument"):
        mapdl.use()

    # Uploading from local
    out = mapdl.use(name=mymacrofile)
    assert f"USE MACRO FILE  {mymacrofile_name}" in out
    assert msg in out
    assert mymacrofile_name in mapdl.list_files()

    os.remove(mymacrofile)
    assert mymacrofile not in os.listdir()
    out = mapdl.use(mymacrofile)
    assert f"USE MACRO FILE  {mymacrofile_name}" in out
    assert msg in out
    assert mymacrofile_name in mapdl.list_files()
    mapdl.slashdelete(mymacrofile_name)

    # Raises an error.
    with pytest.raises(MapdlRuntimeError):
        mapdl.use("myinexistentmacro.mac")

    # Raise an error
    with pytest.raises(FileNotFoundError):
        mapdl.use("asdf/myinexistentmacro.mac")


def test_set_list(mapdl, cube_solve):
    mapdl.post1()
    obj = mapdl.set("list")

    assert isinstance(obj, CommandListingOutput)

    assert obj.to_array() is not None
    assert obj.to_array().size != 0

    obj = mapdl.set("list", 1)

    assert not isinstance(obj, CommandListingOutput)


def test_mode(mapdl, cleared):
    assert mapdl.connection == "grpc"
    assert mapdl.is_grpc
    assert not mapdl.is_corba
    assert not mapdl.is_console

    mapdl._mode = "corba"  # overwriting underlying parameter
    assert not mapdl.is_grpc
    assert mapdl.is_corba
    assert not mapdl.is_console

    mapdl._mode = "console"  # overwriting underlying parameter
    assert not mapdl.is_grpc
    assert not mapdl.is_corba
    assert mapdl.is_console

    mapdl._mode = "grpc"  # Going back to default


@pytest.mark.parametrize("use_cached", (True, False))
def test_remove_lock_file(mapdl, cleared, tmpdir, use_cached):
    tmpdir_ = tmpdir.mkdir("ansys")
    lock_file = tmpdir_.join("file.lock")
    with open(lock_file, "w") as fid:
        fid.write("test")

    with patch(
        "ansys.mapdl.core.mapdl_grpc.MapdlGrpc.jobname", new_callable=PropertyMock
    ) as mock_jb:
        mock_jb.return_value = mapdl._jobname

        mapdl._remove_lock_file(tmpdir_, use_cached=use_cached)

    if use_cached:
        mock_jb.assert_not_called()
    else:
        mock_jb.assert_called()

    assert not os.path.exists(lock_file)


def test_is_local(mapdl, cleared):
    assert mapdl.is_local == mapdl._local


def test_on_docker(mapdl, cleared):
    assert mapdl.on_docker == mapdl._on_docker


def test_deprecation_allow_ignore_warning(mapdl, cleared):
    previous_ignore_errors = mapdl.ignore_errors
    try:
        with pytest.warns(
            DeprecationWarning, match="'allow_ignore' is being deprecated"
        ):
            mapdl.allow_ignore = True
    finally:
        mapdl.ignore_errors = previous_ignore_errors


def test_deprecation_allow_ignore_errors_mapping(mapdl, cleared):
    previous_ignore_errors = mapdl.ignore_errors
    try:
        with pytest.warns(
            DeprecationWarning,
            match="'allow_ignore' is being deprecated and will be removed in a future release",
        ):
            mapdl.allow_ignore = True
            assert mapdl.allow_ignore == mapdl.ignore_errors

        with pytest.warns(
            DeprecationWarning,
            match="'allow_ignore' is being deprecated and will be removed in a future release",
        ):
            mapdl.allow_ignore = False
            assert mapdl.allow_ignore == mapdl.ignore_errors

        with pytest.warns(
            DeprecationWarning,
            match="'allow_ignore' is being deprecated and will be removed in a future release",
        ):
            mapdl.ignore_errors = True
            assert mapdl.allow_ignore == mapdl.ignore_errors

        with pytest.warns(
            DeprecationWarning,
            match="'allow_ignore' is being deprecated and will be removed in a future release",
        ):
            mapdl.ignore_errors = False
            assert mapdl.allow_ignore == mapdl.ignore_errors
    finally:
        mapdl.ignore_errors = previous_ignore_errors


def test_check_stds(mapdl, cleared):
    mapdl._stdout = "everything is going ok"
    mapdl._stderr = ""

    mapdl._check_stds()

    mapdl._stdout = "one error"
    with pytest.raises(MapdlConnectionError, match="one error"):
        mapdl._check_stds()

    mapdl._stdout = None  # resetting
    mapdl._check_stds()

    mapdl._stderr = "my error"
    with pytest.raises(MapdlConnectionError, match="my error"):
        mapdl._check_stds()

    # priority goes to stderr
    mapdl._stdout = "one error"
    mapdl._stderr = "my error"
    with pytest.raises(MapdlConnectionError, match="my error"):
        mapdl._check_stds()


def test_connection_by_channel_failure():
    # Check error reporting during connection
    bad_channel = grpc.insecure_channel("willnotwork")
    with pytest.raises(MapdlConnectionError, match="willnotwork"):
        pymapdl.Mapdl(channel=bad_channel, timeout=1)

    class PassThru(grpc.UnaryUnaryClientInterceptor):
        """GRPC interceptor doing nothing"""

        def intercept_unary_unary(continuation, client_call_details, request):
            return continuation(client_call_details, request)

    bad_channel_with_interceptor = grpc.intercept_channel(
        grpc.insecure_channel("willnotwork"), PassThru()
    )
    with pytest.raises(MapdlConnectionError, match="willnotwork"):
        pymapdl.Mapdl(channel=bad_channel_with_interceptor, timeout=1)


def test_post_mortem_checks_no_process(mapdl, cleared):
    # Early exit
    old_process = mapdl._mapdl_process
    old_mode = mapdl._mode

    try:
        mapdl._mapdl_process = None
        assert mapdl._post_mortem_checks() is None
        assert mapdl._read_stds() is None

        mapdl._mapdl_process = True
        mapdl._mode = "console"
        assert mapdl._post_mortem_checks() is None

        # No process
        mapdl._mapdl_process = None
        mapdl._mode = "grpc"
        assert mapdl._read_stds() is None
    finally:
        mapdl._mapdl_process = old_process
        mapdl._mode = old_mode


def test_avoid_non_interactive(mapdl, cleared):
    with mapdl.non_interactive:
        mapdl.com("comment A")
        mapdl.com("comment B", avoid_non_interactive=True)
        mapdl.com("comment C")

        stored_commands = mapdl._stored_commands
        assert any(["comment A" in cmd for cmd in stored_commands])
        assert all(["comment B" not in cmd for cmd in stored_commands])
        assert any(["comment C" in cmd for cmd in stored_commands])


def test_get_file_name(mapdl, cleared):
    file_ = "asdf/qwert/zxcv.asd"
    assert mapdl._get_file_name(file_) == file_
    assert mapdl._get_file_name(file_, "asdf") == file_ + ".asdf"
    assert mapdl._get_file_name(file_, default_extension="qwer") == file_
    assert (
        mapdl._get_file_name(file_.replace(".asd", ""), default_extension="qwer")
        == file_.replace(".asd", "") + ".qwer"
    )


@requires("local")
def test_cache_pids(mapdl, cleared):
    if mapdl.version == 23.2:
        pytest.skip(f"Flaky test in MAPDL 23.2")  # I'm not sure why.

    if mapdl.launched:
        assert mapdl._pids
        mapdl._cache_pids()  # Recache pids

        for each in mapdl._pids:
            assert "ansys" in "".join(psutil.Process(each).cmdline()).lower()
    else:
        pytest.skip(f"MAPDL needs to have been launched by PyMAPDL.")


@requires("local")
def test_process_is_alive(mapdl, cleared):
    assert mapdl.process_is_alive


def test_force_output(mapdl, cleared):
    with mapdl.muted:
        with mapdl.force_output:
            assert mapdl.prep7()
        assert not mapdl.prep7()

    with mapdl.muted:
        mapdl._run("nopr")
        with mapdl.force_output:
            assert mapdl.prep7()
        assert not mapdl.prep7()

    mapdl._run("gopr")
    with mapdl.force_output:
        assert mapdl.prep7()
    assert mapdl.prep7()

    with mapdl.force_output:
        assert mapdl.prep7()
    assert mapdl.prep7()


def test_get_not_muted(mapdl, cleared):
    mapdl.gopr()
    assert not mapdl.mute

    with patch.object(mapdl, "wrinqr", wraps=mapdl.wrinqr) as mock_muted:
        with mapdl.muted:
            assert mapdl.get("line1", "LINE", 0, "NUM", "MAX") is not None

    mock_muted.assert_called_once()

    assert mapdl.mute is False
    with patch.object(mapdl, "wrinqr", wraps=mapdl.wrinqr) as mock_not_muted:
        assert mapdl.get("line1", "LINE", 0, "NUM", "MAX") is not None

    mock_not_muted.assert_not_called()


def test_session_id(mapdl):
    # Calling here to make sure we have a session id before testing it.
    mapdl.clear()

    mapdl._strict_session_id_check = True
    assert mapdl._session_id is not None

    # already checking version
    mapdl._checking_session_id_ = True
    assert mapdl._check_session_id() is None

    # Not having pymapdl session id
    mapdl._checking_session_id_ = False
    copy_ = mapdl._session_id_
    mapdl._session_id_ = None
    assert mapdl._check_session_id() is None

    # Checking real case
    mapdl._session_id_ = copy_
    assert isinstance(mapdl._check_session_id(), bool)

    id_ = "123412341234"
    mapdl._session_id_ = id_
    mapdl._run(f"{SESSION_ID_NAME}='{id_}'")
    assert mapdl._check_session_id()

    mapdl._session_id_ = "qwerqwerqwer"
    assert not mapdl._check_session_id()

    mapdl._session_id_ = id_
    mapdl._strict_session_id_check = False


def test_check_empty_session_id(mapdl, cleared):
    # it should run normal
    mapdl._session_id_ = None
    assert mapdl._check_session_id() is None

    assert mapdl.prep7()


@requires("requests")  # Requires 'requests' package
def test_igesin_whitespace(mapdl, cleared, tmpdir):
    # make sure we download the IGES file
    bracket_file = pymapdl.examples.download_bracket()

    assert os.path.isfile(bracket_file)

    # moving to another location
    tmpdir_ = tmpdir.mkdir("directory with white spaces")
    fname = os.path.basename(bracket_file)
    dest = os.path.join(tmpdir_, fname)
    shutil.copy(bracket_file, dest)

    # Reading file
    mapdl.aux15()
    out = mapdl.igesin(dest)
    n_ent = re.findall(r"TOTAL NUMBER OF ENTITIES \s*=\s*(\d*)", out)
    assert int(n_ent[0]) > 0


@pytest.mark.parametrize("save", [None, True, False])
def test_save_on_exit(mapdl, cleared, save):

    with (
        patch.object(mapdl, "_release_resources") as mock_release,
        patch.object(mapdl, "save") as mock_save,
    ):

        def _set_exited(*args, **kwargs):
            # Simulate what _release_resources does: mark the instance as exited.
            mapdl._exited = True

        mock_release.side_effect = _set_exited
        mock_save.return_value = None

        mapdl.exit(save=save, force=True)

        mock_release.assert_called_once()
        if save:
            mock_save.assert_called_once()
        else:
            mock_save.assert_not_called()

    assert mapdl.exited
    assert mapdl._exited

    with patch.object(mapdl, "_run") as mock_run:
        with pytest.raises(MapdlExitedError):
            mapdl.prep7()

        mock_run.assert_not_called()

    mapdl._exited = False  # avoiding set exited on the class.

    # Making sure we have the instance ready
    assert mapdl.prep7()


def test_input_strings_inside_non_interactive(mapdl, cleared):
    cmd = """/com General Kenobi. You are a bold one.  Kill him!\n/prep7"""
    with mapdl.non_interactive:
        mapdl.com("Hello there")
        mapdl.input_strings(cmd)
        mapdl.com("Back away! I will deal with this Jedi slime myself.")

    assert "Hello there" in mapdl._response
    assert "PREP7" in mapdl._response
    assert "General Kenobi. You are a bold one.  Kill him!" in mapdl._response
    assert "Back away! I will deal with this Jedi slime myself." in mapdl._response


def test_input_inside_non_interactive(mapdl, cleared):
    cmd = """/com General Kenobi. You are a bold one.  Kill him!\n/prep7"""
    with open("myinput.inp", "w") as fid:
        fid.write(cmd)

    with mapdl.non_interactive:
        mapdl.com("Hello there")
        mapdl.input("myinput.inp")
        mapdl.com("Back away! I will deal with this Jedi slime myself.")

    assert "Hello there" in mapdl._response
    assert "PREP7" in mapdl._response
    assert "General Kenobi. You are a bold one.  Kill him!" in mapdl._response
    assert "Back away! I will deal with this Jedi slime myself." in mapdl._response

    os.remove("myinput.inp")


def test_rlblock_rlblock_num(mapdl, cleared):
    def num_():
        return np.round(np.random.random(), 4)

    comparison = {
        1: [num_() for _ in range(18)],
        2: [num_() for _ in range(18)],
        4: [num_() for _ in range(18)],
    }

    mapdl.prep7()
    for i in comparison.keys():
        mapdl.r(i, *comparison[i][0:6])
        mapdl.rmore(*comparison[i][6:12])
        mapdl.rmore(*comparison[i][12:18])

    rlblock = mapdl.mesh.rlblock

    for i in [1, 2, 4]:
        for j in range(18):
            assert comparison[i][j] == rlblock[i][j]

    assert [1, 2, 4] == mapdl.mesh.rlblock_num


def test_result_type(mapdl, cube_solve):
    if not has_dependency("ansys-mapdl-reader") and not has_dependency(
        "ansys-dpf-core"
    ):
        assert mapdl.result is None
        return

    assert mapdl.result is not None

    if is_installed("ansys-mapdl-reader") and not TEST_DPF_BACKEND:
        from ansys.mapdl.reader.rst import Result

        assert isinstance(mapdl.result, Result)

    else:
        from ansys.mapdl.core.reader import DPFResult

        if mapdl._use_reader_backend:
            pytest.skip("DPF backend is not set. Skipping test.")

        assert isinstance(mapdl.result, DPFResult)


def test__flush_stored(mapdl, cleared):
    with mapdl.non_interactive:
        mapdl.com("mycomment")
        mapdl.com("another comment")

        assert any(["mycomment" in each for each in mapdl._stored_commands])
        assert len(mapdl._stored_commands) >= 2

    assert not mapdl._stored_commands


def test_exited(mapdl, cleared):
    assert mapdl.exited == mapdl._exited
    assert isinstance(mapdl.exited, bool)


def test_exiting(mapdl, cleared):
    assert mapdl.exiting == mapdl._exiting
    assert isinstance(mapdl.exiting, bool)


def test_check_status(mapdl, cleared):
    assert mapdl.check_status == "running"

    mapdl._exited = True
    assert mapdl.exited
    assert mapdl.check_status == "exited"
    mapdl._exited = False

    mapdl._exiting = True
    assert mapdl.exiting
    assert mapdl.check_status == "exiting"
    mapdl._exiting = False


def test_ip(mapdl, cleared):
    assert mapdl._ip == mapdl.ip
    assert isinstance(mapdl.ip, str)


def test_port(mapdl, cleared):
    assert mapdl.port == mapdl._port
    assert isinstance(mapdl.port, int)


@pytest.mark.skipif(True, reason="To be fixed later")
def test_distributed(mapdl, cleared):
    if ON_CI and IS_SMP and not ON_LOCAL:
        assert not mapdl._distributed
    else:
        assert mapdl._distributed


def test_non_used_kwargs(mapdl, cleared):
    with pytest.warns(UserWarning):
        mapdl.prep7(non_valid_argument=2)

    with pytest.warns(UserWarning):
        mapdl.run("/prep7", True, False, unvalid_argument=2)

    kwarg = {"unvalid_argument": 2}
    with pytest.warns(UserWarning):
        mapdl.run("/prep7", True, None, **kwarg)


def test_non_valid_kwarg(mapdl, cleared):
    mapdl.blc4(0, 0, 1, 1, 1)

    with pytest.warns(UserWarning):
        mapdl.cdwrite(options="DB", fname="test1", ext="cdb")


def test_check_parameter_names(mapdl, cleared):
    with pytest.raises(ValueError):
        mapdl.parameters["_dummy"] = 1

    mapdl.check_parameter_names = False
    mapdl.parameters["_dummy"] = 1
    mapdl.check_parameter_names = True  # returning to default


@requires("pyvista")
def test_components_selection_keep_between_plots(mapdl, cube_solve):
    mapdl.cm("mycm", "volu")
    assert "MYCM" in mapdl.cmlist()
    assert "mycm" in mapdl.components

    mapdl.vplot()

    assert "MYCM" in mapdl.cmlist()
    assert "mycm" in mapdl.components


def test_save_selection_1(mapdl, cube_solve):
    mapdl.allsel()

    for i in range(1, 4):
        mapdl.nsel("s", "", "", i)
        mapdl.cm(f"nod_selection_{i}", "node")

    for i in range(1, 4):
        mapdl.esel("s", "", "", i)
        mapdl.cm(f"elem_selection_{i}", "elem")

    mapdl.cmsel("s", "nod_selection_1")
    assert "nod_selection_1".upper() in mapdl.cmlist()
    assert "nod_selection_1" in mapdl.components

    mapdl.cmsel("a", "elem_selection_1")
    assert "elem_selection_1".upper() in mapdl.cmlist()
    assert "elem_selection_1" in mapdl.components
    assert "nod_selection_1".upper() in mapdl.cmlist()
    assert "nod_selection_1" in mapdl.components

    with mapdl.save_selection:
        mapdl.cmsel("a", "nod_selection_2")
        assert "nod_selection_2".upper() in mapdl.cmlist()
        assert "nod_selection_2" in mapdl.components

        mapdl.cmsel("a", "elem_selection_2")
        assert "nod_selection_2".upper() in mapdl.cmlist()
        assert "nod_selection_2" in mapdl.components
        assert "elem_selection_2".upper() in mapdl.cmlist()
        assert "elem_selection_2" in mapdl.components

        assert "elem_selection_1".upper() in mapdl.cmlist()
        assert "elem_selection_1" in mapdl.components
        assert "nod_selection_1".upper() in mapdl.cmlist()
        assert "nod_selection_1" in mapdl.components

        mapdl.nsel("s", "", "", 4)
        mapdl.cm("nod_selection_4", "node")

        with mapdl.save_selection:
            mapdl.cmsel("s", "nod_selection_3")
            assert "nod_selection_3".upper() in mapdl.cmlist()
            assert "nod_selection_3" in mapdl.components

            mapdl.cmsel("a", "elem_selection_3")
            assert "elem_selection_3".upper() in mapdl.cmlist()
            assert "elem_selection_3" in mapdl.components
            assert "nod_selection_3".upper() in mapdl.cmlist()
            assert "nod_selection_3" in mapdl.components

            # Erased because the previous cmsel("s")
            assert "nod_selection_4".upper() not in mapdl.cmlist()
            assert "nod_selection_4" not in mapdl.components

            assert "nod_selection_2".upper() not in mapdl.cmlist()
            assert "nod_selection_2" not in mapdl.components
            assert "elem_selection_2".upper() not in mapdl.cmlist()
            assert "elem_selection_2" not in mapdl.components

            assert "elem_selection_1".upper() not in mapdl.cmlist()
            assert "elem_selection_1" not in mapdl.components
            assert "nod_selection_1".upper() not in mapdl.cmlist()
            assert "nod_selection_1" not in mapdl.components

        # Checking correctly exiting contexts
        assert "nod_selection_2".upper() in mapdl.cmlist()
        assert "nod_selection_2" in mapdl.components
        assert "elem_selection_2".upper() in mapdl.cmlist()
        assert "elem_selection_2" in mapdl.components

        assert "elem_selection_3".upper() not in mapdl.cmlist()
        assert "elem_selection_3" not in mapdl.components
        assert "nod_selection_3".upper() not in mapdl.cmlist()
        assert "nod_selection_3" not in mapdl.components

        assert "nod_selection_4".upper() in mapdl.cmlist()
        assert "nod_selection_4" in mapdl.components

    assert "elem_selection_1".upper() in mapdl.cmlist()
    assert "elem_selection_1" in mapdl.components
    assert "nod_selection_1".upper() in mapdl.cmlist()
    assert "nod_selection_1" in mapdl.components

    assert "nod_selection_2".upper() not in mapdl.cmlist()
    assert "nod_selection_2" not in mapdl.components
    assert "nod_selection_2".upper() not in mapdl.cmlist()
    assert "nod_selection_2" not in mapdl.components

    assert "elem_selection_3".upper() not in mapdl.cmlist()
    assert "elem_selection_3" not in mapdl.components
    assert "nod_selection_3".upper() not in mapdl.cmlist()
    assert "nod_selection_3" not in mapdl.components

    assert "nod_selection_4".upper() not in mapdl.cmlist()
    assert "nod_selection_4" not in mapdl.components


def test_save_selection_2(mapdl, cleared, make_block):
    from ansys.mapdl.core.contexts.save_selection import _TMP_COMP

    n1 = 1
    mapdl.nsel(vmin=n1)
    assert n1 in mapdl.mesh.nnum
    mapdl.cm("nodes_cm", "NODE")
    assert "nodes_cm" in mapdl.components
    assert n1 in mapdl.components["nodes_cm"].items
    assert "NODE" == mapdl.components["nodes_cm"].type

    e1 = 1
    mapdl.esel(vmin=e1)
    assert e1 in mapdl.mesh.enum
    mapdl.cm("elem_cm", "ELEM")
    assert "elem_cm" in mapdl.components
    assert e1 in mapdl.components["elem_cm"].items
    assert "ELEM" == mapdl.components["elem_cm"].type

    kp1 = 1
    mapdl.ksel(vmin=kp1)
    assert kp1 in mapdl.geometry.knum
    mapdl.cm("kp_cm", "kp")
    assert "kp_cm" in mapdl.components
    assert kp1 in mapdl.components["kp_cm"].items
    assert "KP" == mapdl.components["kp_cm"].type

    l1 = 1
    mapdl.lsel(vmin=l1)
    assert l1 in mapdl.geometry.lnum
    mapdl.cm("line_cm", "line")
    assert "line_cm" in mapdl.components
    assert l1 in mapdl.components["line_cm"].items
    assert "LINE" == mapdl.components["line_cm"].type

    a1 = 1
    mapdl.asel(vmin=a1)
    assert a1 in mapdl.geometry.anum
    mapdl.cm("area_cm", "area")
    assert "area_cm" in mapdl.components
    assert a1 in mapdl.components["area_cm"].items
    assert "AREA" == mapdl.components["area_cm"].type

    # Assert we have properly set the components
    assert {
        "AREA_CM": "AREA",
        "ELEM_CM": "ELEM",
        "KP_CM": "KP",
        "LINE_CM": "LINE",
        "NODES_CM": "NODE",
    } == mapdl.components._comp

    # additional changes to the selections
    kpoints = mapdl.ksel("u", vmin=1)
    lines = mapdl.lsel("a", vmin=[2, 5, 6])
    areas = mapdl.asel("a", vmin=2)
    nodes = mapdl.nsel("S", vmin=[4, 5])
    elem = mapdl.esel("s", vmin=[1, 3])

    # checking all the elements are correct
    assert np.allclose(kpoints, mapdl.geometry.knum)
    assert np.allclose(lines, mapdl.geometry.lnum)
    assert np.allclose(areas, mapdl.geometry.anum)
    assert np.allclose(nodes, mapdl.mesh.nnum)
    assert np.allclose(elem, mapdl.mesh.enum)

    ## storing... __enter__
    comp_selection = mapdl.components._comp

    print("Starting...")
    with mapdl.save_selection:
        # do something
        mapdl.allsel()
        mapdl.cmsel("NONE")
        mapdl.asel("NONE")
        mapdl.nsel("s", vmin=[1, 2, 8, 9])
        mapdl.allsel()
        mapdl.vsel("none")
        mapdl.lsel("a", vmin=[9])
        mapdl.vsel("all")
        mapdl.ksel("none")

    # checks
    assert np.allclose(kpoints, mapdl.geometry.knum)
    assert np.allclose(lines, mapdl.geometry.lnum)
    assert np.allclose(areas, mapdl.geometry.anum)
    assert np.allclose(nodes, mapdl.mesh.nnum)
    assert np.allclose(elem, mapdl.mesh.enum)

    for each_key, each_value in comp_selection.items():
        assert (
            each_key in mapdl.components
        ), f"Component '{each_key}' is not defined/selected"
        assert (
            each_value == mapdl.components[each_key].type
        ), f"Component '{each_key}' type is not correct"

    for each_tmp in _TMP_COMP.values():
        assert each_tmp not in mapdl.components


def test_inquire_invalid(mapdl, cleared):
    with pytest.raises(ValueError, match="Arguments of this method have changed"):
        mapdl.inquire("directory")

    with pytest.raises(ValueError, match="The arguments "):
        mapdl.inquire("dummy", "hi")


def test_inquire_default_no_args(mapdl, cleared):
    assert str(mapdl.directory) == str(pathlib.Path(mapdl.inquire()))


def test_vwrite_error(mapdl, cleared):
    with pytest.raises(MapdlRuntimeError):
        mapdl.vwrite("adf")


def test_mwrite_error(mapdl, cleared):
    with pytest.raises(MapdlRuntimeError):
        mapdl.mwrite("adf")


def test_vwrite(mapdl, cleared):
    with mapdl.non_interactive:
        mapdl.run("/out,test_vwrite.txt")
        mapdl.vwrite("'hello'")
        mapdl.run("(1X, A8)")
        mapdl.run("/out")

    mapdl.download("test_vwrite.txt")

    with open("test_vwrite.txt", "r") as fid:
        content = fid.read()

    assert "hello" == content.strip()
    os.remove("test_vwrite.txt")


def test_get_array_non_interactive(mapdl, solved_box):
    mapdl.allsel()
    with pytest.raises(MapdlRuntimeError):
        with mapdl.non_interactive:
            mapdl.get_array("asdf", "2")


@requires("grpc")
def test_get_array_returns_lazy_array(mapdl, cleared):
    mapdl.prep7()
    mapdl.n(1, 0, 0, 0)

    node_numbers = mapdl.get_array("NODE", item1="NLIST")

    assert isinstance(node_numbers, LazyArray)
    parameter_name = node_numbers._parameter_name
    assert parameter_name in mapdl._lazy_array_parameters

    np.testing.assert_array_equal(node_numbers, [1.0])

    assert parameter_name not in mapdl._lazy_array_parameters
    assert parameter_name not in mapdl.parameters


def test_get_etable_with_explicit_label():
    mapdl = object.__new__(_MapdlExtended)
    values = np.array([1.0, 2.0])
    mapdl.etable = MagicMock()
    mapdl.get_array = MagicMock(return_value=values)

    result = mapdl.get_etable("SMISC", 3, "MAX", "MOMY_I")

    np.testing.assert_array_equal(result, values)
    assert mapdl.etable.call_args.args == ("MOMY_I", "SMISC", 3, "MAX")
    mapdl.get_array.assert_called_once_with("ELEM", 1, "ETAB", "MOMY_I")


def test_get_etable_materializes_lazy_array():
    mapdl = object.__new__(_MapdlExtended)
    lazy_mapdl = MagicMock()
    lazy_mapdl.parameters.__getitem__.return_value = np.array([1.0, 2.0])
    mapdl.etable = MagicMock()
    mapdl.get_array = MagicMock(return_value=LazyArray(lazy_mapdl, "VALUES"))

    result = mapdl.get_etable("SMISC", 3, "MAX", "MOMY_I")

    assert isinstance(result, np.ndarray)
    np.testing.assert_array_equal(result, [1.0, 2.0])
    lazy_mapdl.parameters.__getitem__.assert_called_once_with("VALUES")


def test_get_etable_with_temporary_label():
    mapdl = object.__new__(_MapdlExtended)
    mapdl._etable_lab_counter = 0
    events = []
    values = np.array([1.0])

    def record_etable(*args, **kwargs):
        events.append(("etable", args))

    def record_get_array(*args):
        events.append(("get_array", args))
        return values

    mapdl.etable = MagicMock(side_effect=record_etable)
    mapdl.get_array = MagicMock(side_effect=record_get_array)

    result = mapdl.get_etable("SMISC", 3, "AVG")

    np.testing.assert_array_equal(result, values)
    assert events == [
        ("etable", ("_ET00000", "SMISC", 3, "AVG")),
        ("get_array", ("ELEM", 1, "ETAB", "_ET00000")),
        ("etable", ("_ET00000", "ERAS")),
    ]


def test_get_etable_resolves_lazy_values_before_erasing_temporary_label():
    mapdl = object.__new__(_MapdlExtended)
    mapdl._etable_lab_counter = 0
    events = []
    lazy_mapdl = MagicMock()

    def resolve_parameter(name):
        events.append(("resolve", name))
        return np.array([1.0])

    def record_etable(*args, **kwargs):
        events.append(("etable", args))

    def record_get_array(*args):
        events.append(("get_array", args))
        return LazyArray(lazy_mapdl, "VALUES")

    lazy_mapdl.parameters.__getitem__.side_effect = resolve_parameter
    mapdl.etable = MagicMock(side_effect=record_etable)
    mapdl.get_array = MagicMock(side_effect=record_get_array)

    result = mapdl.get_etable("SMISC", 3, "AVG")

    np.testing.assert_array_equal(result, [1.0])
    assert events == [
        ("etable", ("_ET00000", "SMISC", 3, "AVG")),
        ("get_array", ("ELEM", 1, "ETAB", "_ET00000")),
        ("resolve", "VALUES"),
        ("etable", ("_ET00000", "ERAS")),
    ]


def test_get_etable_cleans_up_temporary_label_on_error():
    mapdl = object.__new__(_MapdlExtended)
    mapdl._etable_lab_counter = 0
    events = []

    def record_etable(*args, **kwargs):
        events.append(("etable", args))

    def raise_get_array(*args):
        events.append(("get_array", args))
        raise RuntimeError("unable to retrieve element table")

    mapdl.etable = MagicMock(side_effect=record_etable)
    mapdl.get_array = MagicMock(side_effect=raise_get_array)

    with pytest.raises(RuntimeError, match="unable to retrieve element table"):
        mapdl.get_etable("SMISC", 3)

    assert events == [
        ("etable", ("_ET00000", "SMISC", 3, "")),
        ("get_array", ("ELEM", 1, "ETAB", "_ET00000")),
        ("etable", ("_ET00000", "ERAS")),
    ]


def test_default_file_type_for_plots(mapdl, cleared):
    prev = mapdl.default_file_type_for_plots

    try:
        assert mapdl.default_file_type_for_plots

        with pytest.raises(ValueError):
            mapdl.default_file_type_for_plots = "dummy"

        mapdl.default_file_type_for_plots = "PNG"
        assert mapdl.default_file_type_for_plots == "PNG"

    finally:
        mapdl.default_file_type_for_plots = prev


@requires("matplotlib")
def test_graphics_backend(mapdl, cleared):
    assert isinstance(mapdl.graphics_backend, GraphicsBackend)

    prev = mapdl.graphics_backend
    try:
        mapdl.graphics_backend = GraphicsBackend.MAPDL
        mapdl.eplot()
    finally:
        mapdl.graphics_backend = prev


@requires("local")
def test_remove_temp_dir_on_exit(mapdl, cleared, tmpdir):
    path = os.path.join(tempfile.gettempdir(), "ansys_" + random_string())
    os.makedirs(path)
    filename = os.path.join(path, "file.txt")
    with open(filename, "w") as f:
        f.write("Hello World")
    assert os.path.exists(filename)

    prev = mapdl.remove_temp_dir_on_exit
    prev_local = mapdl._local
    try:
        mapdl.remove_temp_dir_on_exit = True
        mapdl._local = True  # Sanity check
        mapdl._remove_temp_dir_on_exit(path)
    finally:
        mapdl.remove_temp_dir_on_exit = prev
        mapdl._local = prev_local

    assert os.path.exists(filename) is False
    assert os.path.exists(path) is False


@requires("local")
def test_remove_temp_dir_on_exit_with_launch_mapdl(mapdl, cleared, monkeypatch):
    monkeypatch.delenv("PYMAPDL_PORT", raising=False)
    mapdl_2 = launch_mapdl(remove_temp_dir_on_exit=True)
    try:
        assert mapdl_2.port != mapdl.port
        path_ = mapdl_2.directory
        assert os.path.exists(path_)

        pids = mapdl_2._pids
        assert all([psutil.pid_exists(pid) for pid in pids])  # checking pids too
    finally:
        mapdl_2.exit()

    assert not os.path.exists(path_)
    assert not all([psutil.pid_exists(pid) for pid in pids])


@requires("local")
def test_exit_stops_server_left_in_post1(tmpdir, monkeypatch):
    """Regression test for https://github.com/ansys/pymapdl/issues/4851."""
    monkeypatch.delenv("PYMAPDL_PORT", raising=False)
    ip, port, pid = launch_mapdl_process(
        run_location=str(tmpdir), nproc=1, cleanup_on_exit=False
    )
    server = psutil.Process(pid)

    mapdl_2 = pymapdl.Mapdl(
        ip=ip, port=port, cleanup_on_exit=False, disable_run_at_connect=True
    )
    mapdl_2.post1()
    mapdl_2.exit(save=False, force=True)

    try:
        server.wait(timeout=30)
    except psutil.TimeoutExpired:
        for proc in [*server.children(recursive=True), server]:
            proc.kill()
        pytest.fail("MAPDL kept running after exit() from POST1")


def test_sys(mapdl, cleared):
    assert "hi" in mapdl.sys("echo 'hi'")


@pytest.mark.parametrize(
    "filename,ext,remove_grpc_extra,kedit",
    (
        ("", "", True, "None"),
        ("", "ext", True, "comment"),
        ("mylog", "", False, "None"),
        ("mylog", "ghf", True, "remove"),
    ),
)
def test_lgwrite(mapdl, cleared, filename, ext, remove_grpc_extra, kedit):
    mapdl.k(1, 0, 0, 0, mute=True)
    mapdl.k(2, 2, 0, 0)

    mapdl.lgwrite(filename, ext, kedit=kedit, remove_grpc_extra=remove_grpc_extra)

    if not filename:
        filename = mapdl.jobname

    if not ext:
        ext = "lgw"

    filename_ = f"{filename}.{ext}"
    assert filename_ in mapdl.list_files()
    if mapdl.is_local:
        assert os.path.exists(mapdl.directory / filename_)
    else:
        assert os.path.exists(filename_)

    with open(filename_, "r") as fid:
        content = fid.read()

    if remove_grpc_extra:
        assert "anstmp" not in content
    else:
        assert "anstmp" in content

    if kedit != "remove":
        assert "LGWRITE" in content

    os.remove(filename_)


@requires("matplotlib")
@requires("grpc")
def test_screenshot(mapdl, make_block, tmpdir):
    """Test screenshot capabilities"""
    previous_device = mapdl.file_type_for_plots
    try:
        mapdl.show("TIFF")
        assert "TIFF" == mapdl.file_type_for_plots

        assert mapdl.screenshot() is None
        assert "TIFF" == mapdl.file_type_for_plots

        assert mapdl.screenshot(False) is None
        assert "TIFF" == mapdl.file_type_for_plots

        file_name = mapdl.screenshot(True)
        assert "mapdl_screenshot.png" == file_name
        assert "TIFF" == mapdl.file_type_for_plots
        assert file_name in os.listdir(os.getcwd())

        file_name = mapdl.screenshot(True)
        assert "mapdl_screenshot_1.png" == file_name
        assert "TIFF" == mapdl.file_type_for_plots
        assert file_name in os.listdir(os.getcwd())

        os.remove("mapdl_screenshot.png")
        os.remove(file_name)

        file_name = mapdl.screenshot(str(tmpdir))
        assert "TIFF" == mapdl.file_type_for_plots
        assert os.path.basename(file_name) in os.listdir(str(tmpdir))

        dest = os.path.join(tmpdir, "myscreenshot.png")
        file_name = mapdl.screenshot(dest)
        assert "TIFF" == mapdl.file_type_for_plots
        assert os.path.exists(dest)

        file_name = mapdl.screenshot("myscreenshot.png")
        assert "TIFF" == mapdl.file_type_for_plots
        assert os.path.exists(file_name)
        assert os.path.exists(os.path.join(os.getcwd(), "myscreenshot.png"))
        os.remove(file_name)
    finally:
        mapdl.file_type_for_plots = previous_device


def test_force_command_ignored_not_active_set(mapdl, cleared):
    mapdl.et("", 227)
    mapdl.keyopt(1, 1)  # Thermal-Piezoelectric
    mapdl.n(1, 0, 0, 0)

    with pytest.raises(MapdlCommandIgnoredError):
        mapdl.f(1, "CHRG", 10)


def test_force_command_when_no_nodes(mapdl, cleared):
    mapdl.et(1, 189)
    with pytest.raises(MapdlCommandIgnoredError, match="No nodes defined"):
        mapdl.f(1, "CHRG", 0)


def test_not_correct_et_element(mapdl, cleared):
    with pytest.warns(UserWarning, match="is normal behavior when a CDB file is used"):
        mapdl.et(1, 227)
        mapdl.keyopt(1, 222)


def _build_model(mapdl):
    mapdl.prep7()
    mapdl.et(1, "LINK180")
    mapdl.sectype(1, "LINK")
    mapdl.secdata(1)
    mapdl.mp("EX", 1, 1000)
    mapdl.n(1, 0, 0, 0)
    mapdl.n(2, 1, 0, 0)
    mapdl.e(1, 2)
    mapdl.d(1, "ALL", 0)
    mapdl.d(2, "UY", 0)
    mapdl.d(2, "UZ", 0)
    mapdl.f(2, "FX", 1)
    mapdl.finish()


def _solve_model(mapdl):
    mapdl.finish()
    mapdl.slashsolu()
    response = mapdl.solve(mute=False)
    mapdl.finish()
    return response


@pytest.mark.xfail(
    raises=MapdlgRPCError,
    strict=False,
    reason="MAPDL 25.2 gRPC server can refuse 'Ctrl' with UNIMPLEMENTED on a new connection.",
)
def test_ctrl(mapdl, cleared):
    mapdl.finish()
    mapdl.verify("OFF")
    mapdl._ctrl("set_verb", 5)  # Setting verbosity on the server
    mapdl._ctrl("set_verb", 0)  # Returning to non-verbose
    _build_model(mapdl)
    output = _solve_model(mapdl)
    assert VERIFICATION_BANNER not in output


def test_run_at_connect_does_not_enable_verification_mode(mapdl, cleared):
    mapdl.finish()
    mapdl.verify("OFF")
    try:
        mapdl._run_at_connect()
        _build_model(mapdl)
        output = _solve_model(mapdl)
        assert VERIFICATION_BANNER not in output

        mapdl.finish()
        mapdl.verify()
        output = _solve_model(mapdl)
        assert VERIFICATION_BANNER in output
    finally:
        mapdl.finish()
        mapdl.verify("OFF")


@pytest.mark.skip("This test is removing all loggers, which is not desired")
def test_cleanup_loggers(mapdl, cleared):
    assert mapdl.logger is not None
    assert mapdl.logger.hasHandlers()
    assert mapdl.logger.logger.handlers

    mapdl._cleanup_loggers()

    assert mapdl.logger is not None
    assert mapdl.logger.std_out_handler is None
    assert mapdl.logger.file_handler is None


def test_no_flush_stored(mapdl, cleared):
    assert not mapdl._store_commands
    previous_store_commands = mapdl._store_commands
    previous_stored_commands = mapdl._stored_commands
    try:
        mapdl._store_commands = True
        mapdl._stored_commands = []

        mapdl._flush_stored()

        assert not mapdl._store_commands
        assert mapdl._stored_commands == []
    finally:
        mapdl._store_commands = previous_store_commands
        mapdl._stored_commands = previous_stored_commands


@pytest.mark.parametrize("ip", ["123.45.67.89", "myhostname"])
@stack(*PATCH_MAPDL_START)
def test_ip_hostname_in_start_parm(ip):
    start_parm = {
        "ip": ip,
        "local": False,
        "set_no_abort": False,
        "jobid": 1001,
        "transport_mode": "insecure",
    }

    with patch("socket.gethostbyaddr") as mck_sock:
        mck_sock.return_value = ("myhostname",)
        mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)

        if ip == "myhostname":
            assert mapdl.ip == "123.45.67.99"
        else:
            assert mapdl.ip == ip

        assert mapdl.hostname == "myhostname"
        mapdl.kill_job = lambda x: None  # Avoiding exit
        mapdl.__del__ = lambda x: None  # Avoiding exit
        del mapdl


def test_directory_setter(mapdl, cleared):
    # Testing edge cases
    prev_path = mapdl._path

    with patch(
        "ansys.mapdl.core.Mapdl.inquire", side_effect=MapdlExitedError("mocked error")
    ) as mck_inquire:
        assert prev_path == mapdl.directory

        mck_inquire.assert_called_once()

        mapdl._path = ""
        with pytest.raises(
            MapdlRuntimeError,
            match="MAPDL could NOT provide a path using /INQUIRE or the cached path",
        ):
            mapdl.directory

    mapdl._path = prev_path


def test_cwd_changing_directory(mapdl, cleared):
    prev_path = mapdl._path
    mapdl._path = None

    mapdl.cwd(prev_path)

    assert mapdl._path == prev_path
    assert mapdl.directory == prev_path


@pytest.mark.parametrize(
    "platform, class_, contextmanager",
    [
        [None, pathlib.PurePath, NullContext()],
        ["windows", pathlib.PureWindowsPath, NullContext()],
        ["linux", pathlib.PurePosixPath, NullContext()],
        [
            "Other",
            pathlib.PurePosixPath,
            pytest.warns(UserWarning, match="MAPDL is running on an unknown OS"),
        ],
    ],
)
def test_directory_pathlib(mapdl, cleared, platform, class_, contextmanager):
    with patch.object(mapdl, "_platform", platform):
        with contextmanager:
            assert isinstance(mapdl._wrap_directory("my_path"), class_)


def test_directory_pathlib_value(mapdl, cleared):
    if mapdl.platform == "windows":
        path_rst = f"{mapdl.directory}\\{mapdl.jobname}.rst"
    elif str(mapdl.directory) == "/":
        path_rst = f"/{mapdl.jobname}.rst"
    else:
        path_rst = f"{mapdl.directory}/{mapdl.jobname}.rst"

    assert str(mapdl.directory / f"{mapdl.jobname}.rst") == path_rst


def _make_mapdl_directory(path, files, *, platform="linux", local=False):
    mapdl = object.__new__(_MapdlCore)
    mapdl._platform = platform
    mapdl._local = local
    mapdl.list_files = MagicMock(return_value=files)
    return mapdl, mapdl._wrap_directory(path)


def test_mapdl_directory_is_file_checks_owning_mapdl():
    first = _make_mapdl_directory("/mapdl/first", ["first.rst"])
    second = _make_mapdl_directory("/mapdl/second", ["second.rst"])
    first_directory = first[1]
    second_directory = second[1]

    assert (first_directory / "first.rst").is_file()
    assert not (first_directory / "second.rst").is_file()
    assert (second_directory / "second.rst").is_file()
    assert not (second_directory / "first.rst").is_file()


def test_mapdl_directory_is_file_survives_path_derivation():
    _, directory = _make_mapdl_directory("/mapdl/run", ["result.rst"])

    joined_with_operator = directory / "result.rst"
    joined_with_method = directory.joinpath("result.rst")
    changed_suffix = (directory / "result.out").with_suffix(".rst")
    changed_name = (directory / "other.rst").with_name("result.rst")
    joined_to_parent = (directory / "nested").parent / "result.rst"

    assert joined_with_operator.is_file()
    assert joined_with_method.is_file()
    assert changed_suffix.is_file()
    assert changed_name.is_file()
    assert joined_to_parent.is_file()


def test_remote_mapdl_directory_is_file_ignores_client_filesystem(tmp_path):
    client_file = tmp_path / "client-only.rst"
    client_file.touch()
    platform = {"nt": "windows", "posix": "linux"}[os.name]
    _, directory = _make_mapdl_directory(tmp_path, [], platform=platform)

    assert not (directory / client_file.name).is_file()


def test_local_mapdl_directory_does_not_report_directory_as_file(tmp_path):
    child_directory = tmp_path / "child"
    child_directory.mkdir()
    platform = {"nt": "windows", "posix": "linux"}[os.name]
    _, directory = _make_mapdl_directory(
        tmp_path, [child_directory.name], platform=platform, local=True
    )

    assert not (directory / child_directory.name).is_file()


def test_mapdl_directory_is_file_rejects_nested_path():
    _, directory = _make_mapdl_directory("/mapdl/run", ["result.rst"])

    with pytest.raises(ValueError, match="direct children"):
        (directory / "nested" / "result.rst").is_file()


def test_mapdl_directory_is_file_raises_when_mapdl_no_longer_exists():
    mapdl, directory = _make_mapdl_directory("/mapdl/run", ["result.rst"])
    result_file = directory / "result.rst"
    del mapdl
    gc.collect()

    with pytest.raises(ReferenceError, match="no longer exists"):
        result_file.is_file()


def test_windows_mapdl_directory_is_file_is_case_insensitive():
    _, directory = _make_mapdl_directory(
        "C:/mapdl/run", ["RESULT.RST"], platform="windows"
    )

    assert (directory / "result.rst").is_file()


def test_mapdl_directory_is_file_with_mapdl(mapdl, cleared, tmp_path):
    filename = "pymapdl_directory_is_file.txt"
    source = tmp_path / filename
    source.write_text("MAPDL-aware path", encoding="utf-8")
    mapdl.upload(source)

    try:
        assert (mapdl.directory / filename).is_file()
    finally:
        mapdl.slashdelete(filename)


def test_load_not_raising_warning():
    assert os.path.exists(FIRST_TIME_FILE)

    os.remove(FIRST_TIME_FILE)

    with catch_warnings(record=True):
        reload(pymapdl)


@pytest.mark.parametrize(
    "python_version,minimal_version,deprecating,context",
    [
        ((3, 9, 10), (3, 9), False, catch_warnings(record=True)),  # standard case
        (
            (3, 9, 10),
            (3, 9),
            True,
            pytest.warns(UserWarning, match="will be dropped in the next minor"),
        ),
        (
            (3, 9, 10),
            (3, 10),
            False,
            pytest.warns(
                UserWarning, match="It is recommended you use a newer version of Python"
            ),
        ),
        (
            (3, 9, 10),
            (3, 10),
            True,
            pytest.warns(
                UserWarning, match="It is recommended you use a newer version of Python"
            ),
        ),
    ],
)
def test_raising_warns(python_version, minimal_version, deprecating, context):
    # To trigger the warnings
    os.remove(FIRST_TIME_FILE)

    def func(*args, **kwargs):
        return python_version

    # We can't use "reload" here because it seems to remove the patching
    with (
        patch("ansys.mapdl.core.helpers.get_python_version", func),
        patch("ansys.mapdl.core.DEPRECATING_MINIMUM_PYTHON_VERSION", deprecating),
        patch("ansys.mapdl.core.MINIMUM_PYTHON_VERSION", minimal_version),
        context,
    ):
        pymapdl.helpers.run_first_time()

    # Assert warnings won't be retrigger
    with catch_warnings(record=True):
        reload(pymapdl)

    pymapdl.helpers.run_first_time()


def test_max_cmd_len(mapdl):
    with pytest.raises(
        ValueError, match="Maximum command length must be less than 640 characters"
    ):
        cmd = "a" * 640
        mapdl.run(cmd)


def test_max_cmd_len_mapdlgrpc(mapdl):
    with pytest.raises(
        ValueError, match="Maximum command length must be less than 640 characters"
    ):
        cmd = "a" * 640
        mapdl._run(cmd)


def test_comment_on_debug_mode(mapdl, cleared):
    loglevel = mapdl.logger.logger.level

    mapdl.logger.logger.level = logging.ERROR
    with patch("ansys.mapdl.core.Mapdl.com") as mockcom:
        mapdl.parameters["asdf"] = [1, 2, 3]
    mockcom.assert_not_called()

    mapdl.logger.logger.level = logging.DEBUG
    with patch("ansys.mapdl.core.Mapdl.com") as mockcom:
        mapdl.parameters["asdf"] = [1, 2, 3]
    mockcom.assert_called_once_with("Entering in non_interactive mode")

    mapdl.logger.logger.level = loglevel


@patch("ansys.mapdl.core.errors.N_ATTEMPTS", 2)
@patch("ansys.mapdl.core.errors.MULTIPLIER_BACKOFF", 1)
@pytest.mark.parametrize("is_exited", [True, False])
def test_timeout_when_exiting(mapdl, is_exited):
    from ansys.mapdl.core import errors

    def raise_exception(*args, **kwargs):
        from grpc import RpcError

        e = RpcError("My patched error")
        e.code = lambda: grpc.StatusCode.ABORTED
        e.details = lambda: "My gRPC error details"

        # Simulating MAPDL exiting by force
        mapdl._exited = is_exited

        raise e

    handle_generic_grpc_error = errors.handle_generic_grpc_error

    try:
        with (
            patch("ansys.mapdl.core.mapdl_grpc.pb_types.CmdRequest") as mock_cmdrequest,
            patch(
                "ansys.mapdl.core.mapdl_grpc.MapdlGrpc.is_alive",
                new_callable=PropertyMock,
            ) as mock_is_alive,
            patch.object(mapdl, "_connect") as mock_connect,
            patch(
                "ansys.mapdl.core.errors.handle_generic_grpc_error", autospec=True
            ) as mock_handle,
            patch.object(mapdl, "_exit_mapdl") as mock_exit_mapdl,
        ):
            mock_exit_mapdl.return_value = None  # Avoid exiting
            mock_is_alive.return_value = False
            mock_connect.return_value = None  # patched to avoid timeout
            mock_cmdrequest.side_effect = raise_exception
            mock_handle.side_effect = handle_generic_grpc_error

            with pytest.raises(MapdlExitedError):
                mapdl.prep7()

            # After
            assert mapdl._exited

            assert mock_handle.call_count == 1

            if is_exited:
                # Checking no trying to reconnect
                assert mock_connect.call_count == 0
                assert mock_cmdrequest.call_count == 1
                assert mock_is_alive.call_count == 1

            else:
                assert mock_connect.call_count == errors.N_ATTEMPTS
                assert mock_cmdrequest.call_count == errors.N_ATTEMPTS + 1
                assert mock_is_alive.call_count == errors.N_ATTEMPTS + 1

    finally:
        mapdl._exited = False


@pytest.mark.parametrize(
    "cmd,arg",
    (
        ("block", None),
        ("nsel", None),
        ("esel", None),
        ("ksel", None),
        ("modopt", None),
    ),
)
def test_none_as_argument(mapdl, cmd, arg):
    mapdl.clear()
    mapdl.prep7()

    if "sel" in cmd:
        kwargs = {"wraps": mapdl._run}
    else:
        kwargs = {}

    with patch.object(mapdl, "_run", **kwargs) as mock_run:
        mock_run.assert_not_called()

        func = getattr(mapdl, cmd)
        out = func(arg)

        mock_run.assert_called()

        if "sel" in cmd:
            assert isinstance(out, np.ndarray)
            assert len(out) == 0

        cmd = mock_run.call_args_list[0].args[0]
        assert isinstance(cmd, str)
        assert "NONE" in cmd.upper()


@pytest.mark.parametrize("func", ["ksel", "lsel", "asel", "vsel"])
def test_none_on_selecting(mapdl, cleared, func):
    mapdl.block(0, 1, 0, 1, 0, 1)

    selfunc = getattr(mapdl, func)

    assert len(selfunc("all")) > 0
    assert len(selfunc(None)) == 0


@requires("pyvista")
def test_requires_package_speed():
    from ansys.mapdl.core.misc import requires_package

    @requires_package("pyvista")
    def my_func(i):
        return i + 1

    for i in range(1_000_000):
        my_func(i)


@pytest.mark.parametrize("start_instance", [True, False])
@pytest.mark.parametrize("exited", [True, False])
@pytest.mark.parametrize("launched", [True, False])
@pytest.mark.parametrize("cleanup_on_exit", [True, False])
def test_garbage_clean_del(start_instance, exited, launched, cleanup_on_exit):
    from ansys.mapdl.core import Mapdl

    class DummyMapdl(Mapdl):
        def __init__(self):
            pass

    with patch.object(DummyMapdl, "_release_resources") as mock_release:
        mock_release.return_value = None

        # Setup
        mapdl = DummyMapdl()
        mapdl._path = ""

        # Config
        mapdl._start_instance = start_instance
        mapdl._exited = exited
        mapdl._launched = launched
        mapdl._cleanup = cleanup_on_exit  # mirrors cleanup_on_exit parameter

        del mapdl

        should_release = not exited and start_instance and launched and cleanup_on_exit
        if should_release:
            mock_release.assert_called_once()
        else:
            mock_release.assert_not_called()


@stack(*PATCH_MAPDL_START)
def test_exit_is_idempotent():
    """Calling exit() twice must not error and _release_resources is called once."""
    start_parm = {
        "ip": "123.45.67.99",
        "local": True,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)

    with patch.object(mapdl, "_release_resources") as mock_release:
        mock_release.side_effect = lambda *a, **kw: setattr(mapdl, "_exited", True)

        mapdl.exit(force=True)
        mapdl.exit(force=True)  # second call must be a no-op

        mock_release.assert_called_once()

    mapdl.__del__ = lambda: None  # prevent cleanup on GC


@pytest.mark.parametrize("save", [False, True])
@stack(*PATCH_MAPDL_START)
def test_exit_releases_resources_when_lazy_cleanup_marks_exited(save):
    """A failed lazy cleanup cannot short-circuit client resource teardown."""
    start_parm = {
        "ip": "123.45.67.99",
        "local": False,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }
    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)

    def fail_cleanup():
        mapdl._exited = True
        raise RuntimeError("cleanup RPC failed")

    with (
        patch.object(mapdl, "_cleanup_lazy_array_parameters", side_effect=fail_cleanup),
        patch.object(mapdl, "_release_resources") as mock_release,
        patch.object(mapdl, "save") as mock_save,
        pytest.raises(RuntimeError, match="cleanup RPC failed"),
    ):
        mapdl.exit(save=save, force=True)

    mock_release.assert_called_once()
    mock_save.assert_not_called()
    mapdl.__del__ = lambda: None


@stack(*PATCH_MAPDL_START)
def test_release_resources_closes_channel():
    """_release_resources() must close the gRPC channel."""
    from unittest.mock import MagicMock

    start_parm = {
        "ip": "123.45.67.99",
        "local": False,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)

    # Replace the stub channel (an empty string from the patch) with a real mock.
    mock_channel = MagicMock()
    mapdl._channel = mock_channel

    with (
        patch.object(mapdl, "_exit_mapdl"),
        patch.object(mapdl, "_cleanup_loggers"),
    ):
        mapdl._release_resources()

    mock_channel.close.assert_called_once()
    assert mapdl._exited

    mapdl.__del__ = lambda: None  # prevent double cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_release_resources_logs_on_deterministic_exit_path():
    """``_release_resources(cleanup_loggers=True)`` must log defensively.

    Complements ``test_release_resources_suppresses_logging_when_called_like_del``:
    on the deterministic ``exit()`` path (``cleanup_loggers=True``), failures
    while joining PIPE-drainer threads or closing the gRPC channel must still
    be logged, since logging is reliable there.
    """
    from unittest.mock import MagicMock

    start_parm = {
        "ip": "123.45.67.99",
        "local": False,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._channel = MagicMock()  # replace stub with real mock

    with (
        patch.object(mapdl, "_exit_mapdl"),
        patch.object(mapdl, "_cleanup_loggers"),
        patch.object(
            mapdl, "_join_pipe_drainer_threads", side_effect=RuntimeError("boom")
        ),
        patch.object(mapdl, "_close_grpc_channel", side_effect=RuntimeError("boom")),
        patch.object(mapdl, "_log") as mock_log,
    ):
        mapdl._release_resources(cleanup_loggers=True)

    assert mock_log.debug.call_count == 2
    assert mapdl._exited

    mapdl.__del__ = lambda: None  # prevent double cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_release_resources_calls_cleanup_loggers():
    """_release_resources() must wire _cleanup_loggers()."""
    from unittest.mock import MagicMock

    start_parm = {
        "ip": "123.45.67.99",
        "local": False,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._channel = MagicMock()  # replace stub with real mock

    with (
        patch.object(mapdl, "_exit_mapdl"),
        patch.object(mapdl, "_cleanup_loggers") as mock_loggers,
    ):
        mapdl._release_resources()

    mock_loggers.assert_called_once()
    assert mapdl._exited

    mapdl.__del__ = lambda: None  # prevent double cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_release_resources_suppresses_logging_when_called_like_del():
    """``_release_resources(cleanup_loggers=False)`` must not log on failure.

    Regression test for https://github.com/ansys/pymapdl/issues/4728: when
    called the way ``__del__`` calls it (``cleanup_loggers=False``), failures
    while joining PIPE-drainer threads or closing the gRPC channel must not
    be logged, since logging can be unreliable during interpreter shutdown.
    """
    from unittest.mock import MagicMock

    start_parm = {
        "ip": "123.45.67.99",
        "local": False,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._channel = MagicMock()  # replace stub with real mock

    with (
        patch.object(mapdl, "_exit_mapdl"),
        patch.object(mapdl, "_cleanup_loggers"),
        patch.object(
            mapdl, "_join_pipe_drainer_threads", side_effect=RuntimeError("boom")
        ),
        patch.object(mapdl, "_close_grpc_channel", side_effect=RuntimeError("boom")),
        patch.object(mapdl, "_log") as mock_log,
    ):
        mapdl._release_resources(cleanup_loggers=False)

    mock_log.debug.assert_not_called()
    assert mapdl._exited

    mapdl.__del__ = lambda: None  # prevent double cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_del_honours_cleanup_on_exit_false():
    """When cleanup_on_exit=False, __del__ must not call _release_resources."""
    start_parm = {
        "ip": "123.45.67.99",
        "local": True,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._cleanup = False  # mirrors cleanup_on_exit=False

    with patch.object(type(mapdl), "_release_resources") as mock_release:
        mock_release.return_value = None
        mapdl.__del__()

    mock_release.assert_not_called()

    mapdl._cleanup = True
    mapdl.__del__ = lambda: None  # prevent cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_del_early_exit_joins_pipe_drainer_threads():
    """``__del__``'s early-exit branch must not leak PIPE-drainer threads.

    Regression test for https://github.com/ansys/pymapdl/issues/4728: when
    the full teardown in ``_release_resources`` is skipped (for example
    ``cleanup_on_exit=False``), the stdout/stderr/startup PIPE-drainer
    threads must still be joined, not just the gRPC channel closed.
    """
    start_parm = {
        "ip": "123.45.67.99",
        "local": True,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._cleanup = False  # mirrors cleanup_on_exit=False, hits the early exit

    with (
        patch.object(type(mapdl), "_release_resources") as mock_release,
        patch.object(mapdl, "_close_grpc_channel") as mock_close_channel,
        patch.object(mapdl, "_join_pipe_drainer_threads") as mock_join_threads,
    ):
        mapdl.__del__()

    mock_release.assert_not_called()
    mock_close_channel.assert_called_once_with(exiting=True)
    mock_join_threads.assert_called_once_with(exiting=True)
    assert mapdl._exited is True

    mapdl._cleanup = True
    mapdl.__del__ = lambda: None  # prevent cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_del_does_not_cleanup_loggers():
    """``__del__`` must never tear down the (shared) logger.

    The logger and its handlers are shared, process-wide ``logging`` state.
    Closing them from garbage-collection-driven code can race with another,
    still-alive ``Mapdl`` instance still logging through the same handler
    (surfacing as ``ValueError: I/O operation on closed file`` or
    ``AttributeError`` on ``self._log`` elsewhere). Only the explicit
    :meth:`exit` path is allowed to release logging resources.
    """
    start_parm = {
        "ip": "123.45.67.99",
        "local": True,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._cleanup = True  # mirrors cleanup_on_exit=True regardless of env

    with patch.object(mapdl, "_release_resources") as mock_release:
        mapdl.__del__()

    mock_release.assert_called_once()
    _, kwargs = mock_release.call_args
    assert kwargs.get("cleanup_loggers") is False

    mapdl.__del__ = lambda: None  # prevent double cleanup on GC


@stack(*PATCH_MAPDL_START)
def test_exit_cleans_up_loggers_but_del_does_not():
    """``exit()`` releases logger resources; ``__del__`` leaves them alone."""
    from unittest.mock import MagicMock

    start_parm = {
        "ip": "123.45.67.99",
        "local": True,
        "set_no_abort": False,
        "launched": True,
        "start_instance": True,
        "transport_mode": "insecure",
    }

    mapdl = pymapdl.Mapdl(disable_run_at_connect=False, **start_parm)
    mapdl._channel = MagicMock()

    with (
        patch.object(mapdl, "_exit_mapdl"),
        patch.object(mapdl, "_cleanup_loggers") as mock_loggers,
    ):
        mapdl.exit(force=True)

    mock_loggers.assert_called_once()

    mapdl.__del__ = lambda: None  # prevent cleanup on GC


@pytest.mark.parametrize("prop", ["mute"])
def test_muted(mapdl, prop):
    assert not mapdl.mute

    with mapdl.muted:
        assert mapdl.mute
        assert mapdl.prep7() is None

    assert not mapdl.mute


@pytest.mark.xfail(
    reason="Temporarily failing due to changes in _set_no_abort method implementation"
)
@requires("ansys-tools-common")
@patch(
    "ansys.tools.common.path.path._get_application_path",
    lambda *args, **kwargs: "path/to/mapdl/executable",
)
@patch("ansys.tools.common.path.path._version_from_path", lambda *args, **kwargs: 242)
@stack(*PATCH_MAPDL)
@pytest.mark.parametrize("set_no_abort", [True, False, None])
def test_set_no_abort_parameter_passing(monkeypatch, set_no_abort):
    """Test that set_no_abort parameter is correctly passed from launch_mapdl to MapdlGrpc."""
    monkeypatch.delenv("PYMAPDL_START_INSTANCE", False)

    with (
        patch(
            "ansys.mapdl.core.launcher.connection.MapdlGrpc", autospec=True
        ) as MockMapdlGrpc,
        patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc.__del__", return_value=None),
    ):
        mapdl = launch_mapdl(
            set_no_abort=set_no_abort,
            start_instance=start_instance,
            transport_mode="insecure",
        )

    # Verify MapdlGrpc was instantiated with the correct set_no_abort value
    MockMapdlGrpc.assert_called_once()
    call_kwargs = MockMapdlGrpc.call_args.kwargs
    assert "set_no_abort" in call_kwargs
    assert (
        call_kwargs["set_no_abort"] == set_no_abort
    ), f"Expected set_no_abort={set_no_abort}, got {call_kwargs['set_no_abort']}"


@pytest.mark.skipif(
    True,
    reason="Temporarily failing due to changes in _set_no_abort method implementation",
)
@pytest.mark.parametrize("set_no_abort", [True, False, None])
def test_set_no_abort_method_execution(set_no_abort):
    """Test that _set_no_abort method correctly executes /NERR command based on parameter."""

    with (
        patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc._connect", return_value=None),
        patch(
            "ansys.mapdl.core.mapdl_grpc.MapdlGrpc._create_channel", return_value=None
        ),
        patch(
            "ansys.mapdl.core.mapdl_grpc.MapdlGrpc._subscribe_to_channel",
            return_value=None,
        ),
        patch(
            "ansys.mapdl.core.mapdl_grpc.MapdlGrpc._run_at_connect", return_value=None
        ),
        patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc._verify_local", return_value=None),
        patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc._cache_pids", return_value=None),
        patch(
            "ansys.mapdl.core.mapdl_grpc.MapdlGrpc._create_session", return_value=None
        ),
        patch(
            "ansys.mapdl.core.mapdl_grpc.MapdlGrpc._check_mapdl_os",
            return_value="linux",
        ),
        patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc.run", return_value="") as mock_run,
    ):
        # Create a minimal MapdlGrpc instance
        from ansys.mapdl.core.mapdl_grpc import MapdlGrpc

        start_parm = {
            "ip": "127.0.0.1",
            "port": 50052,
            "cleanup_on_exit": False,
        }

        MapdlGrpc(set_no_abort=set_no_abort, disable_run_at_connect=True, **start_parm)

    # Verify /NERR command was issued based on set_no_abort value
    if set_no_abort is None or set_no_abort:
        # Check that run was called with /NERR command
        calls = [str(call.args[0]).upper() for call in mock_run.call_args_list]
        assert any(
            "/NERR,,,-1" in call for call in calls
        ), f"Expected /NERR command when set_no_abort={set_no_abort}"
    else:
        # When set_no_abort is False, /NERR should not be called
        calls = [str(call.args[0]).upper() for call in mock_run.call_args_list]
        assert not any(
            "/NERR" in call for call in calls
        ), f"Unexpected /NERR command when set_no_abort={set_no_abort}"


class TestSelectionOnNonInteractive:
    """Test selection commands in non-interactive mode."""

    @pytest.fixture(scope="class", autouse=True)
    def setup(self, mapdl):
        self.mapdl = mapdl

        mapdl.clear()
        mapdl.prep7()
        mapdl.block(0, 1, 0, 1, 0, 1)
        mapdl.et(1, 186)
        mapdl.esize(0.25)
        mapdl.vmesh("ALL")

    @pytest.mark.parametrize("func", ["nsel", "esel", "ksel", "lsel", "asel"])
    @pytest.mark.parametrize("sel_type", ["S", "R", "U", "A"])
    def test_selection_on_non_interactive(self, mapdl, func, sel_type):
        mapdl.allsel()

        function = getattr(mapdl, func)

        if func == "nsel":
            checker = lambda: mapdl.mesh.nnum
        elif func == "esel":
            checker = lambda: mapdl.mesh.enum
        elif func == "ksel":
            checker = lambda: mapdl.geometry.knum
        elif func == "lsel":
            checker = lambda: mapdl.geometry.lnum
        elif func == "asel":
            checker = lambda: mapdl.geometry.anum

        function("S", vmin=1, vmax=3)
        assert np.allclose(checker(), [1, 2, 3])

        with mapdl.non_interactive:
            if sel_type == "A":
                function(sel_type, vmin=5)
            else:
                function(sel_type, vmin=2)

        if sel_type in ["S", "R"]:
            assert np.allclose(checker(), [2])
        elif sel_type == "U":
            assert np.allclose(checker(), [1, 3])
        elif sel_type == "A":
            assert np.allclose(checker(), [1, 2, 3, 5])


def test_rpsd(mapdl, psd_analysis):
    """Test the rpsd command."""
    mapdl.post26()
    output = mapdl.rpsd(3, 2, "", 1, 2)
    assert isinstance(output, np.ndarray)
    assert output.shape == (64, 1)


def test_osresult(mapdl, solved_box):
    mapdl.solution()

    mapdl.outres("ALL", "NONE")
    mapdl.osresult("S", "Y", "ALL")  # Stress Y component
    mapdl.osresult("S", "EQV", "ALL")  # Equivalent stress
    mapdl.osresult("EPPL", "INT", "ALL")  # Plastic strain intensity

    assert "S" in mapdl.osresult("STATUS")
    assert "Y" in mapdl.osresult("STATUS")
    assert "EQV" in mapdl.osresult("STATUS")
    assert "EPPL" in mapdl.osresult("STATUS")
    assert "INT" in mapdl.osresult("STATUS")


@requires("pandas")
def test_osresult_to_list_and_dataframe(mapdl, solved_box):
    import pandas as pd

    mapdl.solution()

    mapdl.outres("ALL", "NONE")
    mapdl.osresult("S", "Y", "ALL")  # Stress Y component
    mapdl.osresult("S", "EQV", "ALL")  # Equivalent stress
    mapdl.osresult("EPPL", "INT", "ALL")  # Plastic strain intensity

    expected_list = [["SY", "ALL", ""], ["SEQV", "ALL", ""], ["EPPLINT", "ALL", ""]]
    assert (
        mapdl.osresult("STATUS").to_list() == expected_list
    ), "Status should contain the requested results"

    expected_df = pd.DataFrame(
        data=expected_list, columns=["ITEM", "FREQUENCY", "COMPONENT"]
    )
    assert (
        mapdl.osresult("STATUS").to_dataframe().equals(expected_df)
    ), "DataFrame should match the expected results"


@pytest.mark.xfail(
    reason="Bug in v25R2, osresult lists results as many times as issued",
    strict=True,
)
def test_osresult_multiple(mapdl, solved_box):
    mapdl.solution()

    mapdl.outres("ALL", "NONE")
    for i in range(3):
        mapdl.osresult("EPPL", "INT", "ALL")

    assert (
        mapdl.osresult("STATUS").count("EPPLINT") == 1
    ), "EPPLINT should only be listed once in the status"


@pytest.mark.xfail(
    reason="Bug? PRESOL cannot retrieve osresult data",
    strict=True,
)
def test_osresult_presol(mapdl, solved_box):
    mapdl.solution()

    mapdl.outres("ALL", "NONE")
    mapdl.osresult("S", "Y", "ALL")  # Stress Y component

    mapdl.solve()
    mapdl.post1()

    assert mapdl.presol("SRES", "SY")


############################
# MAPDL LOOP TESTS
# ----------------
# Unit tests for the ``Mapdl.do`` and ``Mapdl.dowhile`` loop context managers.

# These tests use a lightweight fake rather than live MAPDL. The fake inherits
# the real non-interactive context, so the tests cover shared command buffering
# and verify that failed loops discard incomplete blocks.


def test_do_emits_do_and_enddo_real_mapdl(mapdl):
    mapdl.clear()
    mapdl.prep7()
    with mapdl.do("i", 1, 10, 2):
        mapdl.run("N,i,i,0,0")

    assert mapdl.mesh.n_node == 5

    mapdl.parameters["cont"] = 3
    with mapdl.dowhile("cont"):
        mapdl.run("cont = cont - 1")

    assert mapdl.parameters["cont"] == 0


def test_do_emits_do_and_enddo(fake_mapdl):
    with fake_mapdl.do("i", 1, 10, 2):
        fake_mapdl.run("N,i,i,0,0")

    assert fake_mapdl.sent_commands == ["*DO,i,1,10,2", "N,i,i,0,0", "*ENDDO"]
    assert fake_mapdl._do_loop_level == 0
    assert fake_mapdl._stored_commands == []


def test_dowhile_emits_dowhile_and_enddo(fake_mapdl):
    with fake_mapdl.dowhile("cont"):
        fake_mapdl.run("cont = cont - 1")

    assert fake_mapdl.sent_commands == ["*DOWHILE,cont", "cont = cont - 1", "*ENDDO"]
    assert fake_mapdl._do_loop_level == 0
    assert fake_mapdl._stored_commands == []


def test_do_enters_and_exits_non_interactive_when_not_already_active(fake_mapdl):
    assert fake_mapdl._store_commands is False

    with fake_mapdl.do("i", 1, 10):
        assert fake_mapdl._store_commands is True
        assert fake_mapdl._stored_commands == ["*DO,i,1,10,"]

    assert fake_mapdl._store_commands is False
    assert fake_mapdl._stored_commands == []
    assert fake_mapdl.sent_commands == ["*DO,i,1,10,", "*ENDDO"]


def test_do_does_not_reenter_non_interactive_when_already_active(fake_mapdl):
    with fake_mapdl.non_interactive:
        assert fake_mapdl._store_commands is True

        with fake_mapdl.do("i", 1, 10):
            fake_mapdl.run("body")

        # The nested ``do`` did not flush or exit non-interactive mode
        # itself: everything is still buffered.
        assert fake_mapdl._store_commands is True
        assert fake_mapdl._stored_commands == ["*DO,i,1,10,", "body", "*ENDDO"]
        assert fake_mapdl.sent_commands == []

    assert fake_mapdl._store_commands is False
    assert fake_mapdl._stored_commands == []
    assert fake_mapdl.sent_commands == ["*DO,i,1,10,", "body", "*ENDDO"]


def test_nested_do_and_dowhile_share_the_same_loop_counter(fake_mapdl):
    with fake_mapdl.do("i", 1, 10):
        assert fake_mapdl._do_loop_level == 1
        with fake_mapdl.dowhile("j"):
            assert fake_mapdl._do_loop_level == 2
            fake_mapdl.run("body")
        assert fake_mapdl._do_loop_level == 1

    assert fake_mapdl._do_loop_level == 0
    assert fake_mapdl.sent_commands == [
        "*DO,i,1,10,",
        "*DOWHILE,j",
        "body",
        "*ENDDO",
        "*ENDDO",
    ]


def test_do_loop_nesting_limit_is_enforced(fake_mapdl):
    contexts = [fake_mapdl.do("i", 1, 2) for _ in range(MAX_DO_LOOP_LEVEL + 1)]

    entered = []
    with pytest.raises(MapdlDoLoopLimitError):
        for context in contexts:
            context.__enter__()
            entered.append(context)

    assert fake_mapdl._do_loop_level == MAX_DO_LOOP_LEVEL

    # Clean up the loops we did manage to open.
    for context in reversed(entered):
        context.__exit__(None, None, None)

    assert fake_mapdl._do_loop_level == 0


def test_do_loop_level_is_restored_after_the_limit_is_hit(fake_mapdl):
    for _ in range(MAX_DO_LOOP_LEVEL):
        fake_mapdl.do("i", 1, 2).__enter__()

    with pytest.raises(MapdlDoLoopLimitError):
        with fake_mapdl.do("i", 1, 2):
            pass  # pragma: no cover - should never execute the body

    # The failed attempt to open a loop must not have incremented the
    # counter.
    assert fake_mapdl._do_loop_level == MAX_DO_LOOP_LEVEL


def test_exception_in_do_loop_skips_enddo_and_discards_commands(fake_mapdl):
    with pytest.raises(ValueError, match="boom"):
        with fake_mapdl.do("i", 1, 10):
            fake_mapdl.run("body")
            raise ValueError("boom")

    assert fake_mapdl._do_loop_level == 0
    assert fake_mapdl._store_commands is False

    # No '*ENDDO' was ever queued, and nothing was actually sent to MAPDL:
    # the whole (invalid, unterminated) block was discarded on exit.
    assert fake_mapdl.sent_commands == []

    # Regression: the buffer backing 'non_interactive' must be truncated,
    # not just marked inactive, so the incomplete '*DO' block cannot survive
    # to leak into a later, unrelated flush.
    assert fake_mapdl._stored_commands == []


def test_partial_do_block_does_not_leak_into_a_later_flush(fake_mapdl):
    """A failed ``do`` loop must not poison a subsequent, unrelated one."""
    with pytest.raises(ValueError, match="boom"):
        with fake_mapdl.do("i", 1, 10):
            fake_mapdl.run("body")
            raise ValueError("boom")

    assert fake_mapdl._stored_commands == []
    assert fake_mapdl.sent_commands == []

    # A later, successful loop must only contain its own commands: none of
    # the aborted '*DO,i,1,10,'/'body' fragments should have leaked in.
    with fake_mapdl.do("j", 1, 5):
        fake_mapdl.run("N,j,j,0,0")

    assert fake_mapdl.sent_commands == ["*DO,j,1,5,", "N,j,j,0,0", "*ENDDO"]
    assert fake_mapdl._stored_commands == []


def test_exception_inside_user_owned_non_interactive_discards_everything(fake_mapdl):
    """A nested ``do`` raising inside a user-owned ``non_interactive`` block
    must not leave a dangling partial block behind either."""
    with pytest.raises(ValueError, match="boom"):
        with fake_mapdl.non_interactive:
            with fake_mapdl.do("i", 1, 10):
                fake_mapdl.run("body")
            raise ValueError("boom")

    # The inner loop closed cleanly, but the outer, user-owned block never
    # got to flush because of the exception raised after it: nothing must
    # have been sent, and the buffer must be empty afterward.
    assert fake_mapdl.sent_commands == []
    assert fake_mapdl._stored_commands == []
    assert fake_mapdl._store_commands is False

    # A later, unrelated 'do' loop must not see any leftovers either.
    with fake_mapdl.do("k", 1, 3):
        fake_mapdl.run("N,k,k,0,0")

    assert fake_mapdl.sent_commands == ["*DO,k,1,3,", "N,k,k,0,0", "*ENDDO"]


def test_exception_in_nested_do_loop_preserves_prior_buffered_commands(fake_mapdl):
    """A failing ``do`` loop nested inside a user-owned ``non_interactive``
    block must only discard its own (incomplete) commands, not whatever was
    legitimately buffered before it."""
    with fake_mapdl.non_interactive:
        fake_mapdl.run("earlier command")

        with pytest.raises(ValueError, match="boom"):
            with fake_mapdl.do("i", 1, 10):
                fake_mapdl.run("body")
                raise ValueError("boom")

        # Only the aborted loop's commands were dropped: the command
        # buffered before it is still there, and the outer block is still
        # active (the exception did not escape it).
        assert fake_mapdl._stored_commands == ["earlier command"]
        assert fake_mapdl._store_commands is True

        fake_mapdl.run("later command")

    assert fake_mapdl.sent_commands == ["earlier command", "later command"]
    assert fake_mapdl._stored_commands == []


@pytest.fixture
def blocked_mapdl(mapdl):
    mapdl.blocked_commands = ["/SYS", "/SYP", "/INPUT"]
    yield mapdl
    mapdl.blocked_commands = []


def test_blocked_commands_default_is_empty(mapdl):
    assert mapdl.blocked_commands == frozenset()


def test_blocked_command_run_raises(blocked_mapdl):
    with pytest.raises(MapdlCommandBlockedError, match="matched '/SYS'"):
        blocked_mapdl.run("/SYS,echo x")


def test_blocked_sys_does_not_block_internal_file_listing(blocked_mapdl):
    with pytest.raises(MapdlCommandBlockedError, match="matched '/SYS'"):
        blocked_mapdl.sys("echo x")
    # list_files() and the remote input/flush paths use '/SYS' internally.
    assert "hi" in blocked_mapdl._sys("echo hi")
    assert isinstance(blocked_mapdl.list_files(), list)


def test_blocked_command_batch_sends_nothing(blocked_mapdl, cleared):
    with pytest.raises(MapdlCommandBlockedError, match="matched '/SYP'"):
        blocked_mapdl.input_strings(["*SET,BLKTEST,1", "/SYP,echo x"])
    assert "BLKTEST" not in blocked_mapdl.parameters

    # The same command runs unblocked, so the absence above is the block.
    blocked_mapdl.blocked_commands = []
    blocked_mapdl.input_strings("*SET,BLKTEST,1")
    assert "BLKTEST" in blocked_mapdl.parameters
    assert blocked_mapdl.parameters["BLKTEST"] == 1


def test_blocked_command_non_interactive_raises_at_call(blocked_mapdl, cleared):
    with blocked_mapdl.non_interactive:
        with pytest.raises(MapdlCommandBlockedError, match="matched '/SYS'"):
            blocked_mapdl.run("/SYS,echo x")


def test_blocked_command_text_inside_com_is_allowed(blocked_mapdl):
    response = blocked_mapdl.com("note $/SYS")
    assert "note $/SYS" in response


def test_blocked_input_file_raises(blocked_mapdl, tmp_path):
    path = tmp_path / "blocked_input.inp"
    path.write_text("*SET,BLKINPUT,1\n")
    with pytest.raises(MapdlCommandBlockedError, match="matched '/INP'"):
        blocked_mapdl.input(str(path))
    assert "BLKINPUT" not in blocked_mapdl.parameters


def test_blocked_input_does_not_block_non_interactive_flush(blocked_mapdl, cleared):
    with blocked_mapdl.non_interactive:
        blocked_mapdl.run("*SET,BLKFLUSH,5")
    assert blocked_mapdl.parameters["BLKFLUSH"] == 5


def test_unrelated_commands_run_with_commands_blocked(blocked_mapdl, cleared):
    blocked_mapdl.prep7()
    blocked_mapdl.input_strings(["/PREP7"])
    assert blocked_mapdl.parameters.routine == "PREP7"
