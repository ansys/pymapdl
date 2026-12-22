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


"""Offline tests for ``Mapdl.load_mesh`` over an ``Archive``-backed MAPDL double."""

import copy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import has_dependency

if not (has_dependency("pyvista") and has_dependency("ansys-mapdl-reader")):
    pytest.skip(
        allow_module_level=True,
        reason="Skipping because 'pyvista' or 'ansys-mapdl-reader' is not installed",
    )

from ansys.mapdl.reader import Archive
import pyvista as pv
from pyvista import CellType

from ansys.mapdl.core._mapdl_extended.mesh_import import _ExtendedMeshImportMixin
from ansys.mapdl.core.mapdl_console import MapdlConsole
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc
from ansys.mapdl.core.mesh.bridge import _mesh_data_from_grid, _write_mesh_archive


class _ArchiveMapdl(_ExtendedMeshImportMixin):
    """MAPDL double whose ``cdread`` parses the Mesh Archive with the real reader."""

    def __init__(self, node_max=0, elem_max=0, etypes=None, components=None):
        self.node_max = node_max
        self.elem_max = elem_max
        self.etypes = dict(etypes or {})
        self.components = dict(components or {})
        self.calls = []
        self.cdb = ""
        self.archive = None
        self._local = True

    def get_value(self, entity, entnum, item1, it1num):
        assert (entnum, item1) == (0, "NUM")
        return float(
            {
                ("NODE", "MAXD"): self.node_max,
                ("ELEM", "MAXD"): self.elem_max,
                ("ETYP", "MAX"): max(self.etypes, default=0),
            }[(entity, it1num)]
        )

    def prep7(self, **kwargs):
        self.calls.append(("PREP7",))

    def allsel(self, **kwargs):
        self.calls.append(("ALLSEL",))

    def cmsel(self, type_, *args, **kwargs):
        self.calls.append(("CMSEL", type_))

    def cmdele(self, name, **kwargs):
        self.calls.append(("CMDELE", name))
        del self.components[name]

    def edele(self, iel1, **kwargs):
        self.calls.append(("EDELE", iel1))

    def ndele(self, node1, **kwargs):
        self.calls.append(("NDELE", node1))

    def run(self, command, **kwargs):
        self.calls.append(("RUN", command))

    def slashdelete(self, fname, ext, **kwargs):
        self.calls.append(("/DELETE", fname, ext))

    def cdread(self, option, fname, *args):
        self.calls.append(("CDREAD", option))
        self.cdb = Path(fname).read_text()
        # Element types already in the database are visible to the reader too.
        predefined = "".join(f"ET,{i},{n}\n" for i, n in self.etypes.items())
        with tempfile.TemporaryDirectory() as tmpdir:
            database = Path(tmpdir) / "database.cdb"
            database.write_text(predefined + self.cdb, newline="\n")
            self.archive = Archive(database, force_linear=False)

    def _reset_cache(self):
        self.calls.append(("RESET",))

    @property
    def mesh(self):
        if self.archive is None:
            return SimpleNamespace(ekey=np.array(list(self.etypes.items())))
        return self.archive


def _single_cell(celltype, n_points, seed=0):
    points = np.random.default_rng(seed).random((n_points, 3))
    return pv.UnstructuredGrid(
        np.hstack([[n_points], np.arange(n_points)]), [celltype], points
    )


def _two_hexes():
    return pv.ImageData(dimensions=(3, 2, 2)).cast_to_unstructured_grid()


def _cell_nodes(mesh, index=0):
    return mesh.elem[index][10:].tolist()


def test_load_mesh_is_available_on_grpc_and_console_sessions():
    assert issubclass(MapdlGrpc, _ExtendedMeshImportMixin)
    assert issubclass(MapdlConsole, _ExtendedMeshImportMixin)


