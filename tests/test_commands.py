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

import inspect
import logging
import types
from unittest.mock import MagicMock, patch

import pytest

from ansys.mapdl.core.commands import (
    CMD_BC_LISTING,
    CMD_LISTING,
    BoundaryConditionsListingOutput,
    CommandListingOutput,
    CommandOutput,
    Commands,
    StringWithLiteralRepr,
)
from ansys.mapdl.core.errors import MapdlRuntimeError
from ansys.mapdl.core.examples.verif_files import vmfiles
from ansys.mapdl.core.mapdl_extended import _MapdlExtended
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc
from conftest import NullContext, TestClass, has_dependency, requires
import numpy as np

if has_dependency("pandas"):
    import pandas as pd

LIST_OF_INQUIRE_FUNCTIONS = [
    "ndinqr",
    "elmiqr",
    "kpinqr",
    "lsinqr",
    "arinqr",
    "vlinqr",
    "rlinqr",
    "gapiqr",
    "masiqr",
    "ceinqr",
    "cpinqr",
    "csyiqr",
    "etyiqr",
    "foriqr",
    "sectinqr",
    "mpinqr",
    "dget",
    "fget",
    "erinqr",
]

# Generic args
ARGS_INQ_FUNC = {
    "node": 1,
    "key": 0,
    "ielem": 1,
    "knmi": 1,
    "line": 1,
    "anmi": 1,
    "vnmi": 1,
    "nreal": 1,
    "ngap": 1,
    "nce": 1,
    "ncp": 1,
    "ncsy": 1,
    "itype": 1,
    "nsect": 1,
    "mat": 1,
    "iprop": 1,
    "idf": 1,
    "kcmplx": 1,
}


set_list_0 = """*****  INDEX OF DATA SETS ON RESULTS FILE  *****

   SET   TIME/FREQ    LOAD STEP   SUBSTEP  CUMULATIVE
     1 0.20000             1         1         3
     2 0.40000             1         2         5
     3 0.70000             1         3         7
     4  1.0000             1         4         9"""

set_list_1 = """*****  INDEX OF DATA SETS ON RESULTS FILE  *****

   SET   TIME/FREQ    LOAD STEP   SUBSTEP  CUMULATIVE
     1 0.10000E-02         1        10        10
     2 0.20000E-02         2         1        11
     3 0.30000E-02         2         2        12
     4 0.40000E-02         2         3        13
     5 0.50000E-02         2         4        14
     6 0.60000E-02         2         5        15
 """

PRNSOL_OUT = """PRINT F    REACTION SOLUTIONS PER NODE
       1   0.1287512532E+008  0.4266737217E+007
       2  -0.1512012179E+007  0.2247558576E+007
       3  -0.7065315064E+007 -0.4038004530E+007
       4  -0.4297798077E+007 -0.2476291263E+007"""

PRNSOL_OUT_LONG = """PRINT F    REACTION SOLUTIONS PER NODE

 *** ANSYS - ENGINEERING ANALYSIS SYSTEM  RELEASE 2021 R2          21.2     ***
 DISTRIBUTED Ansys Mechanical Enterprise

 00000000  VERSION=LINUX x64     15:56:42  JAN 13, 2022 CP=      0.665





  ***** POST1 TOTAL REACTION SOLUTION LISTING *****

  LOAD STEP=     1  SUBSTEP=     1
   TIME=    1.0000      LOAD CASE=   0

  THE FOLLOWING X,Y,Z SOLUTIONS ARE IN THE GLOBAL COORDINATE SYSTEM

    NODE       FX           FY
       1  0.12875E+008 0.42667E+007
       2 -0.15120E+007 0.22476E+007
       3 -0.70653E+007-0.40380E+007
       4 -0.42978E+007-0.24763E+007

 TOTAL VALUES
 VALUE  -0.37253E-008 0.46566E-009
"""

CMD_DOC_STRING_INJECTOR = CMD_LISTING.copy()
CMD_DOC_STRING_INJECTOR.extend(CMD_BC_LISTING)


@pytest.fixture()
def beam_solve(mapdl, cleared):
    with mapdl.muted:
        mapdl.finish()
        mapdl.input(vmfiles["vm10"])

        mapdl.post1()
        mapdl.set(1, 2)


def test_cmd_class():
    output = """This is the output.
This is the second line.
These are numbers 1234567890.
These are symbols !"£$%^^@~+_@~€
This is for the format: {format1}-{format2}-{format3}"""

    cmd = "/INPUT"
    cmd_out = CommandOutput(output, cmd=cmd)

    assert isinstance(cmd_out, (str, CommandOutput))
    assert isinstance(cmd_out[1:], (str, CommandOutput))
    assert isinstance(cmd_out.splitlines(), list)
    assert isinstance(cmd_out.splitlines()[0], (str, CommandOutput))
    assert isinstance(cmd_out.replace("a", "c"), (str, CommandOutput))
    assert isinstance(cmd_out.partition("g"), tuple)
    assert isinstance(cmd_out.split("g"), list)


def test_cmd_class_prnsol_short():
    cmd = "PRRSOL,F"
    out = CommandListingOutput(PRNSOL_OUT, cmd=cmd)

    out_list = out.to_list()
    out_array = out.to_array()

    assert isinstance(out, CommandListingOutput)
    assert isinstance(out_list, list)
    assert out_list
    assert isinstance(out_array, np.ndarray) and out_array.size != 0

    if has_dependency("pandas"):
        out_df = out.to_dataframe()
        assert isinstance(out_df, pd.DataFrame) and not out_df.empty


@pytest.mark.parametrize("level", ["WARNING", "ERROR"])
def test_cmd_class_output_with_warning_raises_value_error(level):
    output = (
        f" *** {level} ***                         CP =       0.297   TIME= 11:17:46\n"
        " Something went wrong.\n"
        " Check your model."
    )
    out = CommandListingOutput(output, cmd="PRNSOL,U")

    with pytest.raises(
        ValueError, match=f"Unable to parse because of next {level.title()}"
    ):
        out.to_list()

    if has_dependency("pandas"):
        with pytest.raises(ValueError, match=f"next {level.title()}"):
            out.to_dataframe()


