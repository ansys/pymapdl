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

"""Test mesh"""

import os
from pathlib import Path
import shutil
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from conftest import has_dependency, requires

if has_dependency("pyvista"):
    import pyvista as pv

from ansys.mapdl.core import examples
from ansys.mapdl.core.errors import MapdlConnectionError
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc
from ansys.mapdl.core.mesh_grpc import MeshGrpc
from mesh_test_utils import (
    CDWRITE_26_1,
    HEX_CORNERS,
    HEX_EDGES,
    TET_CORNERS,
    TET_EDGES,
    _component_mapdl,
    _FakeMapdl,
    _quadratic_points,
    _single_element_mapdl,
    _two_tet_mapdl,
)

if has_dependency("pyvista") and has_dependency("ansys-mapdl-reader"):
    from ansys.mapdl.reader import Archive

    from ansys.mapdl.core.mesh._formats import _filter_cdb, _ids_mask
    from ansys.mapdl.core.mesh.mesh import _expand_etblock


def test_empty_model(mapdl, cleared):
    assert mapdl.mesh.nnum.size == 0
    assert mapdl.mesh.enum.size == 0

    assert mapdl.mesh.n_elem == 0
    assert mapdl.mesh.n_node == 0


def test_mesh_attributes(mapdl, cube_geom_and_mesh):
    mapdl.allsel()
    assert mapdl.mesh.n_node == mapdl.get("__par__", "node", "0", "count")
    assert mapdl.mesh.n_elem == mapdl.get("__par__", "elem", "0", "count")

    assert len(mapdl.mesh.nnum) == mapdl.get("__par__", "node", "0", "count")
    assert len(mapdl.mesh.enum) == mapdl.get("__par__", "elem", "0", "count")

    mapdl.dim("par", "", len(mapdl.mesh.nnum))
    mapdl.starvget("par", "NODE", "0", "NLIST")
    assert np.allclose(mapdl.parameters["par"].flatten(), mapdl.mesh.nnum)

    mapdl.dim("par", "", len(mapdl.mesh.enum))
    mapdl.starvget("par", "ELEM", "0", "ELIST")
    assert np.allclose(mapdl.parameters["par"].flatten(), mapdl.mesh.enum)


def test_elem_num_in_mesh_elem(mapdl, cube_geom_and_mesh):
    enums = np.array([each[8] for each in mapdl.mesh.elem])
    assert np.allclose(mapdl.mesh.enum, enums)


def test_repr(mapdl, cube_geom_and_mesh):
    out = str(mapdl.mesh)

    assert isinstance(out, str)
    assert "Number of Element Types" in out


def test_mapdl(mapdl, cleared):
    from ansys.mapdl.core.mapdl import MapdlBase

    assert isinstance(mapdl.mesh._mapdl, MapdlBase)


def test_local(mapdl, cleared):
    assert isinstance(mapdl.mesh.local, bool)
    assert mapdl._local == mapdl.mesh.local


@requires("pyvista")
def test_empty_mesh(mapdl, cleared):
    # Reset mesh grid
    mapdl.mesh._grid_cache = None
    assert mapdl.mesh.grid is not None

    # To avoid further cache updates
    with mapdl.mesh.ignore_cache_reset:

        if has_dependency("pyvista"):
            assert mapdl.mesh.grid.points.size == 0
            assert mapdl.mesh.grid.cells.size == 0
            assert mapdl.mesh.grid.n_points == 0
            assert mapdl.mesh.grid.n_cells == 0

        assert mapdl.mesh.n_node == 0
        assert mapdl.mesh.n_elem == 0
        assert mapdl.mesh.nnum_all.size == 0
        assert mapdl.mesh.enum_all.size == 0
        assert mapdl.mesh.nnum.size == 0
        assert mapdl.mesh.enum.size == 0
        assert mapdl.mesh.nodes.size == 0
        # assert mapdl.mesh.node_angles.size == 0 Not implemented

        # elem is a list
        assert len(mapdl.mesh.elem) == 0

        # Using size because it should be empty arrays
        assert mapdl.mesh.ekey.size == 0
        assert mapdl.mesh.et_id.size == 0
        assert mapdl.mesh.tshape.size == 0
        assert mapdl.mesh.material_type.size == 0
        assert mapdl.mesh.etype.size == 0
        assert mapdl.mesh.section.size == 0
        assert mapdl.mesh.element_coord_system.size == 0
        assert mapdl.mesh.elem_real_constant.size == 0
        assert mapdl.mesh.ekey.size == 0

        # should be empty dicts
        assert not mapdl.mesh.key_option
        assert not mapdl.mesh.tshape_key
        assert not mapdl.mesh.element_components
        assert not mapdl.mesh.node_components

        # bools
        assert not mapdl.mesh._has_elements
        assert not mapdl.mesh._has_nodes

        # Others
        if has_dependency("pyvista"):
            assert mapdl.mesh.grid.points.size == 0
            assert mapdl.mesh.grid.cells.size == 0
            assert mapdl.mesh.grid.n_points == 0
            assert mapdl.mesh.grid.n_cells == 0