def test_load_mesh_hexahedron_round_trips_through_mesh_archive():
    grid = _single_cell(CellType.HEXAHEDRON, 8)
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(grid)

    assert mesh is mapdl.archive
    np.testing.assert_array_equal(mesh.nnum, np.arange(1, 9))
    np.testing.assert_allclose(mesh.nodes, grid.points, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(mesh.ekey, [[1, 185]])
    assert mesh.grid.celltypes.tolist() == [CellType.HEXAHEDRON]
    assert mapdl.calls[0] == ("PREP7",)
    assert ("CDREAD", "DB") in mapdl.calls
    assert mapdl.calls[-1] == ("RESET",)


def test_load_mesh_deletes_uploaded_archive_on_remote_sessions():
    mapdl = _ArchiveMapdl()
    mapdl._local = False

    mapdl.load_mesh(_two_hexes())

    name, ext = mapdl.calls[mapdl.calls.index(("CDREAD", "DB")) + 1][1:]
    assert name.startswith("_load_mesh_") and ext == "cdb"


def test_load_mesh_writes_lf_fixed_width_mesh_archive(tmp_path):
    grid = _single_cell(CellType.QUADRATIC_HEXAHEDRON, 20)
    grid.point_data["ansys_node_num"] = np.arange(20, 0, -1)
    grid.points[0] = [-1.5, 0.0, 1e-7]
    path = tmp_path / "mesh.cdb"

    _write_mesh_archive(_mesh_data_from_grid(grid), path)

    raw = path.read_bytes()
    assert b"\r" not in raw
    lines = raw.decode().splitlines()
    nblock = lines.index("(3i10,6e21.13e3)")
    assert lines[nblock + 1].startswith("         1         0         0")
    assert lines[nblock + 20] == (
        "        20         0         0-1.5000000000000E+000"
        " 0.0000000000000E+000 1.0000000000000E-007"
    )
    eblock = lines.index("(19i10)")
    assert len(lines[eblock + 1]) == 190 and len(lines[eblock + 2]) == 120
    assert lines[eblock + 3] == "        -1"


@pytest.mark.parametrize(
    "celltype,n_points,etype,number,read_type,order",
    [
        (CellType.VERTEX, 1, None, 21, CellType.VERTEX, None),
        (CellType.LINE, 2, None, 188, CellType.LINE, None),
        (CellType.LINE, 2, "LINK180", 180, CellType.LINE, None),
        (CellType.QUADRATIC_EDGE, 3, None, 189, CellType.QUADRATIC_EDGE, None),
        (CellType.TRIANGLE, 3, None, 181, CellType.TRIANGLE, None),
        (CellType.TRIANGLE, 3, "PLANE182", 182, CellType.TRIANGLE, None),
        (CellType.TRIANGLE, 3, "SURF154", 154, CellType.TRIANGLE, None),
        (CellType.QUAD, 4, "SURF154", 154, CellType.QUAD, None),
        (CellType.QUAD, 4, None, 181, CellType.QUAD, None),
        (CellType.PIXEL, 4, None, 181, CellType.QUAD, [0, 1, 3, 2]),
        (CellType.QUADRATIC_TRIANGLE, 6, None, 281, CellType.QUADRATIC_TRIANGLE, None),
        (
            CellType.QUADRATIC_TRIANGLE,
            6,
            "PLANE183",
            183,
            CellType.QUADRATIC_TRIANGLE,
            None,
        ),
        (CellType.QUADRATIC_QUAD, 8, None, 281, CellType.QUADRATIC_QUAD, None),
        (CellType.TETRA, 4, None, 185, CellType.TETRA, None),
        (CellType.PYRAMID, 5, None, 185, CellType.PYRAMID, None),
        (CellType.WEDGE, 6, None, 185, CellType.WEDGE, None),
        (CellType.HEXAHEDRON, 8, "SOLID278", 278, CellType.HEXAHEDRON, None),
        (CellType.VOXEL, 8, None, 185, CellType.HEXAHEDRON, [0, 1, 3, 2, 4, 5, 7, 6]),
        (CellType.QUADRATIC_TETRA, 10, None, 187, CellType.QUADRATIC_TETRA, None),
        (CellType.QUADRATIC_TETRA, 10, "SOLID186", 186, CellType.QUADRATIC_TETRA, None),
        (CellType.QUADRATIC_PYRAMID, 13, None, 186, CellType.QUADRATIC_PYRAMID, None),
        (CellType.QUADRATIC_WEDGE, 15, None, 186, CellType.QUADRATIC_WEDGE, None),
        (
            CellType.QUADRATIC_HEXAHEDRON,
            20,
            "SOLID279",
            279,
            CellType.QUADRATIC_HEXAHEDRON,
            None,
        ),
    ],
)
def test_load_mesh_round_trips_every_topology(
    celltype, n_points, etype, number, read_type, order
):
    grid = _single_cell(celltype, n_points)

    mesh = _ArchiveMapdl().load_mesh(grid, etype=etype)

    np.testing.assert_array_equal(mesh.ekey, [[1, number]])
    read = mesh.grid
    assert read.celltypes.tolist() == [read_type]
    expected = grid.points[order if order is not None else slice(None)]
    np.testing.assert_allclose(
        read.points[read.cell_connectivity], expected, rtol=0, atol=1e-12
    )


@pytest.mark.parametrize("cell", [pv.examples.cells.Wedge, pv.examples.cells.Pyramid])
def test_load_mesh_keeps_positive_volume_of_degenerate_solids(cell):
    grid = cell()
    assert grid.volume > 0

    mesh = _ArchiveMapdl().load_mesh(grid)

    assert mesh.grid.volume == pytest.approx(grid.volume)


def test_load_mesh_casts_pyvista_datasets():
    mesh = _ArchiveMapdl().load_mesh(pv.Plane(i_resolution=2, j_resolution=1))

    np.testing.assert_array_equal(mesh.ekey, [[1, 181]])
    assert mesh.n_elem == 2


def test_load_mesh_rejects_unsupported_input():
    with pytest.raises(TypeError, match="PyVista dataset, a meshio.Mesh"):
        _ArchiveMapdl().load_mesh(np.zeros((3, 3)))


@pytest.mark.parametrize(
    "celltype,n_points,etype,match",
    [
        (CellType.HEXAHEDRON, 8, "SOLID187", "SOLID187 cannot represent HEXAHEDRON"),
        (CellType.TETRA, 4, "SHELL181", "SHELL181 cannot represent TETRA"),
        (
            CellType.QUADRATIC_TETRA,
            10,
            "SOLID185",
            "SOLID185 cannot represent QUADRATIC_TETRA",
        ),
        (
            CellType.QUADRATIC_EDGE,
            3,
            "LINK180",
            "LINK180 cannot represent QUADRATIC_EDGE",
        ),
        (CellType.HEXAHEDRON, 8, "SOLID181", "Unsupported element type 'SOLID181'"),
        (CellType.HEXAHEDRON, 8, "FOO", "Unsupported element type 'FOO'"),
        (CellType.POLY_VERTEX, 2, None, "Unsupported VTK cell type POLY_VERTEX"),
    ],
)
def test_load_mesh_rejects_incompatible_element_types_before_touching_mapdl(
    celltype, n_points, etype, match
):
    mapdl = _ArchiveMapdl()

    with pytest.raises(ValueError, match=match):
        mapdl.load_mesh(_single_cell(celltype, n_points), etype=etype)
    assert mapdl.calls == []


def test_load_mesh_accepts_element_number_strings():
    mesh = _ArchiveMapdl().load_mesh(
        _single_cell(CellType.QUADRATIC_TETRA, 10), etype="187"
    )

    np.testing.assert_array_equal(mesh.ekey, [[1, 187]])


def test_load_mesh_references_existing_element_type_id():
    mapdl = _ArchiveMapdl(etypes={4: 185})

    mesh = mapdl.load_mesh(_two_hexes(), etype=4)

    assert "\nET," not in mapdl.cdb
    np.testing.assert_array_equal(mesh.ekey, [[4, 185]])
    np.testing.assert_array_equal(mesh.et_id, [4, 4])


def test_load_mesh_rejects_undefined_element_type_id():
    mapdl = _ArchiveMapdl(etypes={1: 185})

    with pytest.raises(ValueError, match=r"Element type IDs \[3\] are not defined"):
        mapdl.load_mesh(_two_hexes(), etype=3)
    assert mapdl.calls == []


def test_load_mesh_rejects_existing_element_type_with_incompatible_topology():
    with pytest.raises(ValueError, match="SOLID187 cannot represent VOXEL"):
        _ArchiveMapdl(etypes={2: 187}).load_mesh(_two_hexes(), etype=2)


def test_load_mesh_maps_element_types_per_topology():
    tet10 = _single_cell(CellType.QUADRATIC_TETRA, 10)
    hexa = _single_cell(CellType.HEXAHEDRON, 8, seed=1)
    tri = _single_cell(CellType.TRIANGLE, 3, seed=2)
    grid = tet10.merge([hexa, tri], merge_points=False)
    mapdl = _ArchiveMapdl(etypes={7: 278})

    mesh = mapdl.load_mesh(
        grid,
        etype={"tetra10": "SOLID227", CellType.HEXAHEDRON: 7},
        keep_boundary_elements=True,
    )

    assert sorted(map(tuple, mesh.ekey.tolist())) == [(7, 278), (8, 227), (9, 181)]
    assert dict(zip(mesh.enum.tolist(), mesh.et_id.tolist())) == {1: 8, 2: 7, 3: 9}


def test_load_mesh_new_element_type_ids_start_above_existing_ones():
    mesh = _ArchiveMapdl(etypes={1: 187}).load_mesh(_two_hexes(), etype="SOLID185")

    np.testing.assert_array_equal(mesh.et_id, [2, 2])


def test_load_mesh_reuses_element_type_metadata_on_grid():
    grid = _single_cell(CellType.QUADRATIC_HEXAHEDRON, 20)
    grid.cell_data["ansys_etype"] = [3]
    grid.cell_data["ansys_elem_type_num"] = [279]
    grid.field_data["ansys_keyopt"] = np.array([[3, 2, 1], [5, 1, 1]], np.int32)

    mesh = _ArchiveMapdl().load_mesh(grid)

    np.testing.assert_array_equal(mesh.ekey, [[3, 279]])
    assert mesh.key_option == {3: [[2, 1]]}


def test_load_mesh_round_trips_archive_grid_with_omitted_midside_nodes():
    grid = _single_cell(CellType.QUADRATIC_TETRA, 10)
    grid.point_data["ansys_node_num"] = np.array(
        [11, 12, 13, 14, 15, -1, 17, 18, 19, -1], np.float64
    )
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(grid)

    np.testing.assert_array_equal(mesh.nnum, [11, 12, 13, 14, 15, 17, 18, 19])
    assert _cell_nodes(mesh) == [11, 12, 13, 14, 15, 0, 17, 18, 19, 0]

    again = _ArchiveMapdl().load_mesh(mesh.grid)

    np.testing.assert_array_equal(again.nnum, mesh.nnum)
    assert _cell_nodes(again) == _cell_nodes(mesh)


def test_load_mesh_keeps_omitted_midside_zero_in_degenerate_brick_slots():
    grid = _single_cell(CellType.QUADRATIC_TETRA, 10)
    grid.point_data["ansys_node_num"] = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, -1.0])

    mesh = _ArchiveMapdl().load_mesh(grid, etype="SOLID186")

    assert _cell_nodes(mesh) == [
        1,
        2,
        3,
        3,
        4,
        4,
        4,
        4,
        5,
        6,
        3,
        7,
        4,
        4,
        4,
        4,
        8,
        9,
        0,
        0,
    ]


