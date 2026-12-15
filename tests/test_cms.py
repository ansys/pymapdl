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

"""Tests for the component mode synthesis (CMS) workflow."""

from pathlib import Path
import re
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest

from ansys.mapdl.core import cms
from conftest import requires

N_MODES = 6
N_CMS_MODES = 20


@pytest.fixture
def restore_session(mapdl):
    jobname = mapdl.jobname
    yield
    mapdl.finish()
    mapdl.clear()
    mapdl.jobname = jobname


def _start(mapdl):
    mapdl.finish()
    mapdl.clear()
    mapdl.prep7()
    mapdl.et(1, "SOLID185")
    mapdl.esize(0.025)
    mapdl.mp("EX", 1, 210e9)
    mapdl.mp("PRXY", 1, 0.3)
    mapdl.mp("DENS", 1, 7850)


def _fix_root(mapdl, x):
    mapdl.nsel("S", "LOC", "X", x)
    mapdl.d("ALL", "ALL", 0)
    mapdl.allsel()


def _generate_partb(mapdl, target_dir, name="partb", x_end=1.0):
    """Reduce the x in [0.5, x_end] part of the model in the session."""
    mapdl.prep7()
    mapdl.esel("S", "CENT", "X", 0.5, x_end)
    mapdl.nsel("S", "LOC", "X", 0.5)
    mapdl.cm("IFACE", "NODE")
    mapdl.nsle("S")
    return cms.generate_component(mapdl, name, "IFACE", N_CMS_MODES, target_dir)


def _fresh_part_a(mapdl, a_len):
    """New model of the unreduced part only, numbered away from the component."""
    _start(mapdl)
    mapdl.numstr("NODE", 10000)
    mapdl.numstr("ELEM", 10000)
    mapdl.block(0.5 - a_len, 0.5, 0, 0.1, 0, 0.05)
    mapdl.vmesh("ALL")
    _fix_root(mapdl, 0.5 - a_len)


def _bar(mapdl, a_len=0.5, x_end=1.0):
    """Unreduced bar from ``0.5 - a_len`` to ``x_end``, fixed at its root."""
    _start(mapdl)
    mapdl.block(0.5 - a_len, 0.5, 0, 0.1, 0, 0.05)
    mapdl.block(0.5, x_end, 0, 0.1, 0, 0.05)
    mapdl.vglue("ALL")
    mapdl.vmesh("ALL")
    _fix_root(mapdl, 0.5 - a_len)


def _full_modal(mapdl, a_len=0.5):
    """Independent reference: modal solution of the unreduced bar ending at 1.0."""
    _bar(mapdl, a_len)
    mapdl.jobname = "cmsfull"
    mapdl.slashsolu()
    mapdl.antype("MODAL")
    mapdl.modopt("LANB", N_MODES)
    mapdl.mxpand(N_MODES, "", "", "YES")
    mapdl.solve()
    mapdl.finish()
    mapdl.post1()
    freqs = mapdl.post_processing.frequency_values.copy()
    mapdl.finish()
    return freqs


def _mode1_on_partb_interior(mapdl):
    """Mode-1 displacements and von Mises stress of the active result file, x > 0.5."""
    mapdl.post1()
    mapdl.set(1, 1)
    mapdl.allsel()
    mapdl.esel("S", "CENT", "X", 0.5, 1.0)
    mapdl.nsle("S")
    mapdl.nsel("R", "LOC", "X", 0.51, 1.0)
    pp = mapdl.post_processing
    shape = np.column_stack([pp.nodal_displacement(c) for c in "XYZ"])
    result = mapdl.mesh.nnum.copy(), shape, pp.nodal_eqv_stress()
    mapdl.allsel()
    return result


def _assert_close(reduced, full, rtol=1e-3):
    assert len(reduced) >= N_MODES
    np.testing.assert_allclose(reduced[:N_MODES], full[:N_MODES], rtol=rtol)