def test_cmd_class_dlist_vm(mapdl, cleared):
    # Run only the first 100 lines of VM223
    DLIST_RESULT = [
        ["1", "UX", "10.0000000", "0.00000000"],
        ["3", "TEMP", "10.0000000", "0.00000000"],
        ["5", "UZ", "0.00000000", "0.00000000"],
        ["10", "UX", "0.00000000", "0.00000000"],
        ["10", "UY", "0.00000000", "0.00000000"],
        ["10", "UZ", "0.00000000", "0.00000000"],
        ["10", "TEMP", "0.00000000", "0.00000000"],
        ["10", "VOLT", "0.00000000", "0.00000000"],
        ["11", "TEMP", "20.0000000", "0.00000000"],
    ]
    mapdl.allsel()
    mapdl.prep7()
    mapdl.et(1, "SOLID227", 111)
    mapdl.block(0, 10, 0, 20, 0, 30)
    mapdl.esize(10)
    mapdl.vmesh("ALL")

    mapdl.d(1, "UX", 10)
    mapdl.d(3, "TEMP", 10)
    mapdl.d(5, "UZ", 0)

    mapdl.d(10, "ALL", 0)
    mapdl.d(11, "TEMP", 20)
    mapdl.d(11, "VOLT", 20)

    mapdl.allsel("all")
    out = mapdl.dlist()
    out_list = out.to_list()

    def are_the_same_result(a, b):
        for el1, el2 in zip(a, b):
            for el11, el22 in zip(el1, el2):
                assert el11 == el22
        return True

    assert isinstance(out, BoundaryConditionsListingOutput)
    assert isinstance(out_list, list)
    assert out_list
    assert are_the_same_result(out_list, DLIST_RESULT)


def test_boundary_conditions_listing_output_numeric_formats():
    output = BoundaryConditionsListingOutput(
        "\n".join(
            (
                "1 UX 10 .5 0.25",
                "2 TEMP 001 1.0",
                "3 UZ 0.",
            )
        )
    )

    assert output.to_list() == [
        ["1", "UX", "10", ".5", "0.25"],
        ["2", "TEMP", "001", "1.0"],
    ]


def test_listing_output_format_splits_glued_negatives_only():
    output = CommandListingOutput("1.2e-3 5-3 1.2E-3 1.0-2.0 1.-2.")

    assert output._format() == "1.2e-3 5 -3 1.2E-3 1.0 -2.0 1. -2."


def test_listing_output_get_columns_keeps_hyphenated_names():
    output = CommandListingOutput("\n NODE  X-COORD  Y-COORD\n    1  1.0  -2.0\n")

    assert output.get_columns() == ["NODE", "X-COORD", "Y-COORD"]


@pytest.mark.timeout(10)
def test_boundary_conditions_listing_output_long_invalid_number():
    output = BoundaryConditionsListingOutput("1 UX " + "9" * 100_000 + "!\n2 TEMP 1.0")

    assert output.to_list() == [["2", "TEMP", "1.0"]]


@pytest.mark.parametrize("func", LIST_OF_INQUIRE_FUNCTIONS)
def test_inquire_functions(mapdl, cleared, func):
    func_ = getattr(mapdl, func)
    func_args = inspect.getfullargspec(func_).args
    args = [
        ARGS_INQ_FUNC[each_arg] for each_arg in func_args if each_arg not in ["self"]
    ]
    output = func_(*args)
    if "GRPC" in mapdl.name:
        assert isinstance(output, (float, int))
    else:
        assert isinstance(output, str)
        assert "=" in output


@pytest.mark.parametrize("func", ["dlist", "flist"])
def test_bclist(mapdl, beam_solve, func):
    func_ = getattr(mapdl, func)
    out = func_()

    out_list = out.to_list()

    assert isinstance(out, BoundaryConditionsListingOutput)
    assert isinstance(out_list, list) and out_list
    with pytest.raises(ValueError):
        out.to_array()

    if has_dependency("pandas"):
        out_df = out.to_dataframe()
        assert isinstance(out_df, pd.DataFrame) and not out_df.empty


@pytest.mark.parametrize("method", CMD_DOC_STRING_INJECTOR)
def test_docstring_injector(mapdl, cleared, method):
    """Check if the docstring has been injected."""
    for name in dir(mapdl):
        if name[0:4].upper() == method and name in dir(
            Commands
        ):  # avoid matching Mapdl properties which starts with same letters as MAPDL commands.
            func = mapdl.__getattribute__(name)
            # If '__func__' not present (AttributeError) very likely it has not
            # been wrapped.
            docstring = func.__doc__

            assert "Returns" in docstring
            assert "to_list()" in docstring
            assert "to_array()" in docstring
            assert "to_dataframe()" in docstring


def test_string_with_literal():
    base_ = "asdf\nasdf"
    output = StringWithLiteralRepr(base_)
    assert output.__repr__() == output
    assert output.__repr__() == base_
    assert len(output.split()) == 2


@pytest.mark.parametrize(
    "line,expected", [("", True), ("   ", True), (" NODE UX", False)]
)
def test_is_empty_line(line, expected):
    assert CommandListingOutput._is_empty_line(line) is expected


def test_data_group_indexes_end_at_blank_line():
    obj = CommandListingOutput(
        "header\n\n NODE UX\n 1 2.0\n 2 3.0\n\n NODE UY\n 1 4.0\n"
    )
    assert obj._get_data_group_indexes(obj._get_body()) == [(2, 5), (6, 8)]


@requires("pandas")
@pytest.mark.parametrize("output,last_element", [(set_list_0, 9), (set_list_1, 15)])
def test_magicwords(output, last_element):
    magicwords = ["SET"]
    obj = CommandListingOutput(
        output,
        magicwords=magicwords,
        columns_names=[
            "SET",
            "TIME/FREQ",
            "LOAD STEP",
            "SUBSTEP",
            "CUMULATIVE",
        ],
    )

    assert obj.to_list() is not None
    assert obj.to_array() is not None
    assert obj.to_dataframe() is not None

    arr = obj.to_array()
    assert arr[-1, -1] == last_element


def test_nlist_to_array(mapdl, beam_solve):
    # This kinternal include the internal points, so it matches the
    # number of nodes with midside nodes.
    nlist = mapdl.nlist(kinternal="internal")
    assert isinstance(nlist.to_list(), list)
    assert isinstance(nlist.to_array(), np.ndarray)

    # above asserts should be removed once fixed the midside issue.
    assert len(nlist.to_list()) == len(mapdl.mesh.nodes)
    assert len(nlist.to_array()) == len(mapdl.mesh.nodes)
    assert np.allclose(nlist.to_array()[:, 1:4], mapdl.mesh.nodes)