def test_load_mesh_rejects_omitted_corner_nodes():
    grid = _single_cell(CellType.QUADRATIC_TETRA, 10)
    grid.point_data["ansys_node_num"] = np.array([-1, 2, 3, 4, 5, 6, 7, 8, 9, 10.0])

    with pytest.raises(ValueError, match="omitted midside"):
        _ArchiveMapdl().load_mesh(grid)


def test_load_mesh_writes_wide_ids():
    grid = _single_cell(CellType.HEXAHEDRON, 8)
    grid.point_data["ansys_node_num"] = np.arange(1_000_000_000, 1_000_000_008)
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(grid)

    assert "(3i11,6e21.13e3)" in mapdl.cdb
    np.testing.assert_array_equal(mesh.nnum, grid.point_data["ansys_node_num"])


def test_load_mesh_defaults_attributes_to_one_and_zero():
    mesh = _ArchiveMapdl().load_mesh(_two_hexes())

    np.testing.assert_array_equal(mesh.material_type, [1, 1])
    np.testing.assert_array_equal(mesh.elem_real_constant, [1, 1])
    np.testing.assert_array_equal(mesh.section, [1, 1])
    np.testing.assert_array_equal(mesh.element_coord_system(), [0, 0])


def test_load_mesh_reuses_grid_attributes_and_element_ids():
    grid = _two_hexes()
    grid.cell_data["ansys_elem_num"] = [20, 10]
    grid.cell_data["ansys_material_type"] = [5, 6]
    grid.cell_data["ansys_secnum"] = [2, 2]

    mesh = _ArchiveMapdl().load_mesh(grid)

    np.testing.assert_array_equal(mesh.enum, [10, 20])
    np.testing.assert_array_equal(mesh.material_type, [6, 5])
    np.testing.assert_array_equal(mesh.section, [2, 2])


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"on_conflict": "merge"}, "`on_conflict` must be"),
        ({"node_ids": [1] * 12}, "`node_ids` must contain 12 unique"),
        ({"elem_ids": [0, 1]}, "`elem_ids` must contain 2 unique"),
        ({"etype": {"foo": "SOLID185"}}, "Unknown cell type key 'foo'"),
    ],
)
def test_load_mesh_rejects_invalid_arguments(kwargs, match):
    mapdl = _ArchiveMapdl()

    with pytest.raises(ValueError, match=match):
        mapdl.load_mesh(_two_hexes(), **kwargs)
    assert mapdl.calls == []


