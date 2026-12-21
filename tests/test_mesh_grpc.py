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
import threading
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
    _single_element_mapdl,
    _two_tet_mapdl,
)

if has_dependency("pyvista") and has_dependency("ansys-mapdl-reader"):
    from ansys.mapdl.reader import Archive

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