@requires("scipy")
def test_reduced_frequencies_match_full_model(mapdl, restore_session, tmp_path):
    f_full = _full_modal(mapdl)
    jobname = mapdl.jobname
    mapdl.esel("S", "CENT", "X", 0.5, 1.0)
    n_elem_selected = mapdl.mesh.n_elem

    part = _generate_partb(mapdl, tmp_path)

    assert mapdl.jobname == jobname
    assert mapdl.mesh.n_elem == n_elem_selected
    assert part.sub_file.is_file()
    assert len(part.interface_nodes) == 15

    mapdl.esel("S", "CENT", "X", 0, 0.5)
    solution = cms.solve_modal(mapdl, [part], N_MODES, jobname="cmsuse")

    assert solution.jobname == "cmsuse"
    assert solution.components == (part,)
    _assert_close(solution.frequencies, f_full)


@requires("scipy")
def test_component_reused_in_two_assemblies(mapdl, restore_session, tmp_path):
    f_short = _full_modal(mapdl, a_len=0.3)
    f_long = _full_modal(mapdl, a_len=0.7)
    part = _generate_partb(mapdl, tmp_path)

    _fresh_part_a(mapdl, a_len=0.3)
    short = cms.solve_modal(mapdl, [part], N_MODES, jobname="cmsshort")
    _fresh_part_a(mapdl, a_len=0.7)
    long = cms.solve_modal(mapdl, [part], N_MODES, jobname="cmslong")

    _assert_close(short.frequencies, f_short)
    _assert_close(long.frequencies, f_long)


@requires("scipy")
def test_same_name_generations_keep_their_own_files(mapdl, restore_session, tmp_path):
    f_full = _full_modal(mapdl)
    first = _generate_partb(mapdl, tmp_path / "first")
    _bar(mapdl, x_end=1.5)
    _generate_partb(mapdl, tmp_path / "second", x_end=1.5)

    _fresh_part_a(mapdl, a_len=0.5)
    solution = cms.solve_modal(mapdl, [first], N_MODES, jobname="cmsfirst")

    _assert_close(solution.frequencies, f_full)


@requires("scipy")
def test_solve_modal_twice_on_same_model_raises(mapdl, restore_session, tmp_path):
    _full_modal(mapdl)
    part = _generate_partb(mapdl, tmp_path)
    mapdl.esel("S", "CENT", "X", 0, 0.5)
    cms.solve_modal(mapdl, [part], N_MODES, jobname="cmsonce")
    n_elem = mapdl.get_value("ELEM", 0, "COUNT")

    with pytest.raises(ValueError, match="MATRIX50"):
        cms.solve_modal(mapdl, [part], N_MODES, jobname="cmstwice")

    assert mapdl.get_value("ELEM", 0, "COUNT") == n_elem


@requires("local")
def test_generate_into_mapdl_directory_raises(mapdl, restore_session):
    _bar(mapdl)
    jobname = mapdl.jobname
    mapdl.nsel("S", "D", "UX")
    n_constrained = mapdl.mesh.n_node
    mapdl.allsel()

    with pytest.raises(ValueError, match="MAPDL working directory"):
        _generate_partb(mapdl, mapdl.directory)

    assert mapdl.jobname == jobname
    assert mapdl.get_value("ACTIVE", 0, "ANTY") != 7
    mapdl.allsel()
    mapdl.nsel("S", "D", "UX")
    assert mapdl.mesh.n_node == n_constrained


def test_master_node_clash_raises_before_se(mapdl, restore_session, tmp_path):
    _full_modal(mapdl)
    part = _generate_partb(mapdl, tmp_path)
    clash = part.interface_nodes[0]
    _start(mapdl)
    mapdl.n(clash, 5.0, 5.0, 5.0)

    with pytest.raises(ValueError, match=str(clash)):
        cms.solve_modal(mapdl, [part], N_MODES, jobname="cmsclash")

    assert mapdl.get_value("ELEM", 0, "COUNT") == 0
    assert mapdl.get_value("NODE", clash, "LOC", "X") == 5.0


@requires("scipy")
def test_expanded_component_matches_full_model(mapdl, restore_session, tmp_path):
    _full_modal(mapdl)
    nodes_full, shape_full, seqv_full = _mode1_on_partb_interior(mapdl)
    part = _generate_partb(mapdl, tmp_path)
    mapdl.esel("S", "CENT", "X", 0, 0.5)
    solution = cms.solve_modal(mapdl, [part], N_MODES, jobname="cmsexp")

    cms.expand_component(mapdl, solution, part)

    nodes, shape, seqv = _mode1_on_partb_interior(mapdl)
    np.testing.assert_array_equal(nodes, nodes_full)
    mac = np.dot(shape.ravel(), shape_full.ravel()) ** 2 / (
        np.dot(shape.ravel(), shape.ravel())
        * np.dot(shape_full.ravel(), shape_full.ravel())
    )
    assert mac > 0.999
    rel = np.linalg.norm(seqv - seqv_full) / np.linalg.norm(seqv_full)
    assert rel < 0.01