def test_load_mesh_rejects_ids_above_32_bit_range():
    with pytest.raises(ValueError, match="must not exceed 2147483647"):
        _ArchiveMapdl().load_mesh(_two_hexes(), elem_ids=[1, 2**31])


def test_load_mesh_rejects_non_finite_coordinates():
    grid = _two_hexes()
    grid.points[0, 0] = np.nan

    with pytest.raises(ValueError, match="must be finite"):
        _ArchiveMapdl().load_mesh(grid)


def test_load_mesh_errors_when_mesh_already_exists():
    mapdl = _ArchiveMapdl(node_max=4)

    with pytest.raises(ValueError, match="on_conflict='replace'"):
        mapdl.load_mesh(_two_hexes())
    assert mapdl.calls == []


def test_load_mesh_replace_deletes_mesh_entities_and_mesh_components():
    mapdl = _ArchiveMapdl(
        node_max=8, elem_max=1, components={"OLDN": "NODE", "OLDE": "ELEM", "KPS": "KP"}
    )

    mesh = mapdl.load_mesh(_two_hexes(), on_conflict="replace")

    deleted = mapdl.calls[: mapdl.calls.index(("CDREAD", "DB"))]
    assert ("CMDELE", "OLDN") in deleted and ("CMDELE", "OLDE") in deleted
    assert ("CMDELE", "KPS") not in deleted
    assert deleted.index(("EDELE", "ALL")) < deleted.index(("NDELE", "ALL"))
    assert mapdl.components == {"KPS": "KP"}
    np.testing.assert_array_equal(mesh.nnum, np.arange(1, 13))


def test_load_mesh_append_offsets_node_element_and_element_type_ids():
    grid = _two_hexes()
    mapdl = _ArchiveMapdl(node_max=100, elem_max=50, etypes={1: 186})

    mesh = mapdl.load_mesh(grid, on_conflict="append")

    np.testing.assert_array_equal(mesh.nnum, np.arange(101, 113))
    np.testing.assert_array_equal(mesh.enum, [51, 52])
    np.testing.assert_array_equal(mesh.et_id, [2, 2])
    assert _cell_nodes(mesh) == [101, 102, 105, 104, 107, 108, 111, 110]


def test_load_mesh_writes_node_angles_and_cell_type_name_keys():
    grid = _two_hexes()
    grid.point_data["angles"] = np.tile([0.0, -30.0, 45.0], (grid.n_points, 1))

    mesh = _ArchiveMapdl().load_mesh(grid, etype={"VOXEL": "SOLID278"})

    np.testing.assert_array_equal(mesh.ekey, [[1, 278]])
    np.testing.assert_allclose(mesh.node_angles, grid.point_data["angles"])


def test_load_mesh_rejects_conflicting_stored_element_types():
    grid = _two_hexes()
    grid.cell_data["ansys_etype"] = [1, 1]
    grid.cell_data["ansys_elem_type_num"] = [185, 278]

    with pytest.raises(ValueError, match="maps one ET ID to several"):
        _ArchiveMapdl().load_mesh(grid)


def test_load_mesh_rejects_linear_copy_cells_too_small_for_element_type():
    grid = _single_cell(CellType.QUADRATIC_TETRA, 10).linear_copy()
    grid = pv.UnstructuredGrid([4, 0, 1, 2, 3], [CellType.QUADRATIC_TETRA], grid.points)

    with pytest.raises(ValueError, match="must have at least 10 points"):
        _ArchiveMapdl().load_mesh(grid)


def test_load_mesh_assigns_scalar_and_per_element_attributes():
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(
        _two_hexes(),
        mat=7,
        real=[2, 3],
        secnum=4,
        esys=np.array([0, 11]),
        keyopt={2: 3},
    )

    np.testing.assert_array_equal(mesh.material_type, [7, 7])
    np.testing.assert_array_equal(mesh.elem_real_constant, [2, 3])
    np.testing.assert_array_equal(mesh.section, [4, 4])
    np.testing.assert_array_equal(mesh.element_coord_system(), [0, 11])
    assert mesh.key_option == {1: [[2, 3]]}


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"mat": [1, 2, 3]}, "`mat` must be an integer or a sequence of 2"),
        ({"real": 0}, "`real` values must be greater than or equal to 1"),
        ({"esys": -1}, "`esys` values must be greater than or equal to 0"),
        ({"secnum": 1.5}, "`secnum` must be an integer"),
        ({"keyopt": {19: 1}}, "`keyopt` must map KEYOPT numbers"),
    ],
)
def test_load_mesh_rejects_invalid_element_attributes(kwargs, match):
    with pytest.raises(ValueError, match=match):
        _ArchiveMapdl().load_mesh(_two_hexes(), **kwargs)


def test_load_mesh_creates_embedded_and_explicit_mesh_components():
    grid = _two_hexes()
    grid.point_data["fixed"] = grid.points[:, 0] == 0
    grid.cell_data["Core"] = np.array([0, 1], np.uint8)
    grid.cell_data["vtkGhostType"] = np.zeros(2, np.uint8)
    grid.point_data["ansys_flag"] = np.ones(grid.n_points, bool)
    grid.point_data["empty"] = np.zeros(grid.n_points, bool)
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(
        grid,
        components={
            "inlet": [1, 2, 3, 5],
            "left": ("ELEMENT", [1]),
            "tip": ("NODES", grid.points[:, 0] == 2),
        },
    )

    nodes = {k: v.tolist() for k, v in mesh.node_components.items()}
    elems = {k: v.tolist() for k, v in mesh.element_components.items()}
    assert nodes == {
        "FIXED": [1, 4, 7, 10],
        "INLET": [1, 2, 3, 5],
        "TIP": [3, 6, 9, 12],
    }
    assert elems == {"CORE": [2], "LEFT": [1]}
    assert "CMBLOCK,INLET,NODE,3\n(8i10)\n         1        -3         5\n" in mapdl.cdb