def test_element_node_components(mapdl, contact_geom_and_mesh):
    mapdl.allsel()
    assert not mapdl.mesh.element_components
    assert "MYELEMCOMP" not in mapdl.mesh.element_components

    assert mapdl.mesh.node_components
    assert "TN.TGT" in mapdl.mesh.node_components
    assert "CMNODE" not in mapdl.mesh.node_components

    mapdl.cmsel("NONE")
    mapdl.cm("CMNODE", "NODE")
    mapdl.components["MYELEMCOMP"] = "ELEM", (1, 2, 3)

    assert mapdl.mesh.element_components
    assert "MYELEMCOMP" in mapdl.mesh.element_components

    assert mapdl.mesh.node_components
    assert "TN.TGT" not in mapdl.mesh.node_components
    assert "CMNODE" in mapdl.mesh.node_components

    mapdl.cmsel("NONE")
    assert not mapdl.mesh.element_components
    assert "MYELEMCOMP" not in mapdl.mesh.element_components

    assert not mapdl.mesh.node_components
    assert "TN.TGT" not in mapdl.mesh.node_components
    assert "CMNODE" not in mapdl.mesh.node_components

    mapdl.cmsel("S", "MYELEMCOMP")
    assert mapdl.mesh.element_components
    assert "MYELEMCOMP" in mapdl.mesh.element_components

    assert not mapdl.mesh.node_components
    assert "TN.TGT" not in mapdl.mesh.node_components
    assert "CMNODE" not in mapdl.mesh.node_components

    mapdl.cmsel("S", "CMNODE")
    assert mapdl.mesh.node_components
    assert "CMNODE" in mapdl.mesh.node_components
    assert "TN.TGT" not in mapdl.mesh.node_components

    mapdl.cmsel("all")
    assert mapdl.mesh.node_components
    assert "TN.TGT" in mapdl.mesh.node_components
    assert "CMNODE" in mapdl.mesh.node_components


def test_non_empty_mesh(mapdl, contact_geom_and_mesh):
    assert mapdl.mesh.n_node > 0
    assert mapdl.mesh.n_elem > 0
    assert mapdl.mesh.nnum_all.size > 0
    assert mapdl.mesh.enum_all.size > 0
    assert mapdl.mesh.nnum.size > 0
    assert mapdl.mesh.enum.size > 0
    assert mapdl.mesh.nodes.size > 0
    # assert mapdl.mesh.node_angles.size > 0 Not implemented

    # This should be a list of arrays.
    assert len(mapdl.mesh.elem) > 0
    assert mapdl.mesh.elem[0].size > 0

    # Using size because it should be non-empty arrays
    assert mapdl.mesh.ekey.size > 0
    assert mapdl.mesh.et_id.size > 0
    assert mapdl.mesh.tshape.size > 0
    assert mapdl.mesh.material_type.size > 0
    assert mapdl.mesh.etype.size > 0
    assert mapdl.mesh.section.size > 0
    assert mapdl.mesh.element_coord_system.size > 0
    assert mapdl.mesh.elem_real_constant.size > 0

    # should be non empty dicts
    assert mapdl.mesh.key_option
    assert len(mapdl.mesh.key_option.keys()) > 0
    assert mapdl.mesh.tshape_key
    assert len(mapdl.mesh.tshape_key.keys()) > 0

    mapdl.allsel()
    mapdl.cmsel("all")
    mapdl.cm("CMNODE", "NODE")
    mapdl.components["MYELEMCOMP"] = "ELEM", (1, 2, 3)

    assert mapdl.mesh.element_components
    assert "MYELEMCOMP" in mapdl.mesh.element_components
    assert mapdl.mesh.node_components
    assert "CMNODE" in mapdl.mesh.node_components

    # bools
    assert mapdl.mesh._has_elements
    assert mapdl.mesh._has_nodes

    # Others
    if has_dependency("pyvista"):
        assert isinstance(mapdl.mesh.grid, pv.UnstructuredGrid)

        assert mapdl.mesh.grid.n_cells > 0
        assert mapdl.mesh.grid.n_points > 0


def test_tshape_key(mapdl, contact_geom_and_mesh):
    tshape = mapdl.mesh.tshape_key
    assert isinstance(tshape, dict)
    assert len(tshape.keys()) > 0

    tshape = mapdl.mesh.tshape
    assert isinstance(tshape, np.ndarray)
    assert tshape.size > 0


@requires("pyvista")
def test_save(mapdl, cube_geom_and_mesh):
    # This test seems to fail when parallelized.
    fname = "mesh.vtk"
    for binary_ in [True, False]:
        mapdl.mesh.save(fname, binary_)
        assert os.path.exists(fname)

        os.remove(fname)