def _offline_component(name="partb", files=()):
    return cms.ReducedComponent(name, 20, (1,), ((0.0, 0.0, 0.0),), tuple(files))


@pytest.mark.parametrize(
    "name", ["", "1part", "part-b", "part.b", "part1", "p" * 33, "part b"]
)
def test_generate_component_rejects_invalid_name(name, tmp_path):
    mock = Mock()
    with pytest.raises(ValueError, match="Invalid component name"):
        cms.generate_component(mock, name, "IFACE", 20, tmp_path)
    assert mock.mock_calls == []


def test_solve_modal_rejects_jobname_of_a_component():
    mock = Mock()
    with pytest.raises(ValueError, match="partb"):
        cms.solve_modal(mock, [_offline_component()], N_MODES, jobname="partb")
    assert mock.mock_calls == []


def test_generate_component_downloads_only_needed_files(tmp_path):
    mock = MagicMock()
    mock.jobname = "file"
    mock.is_local = False
    mock.list_files.return_value = [
        "partb.sub",
        "partb.db",
        "partb.cms",
        "partb.rst",
        "partb.BCS",
        "partb0.esav",
        "partb0.rst",
        "partb0.stat",
        "partb1.seld",
        "partb12.esav",
        "partb_2.sub",
        "partbb.sub",
        "partb.sub.bak",
        "xpartb.sub",
        "file.err",
    ]
    mock.mesh.nnum.tolist.return_value = [1]
    mock.mesh.nodes.tolist.return_value = [[0.0, 0.0, 0.0]]

    part = cms.generate_component(mock, "partb", "IFACE", 20, tmp_path / "out")

    expected = [
        "partb.cms",
        "partb.db",
        "partb.sub",
        "partb0.esav",
        "partb1.seld",
        "partb12.esav",
    ]
    mock.download.assert_called_once_with(
        expected, target_dir=str(tmp_path / "out"), progress_bar=False
    )
    assert [f.name for f in part.files] == expected
    assert (tmp_path / "out").is_dir()


def _expansion_setup(tmp_path, server_files, client_names, is_local=False):
    for name in client_names:
        (tmp_path / name).write_text("x")
    part = _offline_component(files=[tmp_path / n for n in client_names])
    solution = cms.ModalSolution("use", (1.0,), (part,))
    mock = Mock()
    mock.is_local = is_local
    mock.directory = str(tmp_path)
    mock.list_files.return_value = list(server_files)
    return mock, solution, part


GEN_FILES = [
    f"partb.{ext}" for ext in ("db", "sub", "cms", "seld", "esav", "full", "LN22")
]


@pytest.mark.parametrize(
    "server_files, client_names, missing",
    [
        (["use.dsub"], [f for f in GEN_FILES if f != "partb.seld"], "partb.seld"),
        ([], GEN_FILES, "use.dsub"),
    ],
)
def test_expand_component_missing_file_fails_before_solve(
    tmp_path, server_files, client_names, missing
):
    mock, solution, part = _expansion_setup(tmp_path, server_files, client_names)

    with pytest.raises(FileNotFoundError, match=re.escape(missing)):
        cms.expand_component(mock, solution, part)

    mock.upload.assert_not_called()
    mock.solve.assert_not_called()


def test_expand_component_deleted_client_copy_fails_before_solve(tmp_path):
    mock, solution, part = _expansion_setup(tmp_path, ["use.dsub"], GEN_FILES)
    (tmp_path / "partb.cms").unlink()

    with pytest.raises(FileNotFoundError, match="partb.cms"):
        cms.expand_component(mock, solution, part)

    mock.solve.assert_not_called()