def test_load_mesh_explicit_components_replace_embedded_ones_and_can_skip_embedded():
    grid = _two_hexes()
    grid.point_data["FIXED"] = np.ones(grid.n_points, bool)
    grid.cell_data["CORE"] = np.ones(2, bool)

    mesh = _ArchiveMapdl().load_mesh(
        grid, components={"fixed": [2]}, include_components=False
    )

    assert {k: v.tolist() for k, v in mesh.node_components.items()} == {"FIXED": [2]}
    assert mesh.element_components == {}


def test_load_mesh_sanitizes_component_names():
    mesh = _ArchiveMapdl().load_mesh(
        _two_hexes(),
        components={"bad-name": [1], "1st": [2], "x" * 40: [3]},
        sanitize_names=True,
    )

    assert sorted(mesh.node_components) == ["BAD_NAME", "C_1ST", "X" * 32]


@pytest.mark.parametrize(
    "components,sanitize,match",
    [
        ({"bad-name": [1]}, False, "Invalid Mesh Component name 'bad-name'"),
        ({"_hidden": [1]}, False, "Invalid Mesh Component name '_hidden'"),
        ({"x" * 33: [1]}, False, "Invalid Mesh Component name"),
        ({"a-b": [1], "a b": [2]}, True, "'a-b' and 'a b' both map to 'A_B'"),
        ({"both": [1], "BOTH": ("ELEM", [1])}, False, "used for both NODE and ELEM"),
        ({"miss": [99]}, False, r"references NODE IDs not in the mesh: \[99\]"),
        ({"kind": ("KP", [1])}, False, "type must be 'NODE' or 'ELEM'"),
    ],
)
def test_load_mesh_rejects_invalid_components(components, sanitize, match):
    mapdl = _ArchiveMapdl()

    with pytest.raises(ValueError, match=match):
        mapdl.load_mesh(_two_hexes(), components=components, sanitize_names=sanitize)
    assert mapdl.calls == []


def test_load_mesh_writes_multi_line_component_blocks():
    grid = pv.ImageData(dimensions=(10, 2, 2)).cast_to_unstructured_grid()
    every_other = list(range(1, grid.n_points + 1, 2))

    mesh = _ArchiveMapdl().load_mesh(grid, components={"ODD": every_other})

    assert mesh.node_components["ODD"].tolist() == every_other


def _hexes_with_boundary_quad():
    hexes = _two_hexes()
    grid = pv.UnstructuredGrid(
        np.hstack([hexes.cells, [4, 0, 3, 9, 6]]),
        np.hstack([hexes.celltypes, [CellType.QUAD]]),
        np.array(hexes.points),
    )
    grid.cell_data["FIXED"] = np.array([False, False, True])
    grid.cell_data["CORE"] = np.array([True, False, False])
    return grid


def test_load_mesh_converts_boundary_cell_groups_into_node_components():
    grid = _hexes_with_boundary_quad()
    grid.point_data["tip"] = grid.points[:, 0] == 2

    mesh = _ArchiveMapdl().load_mesh(grid, mat=[5, 6, 7], elem_ids=[10, 20, 30])

    np.testing.assert_array_equal(mesh.ekey, [[1, 185]])
    np.testing.assert_array_equal(mesh.enum, [10, 20])
    np.testing.assert_array_equal(mesh.material_type, [5, 6])
    np.testing.assert_array_equal(mesh.nnum, np.arange(1, 13))
    assert {k: v.tolist() for k, v in mesh.node_components.items()} == {
        "FIXED": [1, 4, 7, 10],
        "TIP": [3, 6, 9, 12],
    }
    assert {k: v.tolist() for k, v in mesh.element_components.items()} == {"CORE": [10]}


def test_load_mesh_keeps_boundary_elements_on_request():
    mesh = _ArchiveMapdl().load_mesh(
        _hexes_with_boundary_quad(), keep_boundary_elements=True, mat=[5, 6, 7]
    )

    assert sorted(map(tuple, mesh.ekey.tolist())) == [(1, 185), (2, 181)]
    assert dict(zip(mesh.enum.tolist(), mesh.material_type.tolist())) == {
        1: 5,
        2: 6,
        3: 7,
    }
    assert mesh.element_components["FIXED"].tolist() == [3]


def test_load_mesh_keeps_boundary_cell_types_mapped_in_etype():
    mesh = _ArchiveMapdl().load_mesh(
        _hexes_with_boundary_quad(), etype={"quad": "SURF154"}
    )

    assert dict(zip(mesh.enum.tolist(), mesh.et_id.tolist())) == {1: 1, 2: 1, 3: 2}
    assert sorted(map(tuple, mesh.ekey.tolist())) == [(1, 185), (2, 154)]
    assert mesh.element_components["FIXED"].tolist() == [3]


def test_load_mesh_rejects_groups_spanning_kept_and_boundary_cells():
    grid = _hexes_with_boundary_quad()
    grid.cell_data["MIXED"] = np.array([True, False, True])

    with pytest.raises(ValueError, match="'MIXED' contains both"):
        _ArchiveMapdl().load_mesh(grid)
    assert _ArchiveMapdl().load_mesh(grid, include_components=False).n_elem == 2


def test_load_mesh_keeps_mixed_dimensions_carried_by_element_type_metadata():
    grid = _hexes_with_boundary_quad()
    grid.cell_data["ansys_etype"] = [1, 1, 2]
    grid.cell_data["ansys_elem_type_num"] = [185, 185, 181]

    mesh = _ArchiveMapdl().load_mesh(grid)

    assert mesh.n_elem == 3
    assert mesh.element_components["FIXED"].tolist() == [3]