def test_cmlist(mapdl, cleared):
    # setup the full file
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.et(1, 186)
    mapdl.esize(0.5)
    mapdl.vmesh("all")

    mapdl.cm("myComp", "node")
    mapdl.cm("_myComp", "node")
    mapdl.cm("_myComp_", "node")

    cmlist = mapdl.cmlist()
    assert "MYCOMP" in cmlist

    cmlist_all = mapdl.cmlist("all")
    assert "_MYCOMP_" in cmlist_all
    assert "_MYCOMP" in cmlist_all
    assert "MYCOMP" in cmlist_all

    assert ["MYCOMP"] == mapdl.cmlist().to_list()

    assert "_MYCOMP_" in cmlist_all.to_list()
    assert "_MYCOMP" in cmlist_all.to_list()
    assert "MYCOMP" in cmlist_all.to_list()

    assert len(cmlist_all.to_array()) == len(cmlist_all.to_list())
    for each_ in cmlist_all.to_list():
        assert each_ in cmlist_all


def solid_FE_model(mapdl):
    # Define keypoints, lines and area
    # --------------------
    mapdl.k(1, 0, 0)
    mapdl.k(2, 1, 0)
    mapdl.k(3, 1, 1)
    mapdl.l(1, 2)
    mapdl.l(2, 3)
    mapdl.l(3, 1)
    mapdl.a(1, 2, 3)

    # Define a material
    # --------------------
    mapdl.mp("EX", 1, 30e6)
    mapdl.mp("NUXY", 1, 0.25)  # Poisson's Ratio

    # Define section
    # --------------------
    mapdl.et(1, "PLANE183")
    mapdl.keyopt(1, 1, 0)
    mapdl.keyopt(1, 3, 3)
    mapdl.keyopt(1, 6, 0)
    mapdl.r(1, 0.01)


class Test_bc_cmdlist_solid(TestClass):

    @staticmethod
    @pytest.fixture(scope="class")
    def solid_model(mapdl):
        solid_FE_model(mapdl)

    @requires("pandas")
    def test_dklist(self, mapdl, solid_model):

        df_dk = pd.DataFrame(
            {
                "KEYPOINT": [1],
                "LABEL": ["UX"],
                "REAL": [0.0],
                "IMAG": [0.0],
                "EXP KEY": ["0"],
            }
        )
        mapdl.dk(1, "UX", 0)

        dklist_result = mapdl.dklist().to_dataframe()

        assert not dklist_result.empty
        assert dklist_result.compare(df_dk).empty

    @requires("pandas")
    def test_dllist(self, mapdl, solid_model):

        df_dl = pd.DataFrame(
            {
                "LINE": [2, 2],
                "LABEL": ["UX", "UY"],
                "REAL": [0.0, 0.0],
                "IMAG": [0.0, 0.0],
                "NAREA": ["0", "0"],
            }
        )

        mapdl.dl(2, 1, "ALL", 0)

        dllist_result = mapdl.dllist().to_dataframe()

        assert not dllist_result.empty
        assert dllist_result.compare(df_dl).empty

    @requires("pandas")
    def test_dalist(self, mapdl, solid_model):

        df_da = pd.DataFrame(
            {
                "AREA": [1],
                "LABEL": ["UZ"],
                "REAL": [0.0],
                "IMAG": [0.0],
            }
        )

        mapdl.da(1, "UZ", 0)

        dalist_result = mapdl.dalist().to_dataframe()

        assert not dalist_result.empty
        assert dalist_result.compare(df_da).empty

    @requires("pandas")
    def test_fklist(self, mapdl, solid_model):

        df_fk = pd.DataFrame(
            {
                "KEYPOINT": [2, 3],
                "LABEL": ["FY", "FY"],
                "REAL": [200.0, 100.0],
                "IMAG": [0.0, 0.0],
            }
        )

        mapdl.fk(2, "FY", 200)
        mapdl.fk(3, "FY", 100)

        fklist_result = mapdl.fklist().to_dataframe()

        assert not fklist_result.empty
        assert fklist_result.compare(df_fk).empty

    @requires("pandas")
    def test_sfllist(self, mapdl, solid_model):

        df_sfl = pd.DataFrame(
            {
                "LINE": [2, 3],
                "LABEL": ["PRES", "PRES"],
                "VALI": [50.0, 50.0],
                "VALJ": [500.0, 500.0],
            }
        )

        mapdl.sfl(2, "PRES", 50, 500)
        mapdl.sfl(3, "PRES", 50, 500)

        sfllist_result = mapdl.sfllist().to_dataframe()

        assert not sfllist_result.empty
        assert sfllist_result.compare(df_sfl).empty

    @requires("pandas")
    def test_bfklist(self, mapdl, solid_model):

        df_bfk = pd.DataFrame(
            {
                "KEYPOINT": [2],
                "LABEL": ["TEMP"],
                "VALUE": [10.0],
            }
        )

        mapdl.bfk(2, "TEMP", 10)

        bfklist_result = mapdl.bfklist().to_dataframe()

        assert not bfklist_result.empty
        assert bfklist_result.compare(df_bfk).empty

    @requires("pandas")
    def test_bfllist(self, mapdl, solid_model):

        df_bfl = pd.DataFrame(
            {
                "LINE": [3],
                "LABEL": ["TEMP"],
                "VALUE": [15.0],
            }
        )

        mapdl.bfl(3, "TEMP", 15)

        bfllist_result = mapdl.bfllist().to_dataframe()

        assert not bfllist_result.empty
        assert bfllist_result.compare(df_bfl).empty

    @requires("pandas")
    def test_bfalist(self, mapdl, solid_model):

        df_bfa = pd.DataFrame(
            {
                "AREA": [1],
                "LABEL": ["TEMP"],
                "VALUE": [20.0],
            }
        )

        mapdl.bfa(1, "TEMP", 20)

        bfalist_result = mapdl.bfalist().to_dataframe()

        assert not bfalist_result.empty
        assert bfalist_result.compare(df_bfa).empty


class Test_bc_cmdlist_model(TestClass):

    @pytest.fixture(scope="class")
    def fe_model(self, mapdl):
        solid_FE_model(mapdl)

        mapdl.esize(0.02)
        mapdl.mshape(0, "2D")
        mapdl.mshkey(0)
        mapdl.amesh(1, 1, 1)

    @requires("pandas")
    def test_dlist(self, mapdl, fe_model):

        df_d = pd.DataFrame(
            {
                "NODE": [2, 2],
                "LABEL": ["UX", "UY"],
                "REAL": [0.0, 0.0],
                "IMAG": [0.0, 0.0],
            }
        )

        mapdl.d(2, "UX", 0)
        mapdl.d(2, "UY", 0)

        dlist_result = mapdl.dlist().to_dataframe()

        assert not dlist_result.empty
        assert dlist_result.compare(df_d).empty

    @requires("pandas")
    def test_flist(self, mapdl, fe_model):

        df_f = pd.DataFrame(
            {
                "NODE": [4, 4],
                "LABEL": ["FX", "FY"],
                "REAL": [10.0, 20.0],
                "IMAG": [0.0, 0.0],
            }
        )

        mapdl.f(4, "FX", 10)
        mapdl.f(4, "FY", 20)

        flist_result = mapdl.flist().to_dataframe()

        assert not flist_result.empty
        assert flist_result.compare(df_f).empty