def test_expand_component_uploads_files_even_in_mapdl_directory(tmp_path):
    mock, solution, part = _expansion_setup(
        tmp_path, ["use.dsub", *GEN_FILES], GEN_FILES, is_local=True
    )

    cms.expand_component(mock, solution, part)

    assert mock.upload.call_count == len(GEN_FILES)
    mock.seexp.assert_called_once_with("partb", "use")
    mock.solve.assert_called_once()


def test_expand_component_rejects_foreign_component(tmp_path):
    mock, solution, _ = _expansion_setup(tmp_path, ["use.dsub"], GEN_FILES)
    other = _offline_component(name="parta")

    with pytest.raises(ValueError, match="parta"):
        cms.expand_component(mock, solution, other)

    assert mock.mock_calls == []


def test_generate_component_empty_interface_keeps_constraints(tmp_path):
    mock = MagicMock()
    mock.jobname = "file"
    mock.mesh.nnum.tolist.return_value = []
    mock.mesh.nodes.tolist.return_value = []

    with pytest.raises(ValueError, match="IFACE"):
        cms.generate_component(mock, "partb", "IFACE", 20, tmp_path)

    mock.ddele.assert_not_called()
    mock.solve.assert_not_called()
    assert mock.jobname == "file"


@requires("scipy")
@pytest.mark.parametrize("is_local", [False, True])
def test_solve_modal_always_uploads_sub(tmp_path, is_local):
    mock = MagicMock()
    mock.is_local = is_local
    mock.directory = str(tmp_path)
    mock.list_files.return_value = ["partb.sub"]
    mock.mesh.nnum.tolist.return_value = []
    mock.mesh.nodes.tolist.return_value = []
    mock.mesh.ekey = np.array([])
    mock.get_value.return_value = 0
    mock.post_processing.frequency_values = np.array([1.0])
    part = _offline_component(files=[tmp_path / "partb.sub"])

    cms.solve_modal(mock, [part], 1, jobname="use")

    mock.upload.assert_called_once_with(str(tmp_path / "partb.sub"), progress_bar=False)


def test_solve_modal_rejects_model_with_superelements():
    mock = MagicMock()
    mock.mesh.ekey = np.array([[1, 185], [2, 50]])

    with pytest.raises(ValueError, match="a MATRIX50 element type"):
        cms.solve_modal(mock, [_offline_component()], 1, jobname="use")

    mock.se.assert_not_called()
    mock.solve.assert_not_called()


@pytest.mark.parametrize("subdir", ["", "."])
def test_generate_component_into_mapdl_directory_fails_before_mapdl(tmp_path, subdir):
    mock = MagicMock()
    mock.jobname = "file"
    mock.is_local = True
    mock.directory = str(tmp_path)

    with pytest.raises(ValueError, match="MAPDL working directory"):
        cms.generate_component(mock, "partb", "IFACE", 20, tmp_path / subdir)

    mock.ddele.assert_not_called()
    mock.solve.assert_not_called()
    mock.download.assert_not_called()
    assert mock.jobname == "file"


def test_generate_component_remote_session_ignores_mapdl_directory(tmp_path):
    mock = MagicMock()
    mock.jobname = "file"
    mock.is_local = False
    mock.directory = str(tmp_path)
    mock.list_files.return_value = ["partb.sub"]
    mock.mesh.nnum.tolist.return_value = [1]
    mock.mesh.nodes.tolist.return_value = [[0.0, 0.0, 0.0]]

    cms.generate_component(mock, "partb", "IFACE", 20, tmp_path)

    mock.download.assert_called_once()


def test_expand_component_uploads_files_stale_on_server(tmp_path):
    mock, solution, part = _expansion_setup(
        tmp_path, ["use.dsub", *GEN_FILES], GEN_FILES
    )

    cms.expand_component(mock, solution, part)

    uploaded = sorted(Path(c.args[0]).name for c in mock.upload.call_args_list)
    assert uploaded == sorted(GEN_FILES)


def test_expand_component_missing_process_file_fails_before_solve(tmp_path):
    names = GEN_FILES + ["partb0.esav", "partb0.seld"]
    mock, solution, part = _expansion_setup(tmp_path, ["use.dsub", *names], names)
    (tmp_path / "partb0.esav").unlink()

    with pytest.raises(FileNotFoundError, match="partb0.esav"):
        cms.expand_component(mock, solution, part)

    mock.upload.assert_not_called()
    mock.solve.assert_not_called()