def test_load_mesh_applies_keyopt_and_components_when_appending():
    grid = _two_hexes()
    grid.point_data["fixed"] = grid.points[:, 0] == 0
    mapdl = _ArchiveMapdl(node_max=100, elem_max=50, etypes={10: 185})

    mesh = mapdl.load_mesh(
        grid,
        etype=10,
        keyopt={3: 1},
        components={"CORE": ("ELEM", [2])},
        on_conflict="append",
    )

    assert "KEYOPT,10,3,1\n" in mapdl.cdb
    assert mesh.key_option == {10: [[3, 1]]}
    assert mesh.node_components["FIXED"].tolist() == [101, 104, 107, 110]
    assert mesh.element_components["CORE"].tolist() == [52]


def test_load_mesh_compresses_components_without_reader_helper(monkeypatch):
    from ansys.mapdl.core.mesh import bridge

    monkeypatch.setattr(bridge, "_archive", object())
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(_two_hexes(), components={"RUN": [1, 2, 3, 5]})

    assert mesh.node_components["RUN"].tolist() == [1, 2, 3, 5]
    assert "CMBLOCK,RUN,NODE,3\n(8i10)\n         1        -3         5\n" in mapdl.cdb


class _MeshioMesh:
    """Duck-typed ``meshio.Mesh``."""

    def __init__(self, points, cells, **attributes):
        self.points = np.asarray(points, float)
        self.cells = [
            SimpleNamespace(type=kind, data=np.asarray(data)) for kind, data in cells
        ]
        self.point_data = {}
        self.cell_data = {}
        self.field_data = {}
        self.point_sets = {}
        self.cell_sets = {}
        self.__dict__.update(attributes)

    def cell_sets_to_data(self):
        raise AssertionError("load_mesh must not move cell sets into cell data")


def _gmsh_tet_mesh():
    return _MeshioMesh(
        np.random.default_rng(0).random((7, 3)),
        [
            ("tetra", [[0, 1, 2, 3]]),
            ("pyramid", [[1, 2, 3, 4, 5]]),
            ("triangle", [[0, 1, 2]]),
            ("line", [[5, 6]]),
        ],
        cell_data={"gmsh:physical": [np.array([1]), [1], [1], [2]]},
        field_data={
            "VOLUME": np.array([1, 3]),
            "FIXED": np.array([1, 2]),
            "EDGE": np.array([2, 1]),
        },
    )