@requires("pyvista")
def test_grid_keeps_quadratic_tetrahedra(mapdl, cleared):
    mapdl.prep7()
    mapdl.et(1, 187)
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.esize(0.5)
    mapdl.vmesh("ALL")

    grid = mapdl.mesh.grid

    assert set(grid.celltypes) == {pv.CellType.QUADRATIC_TETRA}
    assert grid.n_points == mapdl.mesh.n_node
    assert grid.cell_data["ansys_secnum"].tolist() == [1] * grid.n_cells
    assert mapdl.mesh._surf.is_all_triangles


def test_key_option(mapdl, contact_geom_and_mesh):
    assert mapdl.mesh.key_option is not None
    assert isinstance(mapdl.mesh.key_option, dict)
    assert len(mapdl.mesh.key_option.keys()) > 0


def test_section(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.section is not None
    assert isinstance(mapdl.mesh.section, np.ndarray)
    assert mapdl.mesh.section.size > 0


def test_element_coord_system(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.element_coord_system is not None
    assert isinstance(mapdl.mesh.element_coord_system, np.ndarray)
    assert mapdl.mesh.element_coord_system.size > 0


def test_enum(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.enum is not None
    assert isinstance(mapdl.mesh.enum, np.ndarray)
    assert mapdl.mesh.enum.size > 0
    assert np.allclose(mapdl.mesh.enum, [1, 2, 3, 4, 5, 6, 7, 8])


def test_nnum(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.nnum is not None
    assert isinstance(mapdl.mesh.nnum, np.ndarray)
    assert mapdl.mesh.nnum.size == 81


def test_ekey(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.ekey is not None
    assert isinstance(mapdl.mesh.ekey, np.ndarray)
    assert mapdl.mesh.ekey.size > 0
    assert np.allclose(mapdl.mesh.ekey, [[1, 186]])


def test_nodes(mapdl, cube_geom_and_mesh):
    assert mapdl.mesh.nodes is not None
    assert isinstance(mapdl.mesh.nodes, np.ndarray)
    assert mapdl.mesh.nodes.shape == (81, 3)


def test_nodes_in_current_CS(mapdl, cleared, cube_geom_and_mesh):
    for icoord in range(6):
        mapdl.csys(icoord)
        mapdl.dsys(icoord)

        assert np.allclose(
            mapdl.mesh.nodes_in_current_CS, mapdl.nlist().to_array()[:, 1:4], atol=1e-3
        )  # nlist is not as accurate as 'nodes_in_current_CS'


def test_nodal_rotation(mapdl, cleared):
    with open(examples.verif_files.vmfiles["vm275"], "r") as fid:
        vm = fid.read()

    vm = vm.lower().replace("nrotate,all", "nrotate,all\n/eof")
    mapdl.finish()
    mapdl.input_strings(vm)
    nrotations = mapdl.mesh.nodes_rotation
    nrotation_ref = np.array(
        [
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
            [0.00, 0.00, 4.00],
        ]
    )
    assert np.allclose(nrotation_ref, nrotations[:7, :])


def test_esln(mapdl, two_dimensional_mesh):
    mapdl.nsel("S", "LOC", "X", 0)
    selected_ids = mapdl.esln("S", 0)
    expected_selected_ids = np.array([1, 41, 81, 121, 161, 201, 241, 281, 321, 361])
    assert all(selected_ids == expected_selected_ids)


def test_nsle(mapdl, two_dimensional_mesh):
    mapdl.esel("S", "CENT", "X", 0, 0.1)
    selected_ids = mapdl.nsle("S")
    expected_selected_ids = np.array(
        [
            1,
            3,
            52,
            91,
            92,
            93,
            94,
            95,
            96,
            97,
            98,
            99,
            100,
            101,
            102,
            103,
            104,
            105,
            106,
            107,
            108,
            109,
        ]
    )
    assert all(selected_ids == expected_selected_ids)


@pytest.mark.parametrize("initial_state", [None, True, False])
def test_ignore_cache_reset_context(mapdl, cleared, initial_state):
    mesh = mapdl.mesh
    previous_state = mesh._ignore_cache_reset
    mesh._ignore_cache_reset = initial_state

    with mesh.ignore_cache_reset:
        assert mesh._ignore_cache_reset is True

    assert mesh._ignore_cache_reset == initial_state
    mesh._ignore_cache_reset = previous_state


def _make_mock_mesh():
    """Return a 'MeshGrpc' wired to a mocked MAPDL instance."""
    mesh = MeshGrpc.__new__(MeshGrpc)
    mock_mapdl = MagicMock(spec=MapdlGrpc)
    mesh._mapdl_weakref = lambda: mock_mapdl
    mesh._ignore_cache_reset = False
    mesh._chunk_size = None
    mesh._thread_lock_grpc = threading.Lock()
    mesh.logger = MagicMock()
    return mesh, mock_mapdl


class TestUpdateCacheIsSerial:
    """MAPDL serves one request at a time, so the cache update must not overlap
    its requests: doing so has crashed the server with a segmentation
    violation."""

    UPDATERS = (
        "_update_cache_elem",
        "_update_cache_element_desc",
        "_update_cache_nnum",
        "_update_node_coord",
    )

    def test_updates_run_one_after_another_in_the_calling_thread(self):
        mesh, _ = _make_mock_mesh()
        order = []
        threads = []

        def record(name):
            def update():
                order.append(name)
                threads.append(threading.current_thread())

            return update

        for name in self.UPDATERS:
            setattr(mesh, name, record(name))

        mesh._update_cache()

        assert order == list(self.UPDATERS)
        assert threads == [threading.current_thread()] * len(self.UPDATERS)

    def test_a_failing_update_propagates(self):
        """A request which fails must surface instead of leaving an empty cache."""
        mesh, _ = _make_mock_mesh()
        for name in self.UPDATERS:
            setattr(mesh, name, MagicMock())
        mesh._update_cache_nnum.side_effect = MapdlConnectionError("MAPDL died")

        with pytest.raises(MapdlConnectionError, match="MAPDL died"):
            mesh._update_cache()

        mesh._update_node_coord.assert_not_called()


@requires("pyvista")
@requires("ansys-mapdl-reader")
class TestMeshGrid:
    @pytest.mark.parametrize(
        "corners,edges,ansys_type,celltype",
        [
            (TET_CORNERS, TET_EDGES, 187, "QUADRATIC_TETRA"),
            (HEX_CORNERS, HEX_EDGES, 186, "QUADRATIC_HEXAHEDRON"),
        ],
    )
    def test_grid_preserves_quadratic_cell_types(
        self, corners, edges, ansys_type, celltype
    ):
        mapdl = _single_element_mapdl(corners, edges, ansys_type)

        grid = mapdl.mesh.grid

        assert grid.celltypes.tolist() == [pv.CellType[celltype]]
        assert grid.n_points == len(corners) + len(edges)
        assert mapdl.mesh._surf.n_points == len(corners)

    def test_grid_carries_section_esys_and_keyopt_metadata(self):
        mapdl = _two_tet_mapdl(keyopts={2: 1, 5: 3})

        grid = mapdl.mesh.grid

        assert grid.cell_data["ansys_secnum"].tolist() == [1, 3]
        assert grid.cell_data["ansys_esys"].tolist() == [0, 11]
        keyopt = grid.field_data["ansys_keyopt"]
        assert keyopt.dtype == np.int32
        assert keyopt.tolist() == [[1, 2, 1], [1, 5, 3]]

    def test_grid_omits_keyopt_field_without_nonzero_key_options(self):
        mapdl = _two_tet_mapdl()
        assert "ansys_keyopt" not in mapdl.mesh.grid.field_data

    def test_expand_etblock_lets_archive_read_mapdl_2026_r1_cdwrite(self, tmp_path):
        path = shutil.copy(CDWRITE_26_1, tmp_path / "model.cdb")

        _expand_etblock(path)

        text = Path(path).read_text()
        assert "ETBLOCK" not in text
        assert "ET,1,186\nKEYOPT,1,2,1\nET,3,181\nKEYOPT,3,3,2\nKEYOPT,3,8,2\n" in text
        archive = Archive(path, force_linear=False)
        np.testing.assert_array_equal(archive.ekey, [[1, 186], [3, 181]])
        assert archive.key_option == {1: [[2, 1]], 3: [[3, 2], [8, 2]]}
        np.testing.assert_array_equal(archive.nnum, np.arange(1, 33))
        np.testing.assert_array_equal(archive.enum, [1, 2, 3])

    def test_expand_etblock_copies_the_rest_of_the_file_verbatim(self, tmp_path):
        path = shutil.copy(CDWRITE_26_1, tmp_path / "model.cdb")
        original = CDWRITE_26_1.read_bytes()
        tail = original[original.index(b"\nTYPE,") + 1 :]

        _expand_etblock(path)

        assert Path(path).read_bytes().endswith(tail)

    @pytest.mark.parametrize(
        "text",
        ["ET,1,185\nNBLOCK,6,SOLID,1,1\nETBLOCK,1,1\n", "ET,1,185\n"],
        ids=["after-nblock", "absent"],
    )
    def test_expand_etblock_leaves_files_without_leading_etblock_unchanged(
        self, tmp_path, text
    ):
        path = tmp_path / "model.cdb"
        path.write_bytes(text.encode())

        _expand_etblock(path)

        assert path.read_bytes() == text.encode()

    @pytest.mark.parametrize("boundary", [b"NBLOCK,6", b"EBLOCK,19"])
    def test_expand_etblock_handles_multiple_header_blocks(self, tmp_path, boundary):
        path = tmp_path / "model.cdb"
        tail = boundary + b"\r\nETBLOCK,1,4\r\n"
        path.write_bytes(
            b"ETBLOCK,1,1\n(2i9,19a9)\n1 186 0 1\n-1\nTYPE,1\n"
            b"etblock,1,3\n(2i9,19a9)\n3 181 0 0 2\n-1\n" + tail
        )

        _expand_etblock(path)

        assert path.read_bytes() == (
            b"ET,1,186\nKEYOPT,1,2,1\nTYPE,1\nET,3,181\nKEYOPT,3,3,2\n" + tail
        )

    def test_to_pyvista_exports_whole_model_with_unselected_components(self):
        mapdl = _component_mapdl()
        assert mapdl.mesh.enum.tolist() == [2]

        grid = mapdl.mesh.to_pyvista()

        assert grid.cell_data["ansys_elem_num"].tolist() == [1, 2]
        assert grid.point_data["ansys_node_num"].tolist() == list(range(1, 21))
        assert grid.celltypes.tolist() == [pv.CellType.QUADRATIC_TETRA] * 2
        left = grid.point_data["LEFT"]
        assert left.dtype == np.bool_
        assert np.flatnonzero(left).tolist() == [0, 1, 2]
        assert grid.cell_data["SECOND"].tolist() == [False, True]
        assert ("NODE", "NLIST") in mapdl.array_queries
        arrays = [*grid.point_data, *grid.cell_data]
        assert not [name for name in arrays if name.startswith("__")]

    def test_to_pyvista_restores_caller_selection(self):
        mapdl = _component_mapdl()
        assert mapdl.mesh.nnum.tolist() == [11]

        mapdl.mesh.to_pyvista()

        assert mapdl.mesh.nnum.tolist() == [11]
        assert mapdl.mesh.enum.tolist() == [2]
        assert mapdl.mesh.node_components == {}
        assert list(mapdl.mesh.element_components) == ["SECOND"]
        assert set(mapdl.model_components) == {"LEFT", "SECOND"}

    def test_to_pyvista_selected_only_exports_active_selection(self):
        mapdl = _component_mapdl()
        mapdl.nsle("S")

        grid = mapdl.mesh.to_pyvista(selected_only=True)

        assert grid.cell_data["ansys_elem_num"].tolist() == [2]
        assert grid.point_data["ansys_node_num"].tolist() == list(range(11, 21))
        assert "LEFT" not in grid.point_data
        assert grid.cell_data["SECOND"].tolist() == [True]
        assert mapdl.mesh.nnum.tolist() == list(range(11, 21))
        assert list(mapdl.mesh.element_components) == ["SECOND"]

    def test_to_pyvista_force_linear_without_components(self):
        mapdl = _component_mapdl()

        grid = mapdl.mesh.to_pyvista(include_components=False, force_linear=True)

        assert grid.celltypes.tolist() == [pv.CellType.TETRA] * 2
        assert "LEFT" not in grid.point_data
        assert "SECOND" not in grid.cell_data

    def test_to_pyvista_empty_model_returns_empty_grid(self):
        mapdl = _FakeMapdl()

        grid = mapdl.mesh.to_pyvista()

        assert isinstance(grid, pv.UnstructuredGrid)
        assert grid.n_points == 0
        assert grid.n_cells == 0

    def test_to_pyvista_reuses_cached_grid_when_everything_is_selected(
        self, monkeypatch
    ):
        mapdl = _two_tet_mapdl()
        cached = mapdl.mesh.grid
        parse = MagicMock(side_effect=AssertionError("grid downloaded again"))
        monkeypatch.setattr(mapdl.mesh, "_parse_vtk", parse)

        grid = mapdl.mesh.to_pyvista(include_components=False)

        assert grid is not cached
        assert grid.cell_data["ansys_elem_num"].tolist() == [1, 2]


_WORKBENCH_CDB = b"""/batch
/com,*********** Nodes for the whole assembly ***********
nblock,3,,4
(1i9,3e20.9e3)
        1     0.00000000E+000     0.00000000E+000     0.00000000E+000
        2     1.00000000E+000     0.00000000E+000     0.00000000E+000
        3     0.00000000E+000     1.00000000E+000     0.00000000E+000
        4     0.00000000E+000     0.00000000E+000     1.00000000E+000
-1
/wb,elem,start
et,1,185
keyopt,1,2,3
eblock,19,solid,,1
(19i9)
        1        1        1        1        0        0        0        0        8        0        1        1        2        3        3        4        4        4        4
       -1
/wb,elem,end
cmblock,FIXED,NODE,        2
(8i10)
         1         2
d,1,ux,0
/gst,on,on
"""


def _read_archive(path):
    archive_path = Path(f"{path}.archive.cdb")
    shutil.copy(path, archive_path)
    _expand_etblock(archive_path)
    return Archive(archive_path, force_linear=False)


class _CdbMapdl(_FakeMapdl):
    """Fake gRPC server whose ``CDWRITE`` writes a 2026 R1 file in a remote directory."""

    def __init__(self, server_dir, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._mode = "grpc"
        self.server_dir = server_dir
        self.cdwrites = []

    def cdwrite(self, option="", fname="", ext="", **kwargs):
        self.cdwrites.append((option, sorted(self.nsel_ids), sorted(self.esel_ids)))
        shutil.copy(CDWRITE_26_1, self.server_dir / f"{fname}.{ext}")

    def download(self, files, target_dir=None, **kwargs):
        shutil.copy(self.server_dir / files, target_dir)
        return [files]

    def slashdelete(self, fname="", ext="", **kwargs):
        (self.server_dir / f"{fname}.{ext}").unlink()


def _cdb_mapdl(tmp_path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    base = _component_mapdl()
    mapdl = _CdbMapdl(
        server_dir,
        base.model_nodes,
        base.model_elements,
        {1: (187, {})},
        {name: (kind, ids) for name, (kind, ids) in base.model_components.items()},
    )
    mapdl.cmsel("U", "LEFT")
    mapdl.esel("S", "ELEM", "", 2)
    mapdl.nsel("S", "NODE", "", 11)
    return mapdl


def _fake_meshio(monkeypatch):
    written = []
    meshio = SimpleNamespace(
        Mesh=lambda points, cells, **kwargs: SimpleNamespace(
            points=points, cells=cells, **kwargs
        ),
        write=lambda path, mesh: written.append((path, mesh)),
    )
    monkeypatch.setitem(sys.modules, "meshio", meshio)
    return written


def _hex_and_beam_mapdl():
    hex_points = _quadratic_points(HEX_CORNERS, HEX_EDGES)
    beam_points = [(3, 0, 0), (4, 0, 0), (3.5, 0, 0)]
    nodes = {i + 1: tuple(p) for i, p in enumerate([*hex_points, *beam_points])}
    elements = {
        1: dict(mat=2, type=1, real=3, secnum=4, esys=0, nodes=list(range(1, 21))),
        5: dict(mat=1, type=2, real=1, secnum=7, esys=0, nodes=[21, 22, 23]),
    }
    components = {"ENDS": ("NODE", [1, 22]), "BEAM": ("ELEM", [5])}
    return _FakeMapdl(nodes, elements, {1: (186, {}), 2: (189, {})}, components)


@requires("pyvista")
@requires("ansys-mapdl-reader")
class TestMeshExport:
    def test_filter_cdb_keeps_mapdl_2026_r1_mesh_blocks_only(self, tmp_path):
        target = tmp_path / "mesh.cdb"

        _filter_cdb(CDWRITE_26_1, target, components=True)

        text = target.read_text()
        assert text.startswith("/PREP7\nETBLOCK,")
        for dropped in ("NUMOFF", "*SET", "DOF,", "TYPE,", "/GO", "FINISH", "ERESX"):
            assert dropped not in text
        archive = _read_archive(target)
        np.testing.assert_array_equal(archive.ekey, [[1, 186], [3, 181]])
        np.testing.assert_array_equal(archive.nnum, np.arange(1, 33))
        np.testing.assert_array_equal(archive.enum, [1, 2, 3])
        assert archive.node_components["FIXED"].tolist() == [
            1,
            2,
            3,
            14,
            21,
            25,
            27,
            31,
        ]
        assert archive.element_components["SKIN"].tolist() == [3]

    def test_filter_cdb_drops_components_on_request(self, tmp_path):
        target = tmp_path / "mesh.cdb"

        _filter_cdb(CDWRITE_26_1, target, components=False)

        assert "CMBLOCK" not in target.read_text()
        assert _read_archive(target).enum.tolist() == [1, 2, 3]

    def test_filter_cdb_keeps_only_visible_node_and_element_components(self, tmp_path):
        source, target = tmp_path / "cmblocks.cdb", tmp_path / "mesh.cdb"
        blocks = [
            ("FIXED", "NODE"),
            ("SKIN", "ELEM"),
            ("__CMP_NODEVWLEH__", "NODE"),
            ("__CMP_ELEMABCDE__", "ELEM"),
            ("SOLIDS", "VOLU"),
            ("FACES", "AREA"),
            ("EDGES", "LINE"),
            ("CORNERS", "KP"),
        ]
        source.write_bytes(
            b"".join(
                b"CMBLOCK,%s,%s,       1\n(8i10)\n         1\n"
                % (n.encode(), k.encode())
                for n, k in blocks
            )
        )

        _filter_cdb(source, target, components=True)

        assert target.read_bytes() == (
            b"/PREP7\n"
            b"CMBLOCK,FIXED,NODE,       1\n(8i10)\n         1\n"
            b"CMBLOCK,SKIN,ELEM,       1\n(8i10)\n         1\n"
        )

    def test_filter_cdb_reads_lowercase_workbench_blocks(self, tmp_path):
        source, target = tmp_path / "wb.cdb", tmp_path / "mesh.cdb"
        source.write_bytes(_WORKBENCH_CDB)

        _filter_cdb(source, target, components=True)

        text = target.read_text()
        assert "/wb" not in text and "d,1" not in text and "/gst" not in text
        assert "keyopt,1,2,3\n" in text and text.endswith("         1         2\n")
        archive = _read_archive(target)
        np.testing.assert_array_equal(archive.nnum, [1, 2, 3, 4])
        assert archive.key_option == {1: [[2, 3]]}
        assert archive.node_components["FIXED"].tolist() == [1, 2]

    def test_filter_cdb_reads_headerless_indented_blocks(self, tmp_path):
        source, target = tmp_path / "bare.cdb", tmp_path / "mesh.cdb"
        source.write_bytes(b"et,1,185\n  keyopt,1,2,3\n  /com\n")

        _filter_cdb(source, target, components=True)

        assert target.read_bytes() == b"/PREP7\net,1,185\n  keyopt,1,2,3\n"

    def test_filter_cdb_rejects_unterminated_blocks(self, tmp_path):
        source = tmp_path / "bad.cdb"
        source.write_bytes(b"/PREP7\nEBLOCK,19,SOLID,1,1\n(19i9)\n        1\n")

        with pytest.raises(ValueError, match="Unterminated EBLOCK block"):
            _filter_cdb(source, tmp_path / "mesh.cdb", components=True)

    @pytest.mark.parametrize("n_midside", [0, 1, 3])
    def test_ids_mask_ignores_appended_midside_points(self, n_midside):
        # Grids repaired by ``fix_missing_midside`` end with ``-1`` node numbers.
        base = list(range(1, 36)) + [n for n in range(41, 61) if n not in (49, 50)]
        ids = np.array(base + list(range(61, 71)) + [81, 82, 83] + [-1] * n_midside)

        mask = _ids_mask(ids, np.array([81, 82, 83]))

        assert ids[mask].tolist() == [81, 82, 83]

    def test_ids_mask_without_real_ids(self):
        assert not _ids_mask(np.array([-1, -1]), np.array([1])).any()

    def test_export_cdb_writes_whole_model_with_native_cdwrite(self, tmp_path):
        mapdl = _cdb_mapdl(tmp_path)

        path = mapdl.export_mesh(tmp_path / "out" / ".." / "model.CDB")

        assert path == (tmp_path / "model.CDB").resolve()
        [(option, nodes, elems)] = mapdl.cdwrites
        assert option == "DB"
        assert nodes == list(range(1, 21)) and elems == [1, 2]
        assert list(mapdl.server_dir.iterdir()) == []
        assert "NUMOFF" not in path.read_text()
        assert _read_archive(path).node_components["FIXED"].size == 8
        assert sorted(mapdl.nsel_ids) == [11] and sorted(mapdl.esel_ids) == [2]

    def test_export_cdb_selected_only_keeps_active_selection(self, tmp_path):
        mapdl = _cdb_mapdl(tmp_path)
        mapdl.nsle("S")

        mapdl.export_mesh(tmp_path / "model.cdb", selected_only=True)

        [(_, nodes, elems)] = mapdl.cdwrites
        assert nodes == list(range(11, 21)) and elems == [2]

    def test_export_selected_only_rejects_elements_using_unselected_nodes(
        self, tmp_path
    ):
        mapdl = _cdb_mapdl(tmp_path)

        with pytest.raises(ValueError, match="use unselected nodes"):
            mapdl.export_mesh(tmp_path / "model.cdb", selected_only=True)
        assert mapdl.cdwrites == [] and sorted(mapdl.nsel_ids) == [11]

    def test_export_cdb_rejects_force_linear(self, tmp_path):
        with pytest.raises(ValueError, match="`force_linear=True` is not supported"):
            _cdb_mapdl(tmp_path).export_mesh(tmp_path / "model.cdb", force_linear=True)

    def test_export_cdb_copies_from_local_console_directory(
        self, tmp_path, monkeypatch
    ):
        mapdl = _cdb_mapdl(tmp_path)
        mapdl._mode = "console"
        monkeypatch.setattr(type(mapdl), "directory", mapdl.server_dir, raising=False)

        path = mapdl.export_mesh(tmp_path / "model.cdb", include_components=False)

        assert "CMBLOCK" not in path.read_text()
        assert list(mapdl.server_dir.iterdir()) == []

    def test_export_vtu_writes_whole_model_with_components(self, tmp_path):
        mapdl = _component_mapdl()

        grid = pv.read(mapdl.export_mesh(tmp_path / "model.vtu"))

        assert grid.cell_data["ansys_elem_num"].tolist() == [1, 2]
        assert grid.celltypes.tolist() == [pv.CellType.QUADRATIC_TETRA] * 2
        assert np.flatnonzero(grid.point_data["LEFT"]).tolist() == [0, 1, 2]
        assert grid.cell_data["SECOND"].tolist() == [0, 1]

    def test_export_legacy_vtk_as_ascii(self, tmp_path):
        path = _component_mapdl().export_mesh(tmp_path / "model.vtk", binary=False)

        assert b"ASCII" in path.read_bytes()[:200]

    def test_export_other_formats_with_meshio(self, tmp_path, monkeypatch):
        written = _fake_meshio(monkeypatch)

        path = _hex_and_beam_mapdl().export_mesh(tmp_path / "model.msh")

        [(target, mesh)] = written
        assert target == str(tmp_path / "model.msh")
        assert path == (tmp_path / "model.msh").resolve()
        assert [(kind, np.shape(cells)) for kind, cells in mesh.cells] == [
            ("hexahedron20", (1, 20)),
            ("line3", (1, 3)),
        ]
        np.testing.assert_allclose(
            mesh.points[mesh.point_sets["ENDS"]], [[0, 0, 0], [4, 0, 0]]
        )
        assert [ids.tolist() for ids in mesh.cell_sets["BEAM"]] == [[], [0]]
        data = {k: [v.tolist() for v in values] for k, values in mesh.cell_data.items()}
        assert data["ansys_elem_num"] == [[1], [5]]
        assert data["ansys_secnum"] == [[4], [7]]
        assert data["ansys_elem_type_num"] == [[186], [189]]

    def test_export_meshio_force_linear_writes_corner_nodes_only(
        self, tmp_path, monkeypatch
    ):
        written = _fake_meshio(monkeypatch)

        _two_tet_mapdl().export_mesh(tmp_path / "model.med", force_linear=True)

        [(_, mesh)] = written
        [(kind, cells)] = mesh.cells
        assert kind == "tetra" and cells.shape == (2, 4)
        assert cells[1].tolist() == [10, 11, 12, 13]

    def test_export_other_formats_requires_meshio(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "meshio", None)

        with pytest.raises(
            ImportError, match="Exporting '.xdmf' meshes requires the optional 'meshio'"
        ):
            _component_mapdl().export_mesh(tmp_path / "model.XDMF")

    @pytest.mark.parametrize("name", ["model.cdb", "model.vtu", "model.msh"])
    def test_export_rejects_empty_mesh(self, tmp_path, monkeypatch, name):
        _fake_meshio(monkeypatch)
        mapdl = _CdbMapdl(tmp_path)

        with pytest.raises(ValueError, match="The mesh is empty"):
            mapdl.export_mesh(tmp_path / name)
        assert not (tmp_path / name).exists() and mapdl.cdwrites == []

    def test_export_skips_components_on_request(self, tmp_path):
        grid = pv.read(
            _component_mapdl().export_mesh(
                tmp_path / "model.vtu", include_components=False
            )
        )

        assert "LEFT" not in grid.point_data and "SECOND" not in grid.cell_data

    def test_mesh_export_delegates_to_export_mesh(self, tmp_path):
        mapdl = _component_mapdl()
        calls = []
        mapdl.export_mesh = (
            lambda *args, **kwargs: calls.append((args, kwargs)) or "out"
        )

        out = mapdl.mesh.export(tmp_path / "m.vtu", selected_only=True, binary=False)

        assert out == "out"
        assert calls == [
            (
                (tmp_path / "m.vtu",),
                dict(
                    include_components=True,
                    selected_only=True,
                    force_linear=False,
                    binary=False,
                ),
            )
        ]


def _live_model(mapdl):
    mapdl.prep7()
    mapdl.et(1, 187)
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.esize(0.5)
    mapdl.vmesh("ALL")
    mapdl.nsel("S", "LOC", "X", 0)
    mapdl.cm("NFIX", "NODE")
    mapdl.esel("S", "ELEM", "", 1)
    mapdl.cm("EONE", "ELEM")
    mapdl.allsel()


@requires("grpc")
@requires("pyvista")
@requires("ansys-mapdl-reader")
def test_live_export_cdb_includes_unselected_components(mapdl, cleared, tmp_path):
    _live_model(mapdl)
    n_node, n_elem = mapdl.mesh.n_node, mapdl.mesh.n_elem
    nfix = sorted(mapdl.components["NFIX"].items)
    mapdl.cmsel("U", "NFIX")
    mapdl.esel("S", "ELEM", "", 1)

    archive = _read_archive(mapdl.export_mesh(tmp_path / "model.cdb"))

    assert archive.n_node == n_node and archive.n_elem == n_elem
    assert archive.node_components["NFIX"].tolist() == nfix
    assert archive.element_components["EONE"].tolist() == [1]
    assert mapdl.mesh.enum.tolist() == [1]
    assert "NFIX" not in mapdl.components


@requires("grpc")
@requires("pyvista")
def test_live_export_selected_only(mapdl, cleared, tmp_path):
    _live_model(mapdl)
    mapdl.esel("S", "ELEM", "", 1)
    mapdl.nsel("S", "NODE", "", 1)

    with pytest.raises(ValueError, match="use unselected nodes"):
        mapdl.export_mesh(tmp_path / "model.cdb", selected_only=True)
    mapdl.nsle("S")
    grid = pv.read(mapdl.export_mesh(tmp_path / "model.vtu", selected_only=True))

    assert grid.cell_data["ansys_elem_num"].tolist() == [1]
    assert set(grid.celltypes) == {pv.CellType.QUADRATIC_TETRA}
    assert grid.cell_data["EONE"].tolist() == [1]


@requires("grpc")
@requires("pyvista")
def test_live_to_pyvista_includes_unselected_component(mapdl, cleared):
    _live_model(mapdl)
    nfix = sorted(mapdl.components["NFIX"].items)
    mapdl.cmsel("U", "NFIX")

    grid = mapdl.mesh.to_pyvista()

    assert grid.point_data["ansys_node_num"][grid.point_data["NFIX"]].tolist() == nfix
    assert "NFIX" not in mapdl.components