class Test_MAPDL_commands(TestClass):
    # The following commands are skipped because they are wrapped in a subclass
    SKIP: list[str] = [
        "aplot",
        "cfopen",
        "clear",
        "cmatrix",
        "create",
        "end",
        "eplot",
        "geometry",
        "input",
        "kplot",
        "lgwrite",
        "lplot",
        "lsread",
        "mpread",
        "mpwrite",
        "mwrite",
        "nplot",
        "pldisp",
        "pletab",
        "plnsol",
        "run",
        "sys",
        "vplot",
        "vwrite",
    ]

    RAISE_WARNINGS: list[str] = ["eshape"]
    RAISE_EXCEPTIONS: list[str] = []

    @staticmethod
    def fake_wrap(*args, **kwags):
        return args[0]

    MAPDL_cmds = [each for each in dir(Commands) if not each.startswith("_")]

    @pytest.mark.parametrize("cmd", MAPDL_cmds)
    @patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc._send_command", fake_wrap)
    # Skip post processing the plot in PLESOL commands like.
    @patch("ansys.mapdl.core._mapdl_core.plotting.PLOT_COMMANDS", [])
    # skip retrieving value
    @patch("ansys.mapdl.core.mapdl_grpc.MapdlGrpc.scalar_param", fake_wrap)
    # Skip output the entity id after geometry manipulation
    @patch("ansys.mapdl.core.parse.parse_a", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_e", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_et", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_k", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_knode", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_kdist", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_kl", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_kpoint", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_line_no", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_line_nos", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_n", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_ndist", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_output_areas", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_output_volume_area", fake_wrap)
    @patch("ansys.mapdl.core.parse.parse_v", fake_wrap)
    def test_command(self, mapdl, cmd):
        func = getattr(mapdl, cmd)

        # Avoid wraps
        while hasattr(func, "__wrapped__"):
            func = func.__wrapped__

        if cmd in self.SKIP:
            pytest.skip("This function is overwritten in a subclass.")

        parm = inspect.signature(func).parameters
        assert "kwargs" in parm, "'kwargs' argument is missing in function signature."

        pos_args = []
        kw_args = {}
        for idx, (name, param) in enumerate(parm.items()):
            if name.lower() == "self" and idx == 0:
                continue
            if param.kind == inspect.Parameter.VAR_KEYWORD:
                continue
            if param.kind == inspect.Parameter.KEYWORD_ONLY:
                kw_args[name] = f"arg{idx}"
            else:
                pos_args.append(f"arg{idx}")

        if cmd in self.RAISE_WARNINGS:
            context = pytest.warns(UserWarning)
        elif cmd in self.RAISE_EXCEPTIONS:
            context = pytest.raises(Exception)
        else:
            context = NullContext()

        with context:
            if list(parm)[0].lower() == "self":
                post = func(mapdl, *pos_args, **kw_args)
            else:
                post = func(*pos_args, **kw_args)

        for arg in [*pos_args, *kw_args.values()]:
            assert arg in post

        # assert ",".join(args) in post.replace(",,", ",").replace(" ", "")
        cmd_ = cmd.upper()
        if cmd_.startswith("SLASH"):
            cmd_ = cmd_.replace("SLASH_", "/").replace("SLASH", "/")

        if cmd_.startswith("STAR"):
            cmd_ = cmd_.replace("STAR", "*")

        assert cmd_ in post.upper()

        # Restoring defaults
        if "show" in cmd:
            mapdl.show("PNG")


class Test_output_listing(TestClass):

    @staticmethod
    @pytest.fixture(scope="class")
    def plastic_solve_output(mapdl):
        with mapdl.muted:
            mapdl.finish()
            mapdl.input(vmfiles["vm273"])

            mapdl.post1()
            mapdl.set(1, 2)

    @staticmethod
    @pytest.mark.parametrize(
        "func,args",
        [("prnsol", ("U", "X")), ("presol", ("S", "X")), ("presol", ("S", "ALL"))],
    )
    def test_output_listing(mapdl, plastic_solve_output, func, args):
        mapdl.post1()
        func_ = getattr(mapdl, func)
        out = func_(*args)

        out_list = out.to_list()
        out_array = out.to_array()

        assert isinstance(out, CommandListingOutput)
        assert isinstance(out_list, list) and out_list
        assert isinstance(out_array, np.ndarray) and out_array.size != 0

        if has_dependency("pandas"):
            out_df = out.to_dataframe()
            assert isinstance(out_df, pd.DataFrame) and not out_df.empty


def test_aflist_multiple_calls(mapdl, cleared):
    """Test that aflist can be called multiple times without error.

    This test verifies the fix for the issue where aflist.tmp file
    remained locked after the first call, causing subsequent calls to fail.
    """
    mapdl.prep7()

    # Call aflist multiple times - should not raise an error
    for _ in range(3):
        mapdl.aflist()


class FakeMapdl(_MapdlExtended, Commands):
    def __init__(self) -> None:
        self._do_loop_level = 0
        self._store_commands = False
        self._stored_commands: list[str] = []
        self.calls: list[tuple[str, dict]] = []
        self._log = MagicMock()
        # Skips the ``com`` debug branch in ``_non_interactive.__enter__``.
        self._log.logger.level = logging.WARNING

    def run(self, command: str, **kwargs):
        if self._store_commands:
            self._stored_commands.append(command)
            return None
        self.calls.append((command, kwargs))
        return f"OUT:{command}"


@pytest.fixture
def fake_mapdl() -> FakeMapdl:
    return FakeMapdl()


NEW_2026R1_CASES: tuple[tuple[str, tuple, dict, str, dict], ...] = (
    ("vfup", (), {}, "VFUP,,,,,", {}),
    (
        "vfup",
        ("DEFINE", "KNIM", 0.1, 0, 0.05),
        {"mute": True},
        "VFUP,DEFINE,KNIM,0.1,0,0.05",
        {"mute": True},
    ),
    (
        "vfup",
        (),
        {"action": "DEFINE", "opt": "FRQU", "opt2": 3, "opt3": 0},
        "VFUP,DEFINE,FRQU,3,0,",
        {},
    ),
    ("vfdi", (), {}, "VFDI,,,,,", {}),
    (
        "vfdi",
        (3, 1, 1, -0.01, 1.1),
        {"write_to_log": False},
        "VFDI,3,1,1,-0.01,1.1",
        {"write_to_log": False},
    ),
    ("vfdi", (), {"opt": "STAT", "enclosure": 2}, "VFDI,STAT,2,,,", {}),
    ("cntgen", (), {}, "CNTGEN,,,,,,,", {}),
    (
        "cntgen",
        ("ASYM", "CM_CONT", "CM_TARG", 10, 11, 20, 30),
        {"mute": True},
        "CNTGEN,ASYM,CM_CONT,CM_TARG,10,11,20,30",
        {"mute": True},
    ),
    (
        "cntgen",
        (),
        {"option": "SYMM", "compc": "C1", "compt": "T1"},
        "CNTGEN,SYMM,C1,T1,,,,",
        {},
    ),
    ("eens", (), {}, "EENS,,,,", {}),
    (
        "eens",
        ("ALL", "res_file", 1),
        {"write_to_log": False},
        "EENS,ALL,res_file,,1",
        {"write_to_log": False},
    ),
    ("eens", (), {"elem": "ECOMP", "kout": 0}, "EENS,ECOMP,,,0", {}),
    ("fgrad", (), {}, "FGRAD,,,", {}),
    (
        "fgrad",
        (1, "STTE", 1e-7),
        {"mute": False},
        "FGRAD,1,STTE,1e-07",
        {"mute": False},
    ),
    ("mshoptim", (), {}, "MSHOPTIM,,,", {}),
    ("mshoptim", (1,), {"mute": True}, "MSHOPTIM,,,1", {"mute": True}),
    ("mshoptim", (), {"level": -1}, "MSHOPTIM,,,-1", {}),
    ("nsmass", (), {}, "NSMASS,,,,,", {}),
    (
        "nsmass",
        ("ALL", "ADD", 0, 12.5, 1),
        {"mute": True},
        "NSMASS,ALL,ADD,0,12.5,1",
        {"mute": True},
    ),
    (
        "nsmass",
        (),
        {"elem": "BODY_CM", "action": "LIST"},
        "NSMASS,BODY_CM,LIST,,,",
        {},
    ),
    ("rbgen", (), {}, "RBGEN,,,,,,,,", {}),
    (
        "rbgen",
        (100, "EL_CM", "ND_CM", 5, 6, 1, 1, "RB_OUT"),
        {},
        "RBGEN,100,EL_CM,ND_CM,5,6,1,1,RB_OUT",
        {},
    ),
    ("sfcgen", (), {}, "SFCGEN,,,,,,,,,,", {}),
    (
        "sfcgen",
        ("FORCE", 101, "SURF_CM", 0, 111111, "%WT%", 12, 13, 14, 0.5),
        {"write_to_log": True},
        "SFCGEN,FORCE,101,SURF_CM,0,111111,%WT%,12,13,14,0.5",
        {"write_to_log": True},
    ),
    ("tshape", (), {}, "TSHAPE,", {}),
    ("tshape", ("QUAD",), {"mute": True}, "TSHAPE,QUAD", {"mute": True}),
    ("cefilter", (), {}, "CEFILTER,", {}),
    ("cefilter", ("OFF",), {"mute": True}, "CEFILTER,OFF", {"mute": True}),
    ("cefilter", (), {"termkey": "ON"}, "CEFILTER,ON", {}),
    ("fval", (), {}, "FVAL,,,,", {}),
    (
        "fval",
        (10, "FX", "ACC", "%ACC_TAB%"),
        {"mute": True},
        "FVAL,10,FX,ACC,%ACC_TAB%",
        {"mute": True},
    ),
    (
        "fval",
        (),
        {"node": 5, "flab": "MZ", "inplab": "VEL", "value": 12.5},
        "FVAL,5,MZ,VEL,12.5",
        {},
    ),
    ("hbmopt", (), {}, "HBMOPT,,,,,,", {}),
    (
        "hbmopt",
        ("CONTSET", "ARC", 0.5, 0.01, 2.5, ""),
        {"write_to_log": False},
        "HBMOPT,CONTSET,ARC,0.5,0.01,2.5,",
        {"write_to_log": False},
    ),
    (
        "hbmopt",
        (),
        {"option": "AFT", "value1": 4, "value2": 128, "value5": "U5"},
        "HBMOPT,AFT,4,128,,,U5",
        {},
    ),
    ("prea", (), {}, "PREA", {}),
    ("prea", (), {"mute": False}, "PREA", {"mute": False}),
    ("scconnect", (), {}, "SCCONNECT,,,", {}),
    (
        "scconnect",
        ("localhost", 12345, "MAPDL_1"),
        {"mute": True},
        "SCCONNECT,localhost,12345,MAPDL_1",
        {"mute": True},
    ),
    (
        "scconnect",
        (),
        {"hostname": "10.0.0.2", "portnum": 54321, "solutionname": "ParticipantA"},
        "SCCONNECT,10.0.0.2,54321,ParticipantA",
        {},
    ),
    ("wksp", (), {}, "WKSP,", {}),
    ("wksp", (-100.0,), {"write_to_log": True}, "WKSP,-100.0", {"write_to_log": True}),
    ("wksp", (), {"value": 1.5}, "WKSP,1.5", {}),
    ("kron", (), {}, "*KRON,,,", {}),
    (
        "kron",
        ("MAT_A", "MAT_B", "MAT_C"),
        {"mute": True},
        "*KRON,MAT_A,MAT_B,MAT_C",
        {"mute": True},
    ),
    ("kron", (), {"m1": "V1", "m2": "V2", "m3": "VOUT"}, "*KRON,V1,V2,VOUT", {}),
    ("starxpl", (), {}, "*XPL,,,", {}),
    (
        "starxpl",
        ("OPEN", "file.full", ""),
        {"write_to_log": False},
        "*XPL,OPEN,file.full,",
        {"write_to_log": False},
    ),
    (
        "starxpl",
        (),
        {"action": "READ", "val1": "MASS", "val2": "MVEC"},
        "*XPL,READ,MASS,MVEC",
        {},
    ),
    ("maxcycmode", (), {}, "MAXCYCMODE,,,,,,,,", {}),
    (
        "maxcycmode",
        (1, 2, "Real", 1, 3, "Real", "USUM", 12),
        {"mute": False},
        "MAXCYCMODE,1,2,Real,1,3,Real,USUM,12",
        {"mute": False},
    ),
    (
        "maxcycmode",
        (),
        {
            "lstep1": 1,
            "sbstep1": 1,
            "cmp1x1": "Real",
            "lstep2": 1,
            "sbstep2": 1,
            "cmp1x2": "Imag",
            "comp": "SX",
        },
        "MAXCYCMODE,1,1,Real,1,1,Imag,SX,",
        {},
    ),
)

UPDATED_2026R1_CASES: tuple[tuple[str, tuple, dict, str, dict], ...] = (
    ("rsurf", (), {}, "RSURF,,,,", {}),
    (
        "rsurf",
        ("DEFINE", "", 2, 1),
        {"mute": True},
        "RSURF,DEFINE,,2,1",
        {"mute": True},
    ),
    ("rsurf", (), {"dkey": 1}, "RSURF,,,,1", {}),
    ("radopt", (), {}, "RADOPT,,,,,,,,,,,,,", {}),
    (
        "radopt",
        (1e-4, 2, 500, 0.05, 0.1, 10, 1, "ON"),
        {},
        "RADOPT,,0.0001,2,500,0.05,0.1,,,,,10,1,ON",
        {},
    ),
    (
        "radopt",
        (),
        {"stabilization": "AUTO", "write_to_log": False},
        "RADOPT,,,,,,,,,,,,,AUTO",
        {"write_to_log": False},
    ),
    ("rsymm", (), {}, "RSYMM,,,,,,,,", {}),
    (
        "rsymm",
        ("DEFINE", 0, "ZEXT", 4, "OFF", 0.0, 10.0, 1e-5),
        {},
        "RSYMM,DEFINE,0,ZEXT,4,OFF,0.0,10.0,1e-05",
        {},
    ),
    ("rsymm", (), {"toler": 1e-6}, "RSYMM,,,,,,,,1e-06", {}),
    ("vfquery", (), {}, "VFQUERY,,,,", {}),
    (
        "vfquery",
        ("SRC_CM", "TAR_CM", "WRIT"),
        {"mute": False},
        "VFQUERY,SRC_CM,TAR_CM,,WRIT",
        {"mute": False},
    ),
    ("vfquery", (), {"wropt": 1}, "VFQUERY,,,,1", {}),
    ("cdwrite", (), {}, "CDWRITE,,'',,,,,,,", {}),
    (
        "cdwrite",
        ("DB", "model", "cdb", "model", "iges", "BLOCKED", "DUPL"),
        {"mute": True},
        "CDWRITE,DB,'model',cdb,,model,iges,BLOCKED,,DUPL",
        {"mute": True},
    ),
    ("cdwrite", (), {"key": "DUPL"}, "CDWRITE,,'',,,,,,,DUPL", {}),
    ("cgrow", (), {}, "CGROW,,,,,", {}),
    (
        "cgrow",
        ("SOPT", "DAMN", 0.05, "ABSO", 1),
        {"write_to_log": False},
        "CGROW,SOPT,DAMN,0.05,ABSO,1",
        {"write_to_log": False},
    ),
    ("cgrow", (), {"action": "SOPT", "par4": 1}, "CGROW,SOPT,,,,1", {}),
    ("secdata", (), {}, "SECDATA,,,,,,,,,,,,,,", {}),
    (
        "secdata",
        tuple(range(1, 15)),
        {"mute": True},
        "SECDATA,1,2,3,4,5,6,7,8,9,10,11,12,13,14",
        {"mute": True},
    ),
    (
        "secdata",
        (),
        {"val13": "V13", "val14": "V14"},
        "SECDATA,,,,,,,,,,,,,V13,V14",
        {},
    ),
    ("swgen", (), {}, "SWGEN,,,,,,,,,,,,,", {}),
    (
        "swgen",
        ("SW1", 2.5, "N1", "N2", 10, 20, 10.0, 0, 0, 1, 3, "NTOS", "PENE"),
        {"mute": False},
        "SWGEN,SW1,2.5,N1,N2,10,20,10.0,0,0,1,3,NTOS,PENE",
        {"mute": False},
    ),
    ("swgen", (), {"algo": "AL"}, "SWGEN,,,,,,,,,,,,,AL", {}),
    ("emsel", (), {}, "EMSEL,,,,,,", {}),
    ("emsel", ("S", 1, 10, 1), {"mute": True}, "EMSEL,S,,,1,10,1", {"mute": True}),
    (
        "emsel",
        ("S", 1, 7, 2),
        {"item": "LAYER", "comp": "NUM", "write_to_log": False},
        "EMSEL,S,LAYER,NUM,1,7,2",
        {"write_to_log": False},
    ),
    (
        "emsel",
        (),
        {"type_": "LIST", "item": "LAYER", "comp": "STO"},
        "EMSEL,LIST,LAYER,STO,,,",
        {},
    ),
    (
        "emsel",
        ("S",),
        {"item": "LAYER", "comp": "NAME", "vmin": "PLY1"},
        "EMSEL,S,LAYER,NAME,PLY1,,",
        {},
    ),
    ("secmodif", (), {}, "SECMODIF,,,,,,", {}),
    (
        "secmodif",
        (1, "NORM", 0.0, 1.0, 0.0, 0),
        {"mute": True},
        "SECMODIF,1,NORM,0.0,1.0,0.0,0",
        {"mute": True},
    ),
    (
        "secmodif",
        (),
        {
            "secid": "ALL",
            "kywrd": "BEAM",
            "value1": "RECT",
            "value2": "B",
            "value3": 2.5,
            "write_to_log": False,
        },
        "SECMODIF,ALL,BEAM,RECT,B,2.5,",
        {"write_to_log": False},
    ),
    ("alphad", (), {}, "ALPHAD,,,", {}),
    (
        "alphad",
        (1000, "AUTO", 0.02),
        {"mute": True},
        "ALPHAD,1000,AUTO,0.02",
        {"mute": True},
    ),
    (
        "alphad",
        (),
        {"auto_adjust": "AUTO", "energy_ratio": 0.01},
        "ALPHAD,,AUTO,0.01",
        {},
    ),
    ("ambeam", (), {}, "AMBEAM,,,", {}),
    ("ambeam", (2, 250.0, 0.85), {}, "AMBEAM,2,250.0,0.85", {}),
    ("ambeam", (), {"power": 300, "absorptivity": 0.7}, "AMBEAM,,300,0.7", {}),
    ("ambuild", (), {}, "AMBUILD,,,,,,,", {}),
    (
        "ambuild",
        ("TIME", 1.0, 2.0, 0.5, "TAB1", "V5", "V6"),
        {},
        "AMBUILD,TIME,1.0,2.0,0.5,TAB1,V5,V6",
        {},
    ),
    (
        "ambuild",
        (),
        {"option": "SCAN", "val5": 11, "val6": 22},
        "AMBUILD,SCAN,,,,,11,22",
        {},
    ),
    ("amenv", (), {}, "AMENV,,,,,", {}),
    ("amenv", (25.0, 15.0, 1, 0.8, 5.67e-8), {}, "AMENV,25.0,15.0,1,0.8,5.67e-08", {}),
    (
        "amenv",
        (),
        {"radopt": 1, "emis": 0.9, "sbc": 5.67e-8},
        "AMENV,,,1,0.9,5.67e-08",
        {},
    ),
    ("awave", (), {}, "AWAVE,,,,,,,,,,,,,,,,,,", {}),
    (
        "awave",
        (1, "PLAN", "PRES", "EXT", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 11),
        {"mute": False},
        "AWAVE,1,PLAN,PRES,EXT,1,2,3,4,5,6,7,8,9,10,11,12,13,11",
        {"mute": False},
    ),
    ("awave", (), {"kcn": 12}, "AWAVE,,,,,,,,,,,,,,,,,,12", {}),
    ("bfe", (), {}, "BFE,,,,,,,,,", {}),
    (
        "bfe",
        (10, "FORC", 1, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0),
        {},
        "BFE,10,FORC,1,1.0,2.0,3.0,4.0,5.0,6.0",
        {},
    ),
    ("bfe", (), {"val5": "F5", "val6": "F6"}, "BFE,,,,,,,,F5,F6", {}),
    ("ddele", (), {}, "DDELE,,,,,,", {}),
    ("ddele", ("ALL", "UX", 10, 1, "OFF", 1), {}, "DDELE,ALL,UX,10,1,OFF,1", {}),
    ("ddele", (), {"irstrtflag": 1}, "DDELE,,,,,,1", {}),
    ("deltim", (), {}, "DELTIM,,,,,", {}),
    (
        "deltim",
        (0.01, 0.001, 0.1, "ON", 1),
        {"write_to_log": False},
        "DELTIM,0.01,0.001,0.1,ON,1",
        {"write_to_log": False},
    ),
    ("deltim", (), {"forcekey": "ON"}, "DELTIM,,,,,ON", {}),
    ("ic", (), {}, "IC,,,,,,,", {}),
    (
        "ic",
        ("NSNODES", "VELY", 500, "", "", "", "LSIC"),
        {},
        "IC,NSNODES,VELY,500,,,,LSIC",
        {},
    ),
    ("ic", (), {"lsic": "LSIC"}, "IC,,,,,,,LSIC", {}),
    ("kryopt", (), {}, "KRYOPT,,,,,", {}),
    ("kryopt", (100, 0.01, 1e-9), {}, "KRYOPT,100,,,0.01,1e-09", {}),
    ("kryopt", (), {"orthtol": 1e-7}, "KRYOPT,,,,,1e-07", {}),
    ("nladaptive", (), {}, "NLADAPTIVE,,,,,,,,,,,", {}),
    (
        "nladaptive",
        ("ALL", "ADD", "CONTACT", "WEAR", 1, 2, 3, 4, 5, 6, 7),
        {},
        "NLADAPTIVE,ALL,ADD,CONTACT,WEAR,1,2,3,4,5,6,7",
        {},
    ),
    (
        "nladaptive",
        (),
        {"val5": "A5", "val6": "A6", "val7": "A7"},
        "NLADAPTIVE,,,,,,,,,A5,A6,A7",
        {},
    ),
    ("nlhist", (), {}, "NLHIST,,,,,,,,,,,", {}),
    (
        "nlhist",
        ("NSOL", "UX_MAX", "U", "X", 10, "", "", "", 5.0, 1, 1e-3),
        {},
        "NLHIST,NSOL,UX_MAX,U,X,10,,,,5.0,1,0.001",
        {},
    ),
    ("nlhist", (), {"stop_tol": 0.05}, "NLHIST,,,,,,,,,,,0.05", {}),
    ("nlmesh", (), {}, "NLMESH,,,,", {}),
    ("nlmesh", ("NLAY", 3, 1, 2), {}, "NLMESH,NLAY,3,1,2", {}),
    ("nlmesh", (), {"val3": 4}, "NLMESH,,,,4", {}),
    ("seopt", (), {}, "SEOPT,,,,,,,,,", {}),
    (
        "seopt",
        ("SUB1", 2, 1, 0, "FULL", " BASIC", "ON", "YES"),
        {},
        "SEOPT,SUB1,2,1,0,FULL, BASIC,,ON,YES",
        {},
    ),
    ("seopt", (), {"seedgekey": 1}, "SEOPT,,,,,,,,,1", {}),
    ("spopt", (), {}, "SPOPT,,,,,", {}),
    ("spopt", ("SPRS", 20, "YES", "NO", "YES"), {}, "SPOPT,SPRS,20,YES,NO,YES", {}),
    ("spopt", (), {"speccum": "YES"}, "SPOPT,,,,,YES", {}),
    ("tintp", (), {}, "TINTP,,,,,,,,,,,", {}),
    (
        "tintp",
        (0.005, 0.25, 0.5, 1.0, 0.5, 0.01, 1, 0.005, 0.0),
        {"mute": True},
        "TINTP,0.005,0.25,0.5,1.0,0.5,0.01,,,1,0.005,0.0",
        {"mute": True},
    ),
    (
        "tintp",
        (0.005, 0.25, 0.5, 1.0, 0.5, 0.01, 1, 0.005, 0.0),
        {"oslm2": 20},
        "TINTP,0.005,0.25,0.5,1.0,0.5,0.01,20,,1,0.005,0.0",
        {},
    ),
    ("pcgopt", (), {}, "PCGOPT,,,,,,,", {}),
    (
        "pcgopt",
        ("AUTO", "ON", "YES", "OFF", "ON", "ON"),
        {"write_to_log": False},
        "PCGOPT,AUTO,ON,YES,OFF,ON,,ON",
        {"write_to_log": False},
    ),
    ("pcgopt", (), {"lm_key": "OFF"}, "PCGOPT,,,,,,,OFF", {}),
    ("vec", (), {}, "*VEC,,,,,,,,", {}),
    (
        "vec",
        ("MYVEC", "D", "IMPORT", "RST", "file.rst", 1, "", "NSL"),
        {"mute": True},
        "*VEC,MYVEC,D,IMPORT,RST,file.rst,1,,NSL",
        {"mute": True},
    ),
    ("vec", (), {"val5": "RF"}, "*VEC,,,,,,,,RF", {}),
    ("bfint", (), {}, "BFINT,,,,,,,,,,,,", {}),
    (
        "bfint",
        ("f1", "node", "f2", "bfin", 0, "BF1", 0, 0.5, 1e-4, "UNBLOCKED"),
        {"write_to_log": False},
        "BFINT,f1,node,,f2,bfin,,0,BF1,0,0.5,0.0001,UNBLOCKED",
        {"write_to_log": False},
    ),
    ("bfint", (), {"fmat": "BLOCKED"}, "BFINT,,,,,,,,,,,,BLOCKED", {}),
    ("reswrite", (), {}, "RESWRITE,,,,,,", {}),
    (
        "reswrite",
        ("combined", 1, 1),
        {"mute": False},
        "RESWRITE,combined,,,,1,1",
        {"mute": False},
    ),
    ("reswrite", (), {"gflag": 1}, "RESWRITE,,,,,,1", {}),
)

COMMANDS_2026R1 = sorted({case[0] for case in NEW_2026R1_CASES + UPDATED_2026R1_CASES})


def test_reflection_runner_handles_keyword_only_parameters(fake_mapdl):
    def sample(self, a: str = "", b: str = "", *, mid: str = "", **kwargs):
        return self.run(f"SAMPLE,{a},{mid},{b}", **kwargs)

    fake_mapdl.sample = types.MethodType(sample, fake_mapdl)
    Test_MAPDL_commands().test_command(fake_mapdl, "sample")
    assert fake_mapdl.calls == [("SAMPLE,arg0,arg2,arg1", {})]


@pytest.mark.parametrize("cmd", COMMANDS_2026R1)
def test_commands_2026r1_pass_reflection_runner(fake_mapdl, cmd):
    Test_MAPDL_commands().test_command(fake_mapdl, cmd)


@pytest.mark.parametrize(
    "method_name,args,kwargs,expected_cmd,expected_kwargs",
    NEW_2026R1_CASES + UPDATED_2026R1_CASES,
)
def test_commands_2026r1_serialization(
    fake_mapdl, method_name, args, kwargs, expected_cmd, expected_kwargs
):
    result = getattr(fake_mapdl, method_name)(*args, **kwargs)
    assert result == f"OUT:{expected_cmd}"
    assert fake_mapdl.calls == [(expected_cmd, expected_kwargs)]


def test_emsel_and_tintp_reject_positional_keyword_only_slots(fake_mapdl):
    with pytest.raises(TypeError):
        fake_mapdl.emsel("S", "LAYER", "NUM", 1, 10, 1)

    with pytest.raises(TypeError):
        fake_mapdl.tintp(0.005, 0.25, 0.5, 1.0, 0.5, 0.01, 1, 0.005, 0.0, 20)


def test_secmodif_legacy_addional_command_arg_deprecation_and_conflict(fake_mapdl):
    with pytest.deprecated_call(match=r"0\.77\.0"):
        result = fake_mapdl.secmodif(1, "NAME", addional_command_arg="PRET1", mute=True)
    assert result == "OUT:SECMODIF,1,NAME,PRET1,,,"
    assert fake_mapdl.calls == [("SECMODIF,1,NAME,PRET1,,,", {"mute": True})]

    fake_mapdl.calls.clear()
    with pytest.raises(TypeError, match="addional_command_arg"):
        fake_mapdl.secmodif(
            1, "NAME", value1="NEW_NAME", addional_command_arg="OLD_NAME"
        )
    with pytest.raises(TypeError, match="addional_command_arg"):
        fake_mapdl.secmodif(1, "NAME", "NEW_NAME", addional_command_arg="OLD_NAME")
    assert fake_mapdl.calls == []


def test_tshap_archived_command_remains_active_without_deprecation(fake_mapdl):
    fake_mapdl._version = 26.1
    assert fake_mapdl.version == 26.1
    assert fake_mapdl.tshap("PILO", mute=True) == "OUT:TSHAP,PILO"
    assert fake_mapdl.calls == [("TSHAP,PILO", {"mute": True})]


def test_starxpl_does_not_shadow_mapdl_grpc_xpl_property(fake_mapdl):
    assert isinstance(inspect.getattr_static(MapdlGrpc, "xpl"), property)
    assert callable(getattr(_MapdlExtended, "starxpl", None))
    assert callable(getattr(MapdlGrpc, "starxpl", None))
    assert callable(fake_mapdl.starxpl)


NEW_2026R1_LIVE_CASES: tuple[tuple[str, str, tuple], ...] = (
    ("vfdi", "slashsolu", ("STAT",)),
    ("vfup", "slashsolu", ("STAT",)),
    ("cntgen", "prep7", ()),
    ("eens", "prep7", ()),
    ("fgrad", "prep7", ()),
    ("mshoptim", "prep7", ()),
    ("nsmass", "prep7", ()),
    ("rbgen", "prep7", ()),
    ("sfcgen", "prep7", ()),
    ("tshape", "prep7", ()),
    ("cefilter", "slashsolu", ()),
    ("fval", "slashsolu", ()),
    ("hbmopt", "slashsolu", ()),
    ("prea", "slashsolu", ()),
    ("scconnect", "slashsolu", ()),
    ("wksp", "slashsolu", ()),
    ("kron", "prep7", ("M1", "M2", "M3")),
    ("starxpl", "prep7", ("WHERE",)),
    ("maxcycmode", "post1", ()),
)


def test_live_2026r1_cases_cover_every_new_command():
    assert {case[0] for case in NEW_2026R1_LIVE_CASES} == {
        case[0] for case in NEW_2026R1_CASES
    }


@requires("local")
def test_live_2026r1_commands_recognized(mapdl, cleared):
    for method_name, _, _ in NEW_2026R1_LIVE_CASES:
        assert hasattr(mapdl, method_name), f"Missing {method_name} on Mapdl"

    if mapdl.version < 26.1:
        return

    current_proc = None
    for method_name, proc_method, call_args in NEW_2026R1_LIVE_CASES:
        if proc_method != current_proc:
            mapdl.finish(mute=True)
            getattr(mapdl, proc_method)(mute=True)
            current_proc = proc_method

        try:
            out = str(getattr(mapdl, method_name)(*call_args, ignore_errors=True))
        except MapdlRuntimeError as exc:
            out = str(exc)

        assert (
            "is not a recognized" not in out.lower()
        ), f"{method_name} was not recognized by Mechanical APDL 26.1+: {out}"