def test_load_mesh_converts_gmsh_boundary_physical_groups_into_node_components():
    mesh = _gmsh_tet_mesh()
    before = copy.deepcopy(mesh.__dict__)

    loaded = _ArchiveMapdl().load_mesh(mesh)

    np.testing.assert_array_equal(loaded.nnum, np.arange(1, 8))
    np.testing.assert_allclose(loaded.nodes, mesh.points, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(loaded.ekey, [[1, 185]])
    assert loaded.grid.celltypes.tolist() == [CellType.TETRA, CellType.PYRAMID]
    assert {k: v.tolist() for k, v in loaded.node_components.items()} == {
        "FIXED": [1, 2, 3],
        "EDGE": [6, 7],
    }
    assert {k: v.tolist() for k, v in loaded.element_components.items()} == {
        "VOLUME": [1, 2]
    }
    assert mesh.__dict__.keys() == before.keys()
    assert mesh.cell_data.keys() == before["cell_data"].keys()
    assert mesh.cell_sets == before["cell_sets"]


def test_load_mesh_keeps_gmsh_boundary_elements_on_request():
    loaded = _ArchiveMapdl().load_mesh(_gmsh_tet_mesh(), keep_boundary_elements=True)

    assert sorted(map(tuple, loaded.ekey.tolist())) == [(1, 185), (2, 181), (3, 188)]
    assert {k: v.tolist() for k, v in loaded.element_components.items()} == {
        "VOLUME": [1, 2],
        "FIXED": [3],
        "EDGE": [4],
    }


def test_load_mesh_ignores_meshio_internal_sets():
    mesh = _gmsh_tet_mesh()
    every_block = [np.array([0])] * 4
    mesh.point_sets = {"gmsh:dim_tags": np.array([0])}
    mesh.cell_sets = {
        "gmsh:bounding_entities": every_block,
        "CORE": [np.array([0]), np.array([], int), None, None],
    }

    loaded = _ArchiveMapdl().load_mesh(mesh)

    assert loaded.node_components.keys() == {"FIXED", "EDGE"}
    assert {k: v.tolist() for k, v in loaded.element_components.items()} == {
        "VOLUME": [1, 2],
        "CORE": [1],
    }


def test_load_mesh_reads_meshio_sets_on_2d_points():
    mesh = _MeshioMesh(
        [[0, 0], [1, 0], [2, 0], [0, 1], [1, 1], [2, 1]],
        [
            ("quad", [[0, 1, 4, 3]]),
            ("triangle", [[1, 2, 5]]),
            ("quad", [[1, 2, 5, 4]]),
        ],
        point_sets={"origin": np.array([0])},
        cell_sets={
            "left": [np.array([0]), np.array([], int), np.array([], int)],
            "right": {"quad": np.array([1]), "triangle": np.array([0])},
        },
    )

    loaded = _ArchiveMapdl().load_mesh(
        mesh, etype="PLANE182", node_ids=range(10, 16), elem_ids=[7, 8, 9]
    )

    np.testing.assert_array_equal(loaded.ekey, [[1, 182]])
    np.testing.assert_array_equal(loaded.nnum, np.arange(10, 16))
    np.testing.assert_allclose(loaded.nodes[:, :2], mesh.points, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(loaded.nodes[:, 2], 0)
    assert loaded.node_components["ORIGIN"].tolist() == [10]
    assert {k: v.tolist() for k, v in loaded.element_components.items()} == {
        "LEFT": [7],
        "RIGHT": [8, 9],
    }


def test_load_mesh_rejects_unsupported_meshio_cell_types():
    mesh = _MeshioMesh(np.zeros((5, 3)), [("polygon", [[0, 1, 2, 3, 4]])])

    with pytest.raises(ValueError, match="Unsupported meshio cell type 'polygon'"):
        _ArchiveMapdl().load_mesh(mesh)


def test_load_mesh_reads_raw_2d_nodes_and_uniform_elements():
    nodes = [[0, 0], [1, 0], [2, 0], [0, 1], [1, 1], [2, 1]]
    elements = np.array([[0, 1, 4, 3], [1, 2, 5, 4]])

    mesh = _ArchiveMapdl().load_mesh(
        (nodes, elements),
        etype="PLANE182",
        node_ids=[10, 20, 30, 40, 50, 60],
        elem_ids=[5, 3],
        components={"BOTTOM": [10, 20, 30]},
    )

    np.testing.assert_array_equal(mesh.ekey, [[1, 182]])
    assert mesh.grid.celltypes.tolist() == [CellType.QUAD, CellType.QUAD]
    np.testing.assert_array_equal(mesh.nnum, [10, 20, 30, 40, 50, 60])
    np.testing.assert_allclose(mesh.nodes[:, :2], nodes, rtol=0, atol=0)
    np.testing.assert_array_equal(mesh.nodes[:, 2], 0)
    np.testing.assert_array_equal(mesh.enum, [3, 5])
    assert _cell_nodes(mesh, 0) == [20, 30, 60, 50]
    assert mesh.node_components["BOTTOM"].tolist() == [10, 20, 30]


def test_load_mesh_infers_unambiguous_raw_element_shapes():
    nodes = np.random.default_rng(0).random((30, 3))
    elements = [np.arange(10), np.arange(10, 30)]

    mesh = _ArchiveMapdl().load_mesh((nodes, elements))

    assert sorted(map(tuple, mesh.ekey.tolist())) == [(1, 187), (2, 186)]
    assert mesh.grid.celltypes.tolist() == [
        CellType.QUADRATIC_TETRA,
        CellType.QUADRATIC_HEXAHEDRON,
    ]


@pytest.mark.parametrize(
    "n_nodes,etype,celltype",
    [
        (3, "BEAM189", CellType.QUADRATIC_EDGE),
        (3, "SHELL181", CellType.TRIANGLE),
        (4, "SHELL181", CellType.QUAD),
        (4, "SOLID185", CellType.TETRA),
        (6, "SHELL281", CellType.QUADRATIC_TRIANGLE),
        (6, "SOLID185", CellType.WEDGE),
        (8, "SHELL281", CellType.QUADRATIC_QUAD),
        (8, "SOLID185", CellType.HEXAHEDRON),
        (4, {"tetra": "SOLID185"}, CellType.TETRA),
    ],
)
def test_load_mesh_resolves_ambiguous_raw_shapes_from_etype(n_nodes, etype, celltype):
    nodes = np.random.default_rng(0).random((n_nodes, 3))

    mesh = _ArchiveMapdl().load_mesh((nodes, [np.arange(n_nodes)]), etype=etype)

    assert mesh.grid.celltypes.tolist() == [celltype]


@pytest.mark.parametrize(
    "nodes,elements,kwargs,match",
    [
        (np.zeros((4, 3)), [[0, 1, 2, 3]], {}, "4-node elements are ambiguous"),
        (np.zeros((8, 3)), [range(8)], {}, "8-node elements are ambiguous"),
        (np.zeros((4, 3)), [[0, 1, 2, 4]], {"etype": "SOLID185"}, "outside"),
        (np.zeros((4, 3)), [[0, 1, -1, 2]], {"etype": "SOLID185"}, "outside"),
        (np.zeros((4, 3)), [[0, 1, 1, 2]], {"etype": "SOLID185"}, "repeats"),
        (np.zeros((4, 3)), [[0, 1], []], {}, "non-empty"),
        (np.zeros((4, 3)), [[0, 1.5]], {}, "integer"),
        (np.zeros((4, 3)), [], {}, "at least one element"),
        (np.zeros((7, 3)), [range(7)], {}, "7-node elements"),
        (np.zeros((4, 3)), [[0, 1, 2]], {"etype": "SOLID185"}, "3-node elements"),
        (np.zeros((4, 4)), [[0, 1]], {}, r"shape \(N, 2\) or \(N, 3\)"),
        (np.zeros((2, 3)), [[0, 1]], {"node_ids": [1, 1]}, "`node_ids` must"),
        (np.zeros((2, 3)), [[0, 1]], {"node_ids": [0, 1]}, "`node_ids` must"),
        (np.zeros((2, 3)), [[0, 1]], {"node_ids": [1, 2, 3]}, "`node_ids` must"),
        (np.zeros((2, 3)), [[0, 1]], {"elem_ids": [1, 2]}, "`elem_ids` must"),
    ],
)
def test_load_mesh_rejects_invalid_raw_arrays(nodes, elements, kwargs, match):
    mapdl = _ArchiveMapdl()

    with pytest.raises(ValueError, match=match):
        mapdl.load_mesh((nodes, elements), **kwargs)
    assert mapdl.calls == []


_CDWRITE_26_1 = Path(__file__).parent / "test_files" / "mesh_bridge_cdwrite_26_1.cdb"


@pytest.mark.parametrize(
    "name,dataset",
    [
        ("mesh.vtu", _two_hexes),
        ("mesh.vtk", _two_hexes),
        ("mesh.vtp", lambda: pv.Plane(i_resolution=2, j_resolution=1)),
    ],
)
def test_load_mesh_reads_vtk_files(tmp_path, name, dataset):
    grid = dataset()
    grid.point_data["fixed"] = grid.points[:, 0] == grid.points[:, 0].min()
    grid.save(tmp_path / name)

    mesh = _ArchiveMapdl().load_mesh(str(tmp_path / name))

    assert mesh.n_elem == grid.n_cells
    np.testing.assert_allclose(mesh.nodes, grid.points, rtol=0, atol=1e-6)
    np.testing.assert_array_equal(
        mesh.node_components["FIXED"], np.flatnonzero(grid["fixed"]) + 1
    )


def test_load_mesh_reads_mapdl_cdwrite_file_with_etblock():
    mesh = _ArchiveMapdl().load_mesh(_CDWRITE_26_1)

    np.testing.assert_array_equal(mesh.ekey, [[1, 186], [3, 181]])
    assert mesh.key_option == {1: [[2, 1]], 3: [[3, 2], [8, 2]]}
    assert dict(zip(mesh.enum.tolist(), mesh.et_id.tolist())) == {1: 1, 2: 1, 3: 3}
    np.testing.assert_array_equal(mesh.nnum, np.arange(1, 33))
    np.testing.assert_array_equal(mesh.section, [1, 1, 1])
    assert mesh.node_components["FIXED"].tolist() == [1, 2, 3, 14, 21, 25, 27, 31]
    assert mesh.element_components["SKIN"].tolist() == [3]


def test_load_mesh_appends_mapdl_cdwrite_file_above_existing_ids():
    mapdl = _ArchiveMapdl(node_max=100, elem_max=10, etypes={1: 185})

    mesh = mapdl.load_mesh(_CDWRITE_26_1, on_conflict="append", mat=4)

    assert "ETBLOCK" not in mapdl.cdb and "NUMOFF" not in mapdl.cdb
    np.testing.assert_array_equal(mesh.ekey, [[1, 185], [2, 186], [4, 181]])
    assert mesh.key_option == {2: [[2, 1]], 4: [[3, 2], [8, 2]]}
    np.testing.assert_array_equal(mesh.nnum, np.arange(101, 133))
    np.testing.assert_array_equal(np.sort(mesh.enum), [11, 12, 13])
    np.testing.assert_array_equal(mesh.material_type, [4, 4, 4])
    assert mesh.element_components["SKIN"].tolist() == [13]


_CONTACT_CDB = Path(__file__).parent / "test_files" / "mesh_bridge_contact.cdb"


def test_load_mesh_reads_mesh_blocks_of_cdb_with_unsupported_element_types():
    mapdl = _ArchiveMapdl()

    mesh = mapdl.load_mesh(_CONTACT_CDB)

    assert mapdl.cdb.startswith("/PREP7\nET,1,185\nET,2,174\nET,3,170\nNBLOCK")
    for skipped in ("*IF", "NUMOFF", "_CDRDOFF", "*SET", "*ENDIF"):
        assert skipped not in mapdl.cdb
    assert not any(call[0] == "RUN" for call in mapdl.calls)
    np.testing.assert_array_equal(mesh.ekey, [[1, 185], [2, 174], [3, 170]])
    np.testing.assert_array_equal(mesh.enum, [1, 2, 3])
    assert mesh.element_components["TOP"].tolist() == [1]


def test_load_mesh_skips_cdb_components_on_request():
    mesh = _ArchiveMapdl().load_mesh(_CONTACT_CDB, include_components=False)

    assert mesh.element_components == {}
    assert mesh.n_elem == 3


@pytest.mark.parametrize("kwargs", [{"mat": 2}, {"on_conflict": "append"}])
def test_load_mesh_rejects_unsupported_cdb_element_types_when_rewriting(kwargs):
    mapdl = _ArchiveMapdl()

    with pytest.raises(ValueError, match="Unsupported element type 170"):
        mapdl.load_mesh(_CONTACT_CDB, **kwargs)
    assert mapdl.calls == []


def test_load_mesh_reads_mesh_archive_inp_file(tmp_path):
    source = _ArchiveMapdl()
    source.load_mesh(_two_hexes(), components={"CORE": ("ELEM", [2])}, esys=11)
    path = tmp_path / "mesh.inp"
    path.write_text(source.cdb)

    mesh = _ArchiveMapdl().load_mesh(path, real=3)

    np.testing.assert_array_equal(mesh.ekey, [[1, 185]])
    np.testing.assert_array_equal(mesh.elem_real_constant, [3, 3])
    np.testing.assert_array_equal(mesh.element_coord_system(), [11, 11])
    assert mesh.element_components["CORE"].tolist() == [2]
    assert _cell_nodes(mesh) == _cell_nodes(source.archive)


def test_load_mesh_rejects_missing_files(tmp_path):
    mapdl = _ArchiveMapdl()

    with pytest.raises(FileNotFoundError, match="missing.cdb"):
        mapdl.load_mesh(tmp_path / "missing.cdb")
    assert mapdl.calls == []


def test_load_mesh_reads_other_formats_with_meshio(tmp_path, monkeypatch):
    path = tmp_path / "mesh.msh"
    path.touch()
    read = []
    fake_meshio = SimpleNamespace(read=lambda p: read.append(p) or _gmsh_tet_mesh())
    monkeypatch.setitem(sys.modules, "meshio", fake_meshio)

    mesh = _ArchiveMapdl().load_mesh(path)

    assert read == [path]
    assert mesh.element_components["VOLUME"].tolist() == [1, 2]


def test_load_mesh_requires_meshio_for_other_formats(tmp_path, monkeypatch):
    path = tmp_path / "mesh.msh"
    path.touch()
    monkeypatch.setitem(sys.modules, "meshio", None)

    with pytest.raises(
        ImportError, match="Reading '.msh' meshes requires the optional"
    ):
        _ArchiveMapdl().load_mesh(path)


def test_load_mesh_rejects_meshio_mesh_without_cells():
    with pytest.raises(ValueError, match="has no cells"):
        _ArchiveMapdl().load_mesh(_MeshioMesh(np.zeros((1, 3)), []))


def test_load_mesh_rejects_raw_elements_with_nested_rows():
    with pytest.raises(ValueError, match="2D array or a sequence of 1D"):
        _ArchiveMapdl().load_mesh((np.zeros((4, 3)), [[[0, 1]]]))
