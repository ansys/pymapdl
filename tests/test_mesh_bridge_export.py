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

"""Tests of ``Mapdl.export_mesh`` and ``MeshGrpc.export``."""

from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import has_dependency, requires

if not (has_dependency("pyvista") and has_dependency("ansys-mapdl-reader")):
    pytest.skip(
        allow_module_level=True,
        reason="Skipping because 'pyvista' or 'ansys-mapdl-reader' is not installed",
    )

from ansys.mapdl.reader import Archive
import pyvista as pv

from ansys.mapdl.core.mesh._formats import _filter_cdb, _ids_mask
from ansys.mapdl.core.mesh.mesh import _expand_etblock
from test_mesh_bridge_grid import (
    CDWRITE_26_1,
    HEX_CORNERS,
    HEX_EDGES,
    _component_mapdl,
    _FakeMapdl,
    _quadratic_points,
    _two_tet_mapdl,
)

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


def _read(path):
    archive_path = Path(f"{path}.archive.cdb")
    shutil.copy(path, archive_path)
    _expand_etblock(archive_path)
    return Archive(archive_path, force_linear=False)


def test_filter_cdb_keeps_mapdl_2026_r1_mesh_blocks_only(tmp_path):
    target = tmp_path / "mesh.cdb"

    _filter_cdb(CDWRITE_26_1, target, components=True)

    text = target.read_text()
    assert text.startswith("/PREP7\nETBLOCK,")
    for dropped in ("NUMOFF", "*SET", "DOF,", "TYPE,", "/GO", "FINISH", "ERESX"):
        assert dropped not in text
    archive = _read(target)
    np.testing.assert_array_equal(archive.ekey, [[1, 186], [3, 181]])
    np.testing.assert_array_equal(archive.nnum, np.arange(1, 33))
    np.testing.assert_array_equal(archive.enum, [1, 2, 3])
    assert archive.node_components["FIXED"].tolist() == [1, 2, 3, 14, 21, 25, 27, 31]
    assert archive.element_components["SKIN"].tolist() == [3]


def test_filter_cdb_drops_components_on_request(tmp_path):
    target = tmp_path / "mesh.cdb"

    _filter_cdb(CDWRITE_26_1, target, components=False)

    assert "CMBLOCK" not in target.read_text()
    assert _read(target).enum.tolist() == [1, 2, 3]


def test_filter_cdb_keeps_only_visible_node_and_element_components(tmp_path):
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
            b"CMBLOCK,%s,%s,       1\n(8i10)\n         1\n" % (n.encode(), k.encode())
            for n, k in blocks
        )
    )

    _filter_cdb(source, target, components=True)

    assert target.read_bytes() == (
        b"/PREP7\n"
        b"CMBLOCK,FIXED,NODE,       1\n(8i10)\n         1\n"
        b"CMBLOCK,SKIN,ELEM,       1\n(8i10)\n         1\n"
    )


def test_filter_cdb_reads_lowercase_workbench_blocks(tmp_path):
    source, target = tmp_path / "wb.cdb", tmp_path / "mesh.cdb"
    source.write_bytes(_WORKBENCH_CDB)

    _filter_cdb(source, target, components=True)

    text = target.read_text()
    assert "/wb" not in text and "d,1" not in text and "/gst" not in text
    assert "keyopt,1,2,3\n" in text and text.endswith("         1         2\n")
    archive = _read(target)
    np.testing.assert_array_equal(archive.nnum, [1, 2, 3, 4])
    assert archive.key_option == {1: [[2, 3]]}
    assert archive.node_components["FIXED"].tolist() == [1, 2]


def test_filter_cdb_reads_headerless_indented_blocks(tmp_path):
    source, target = tmp_path / "bare.cdb", tmp_path / "mesh.cdb"
    source.write_bytes(b"et,1,185\n  keyopt,1,2,3\n  /com\n")

    _filter_cdb(source, target, components=True)

    assert target.read_bytes() == b"/PREP7\net,1,185\n  keyopt,1,2,3\n"


def test_filter_cdb_rejects_unterminated_blocks(tmp_path):
    source = tmp_path / "bad.cdb"
    source.write_bytes(b"/PREP7\nEBLOCK,19,SOLID,1,1\n(19i9)\n        1\n")

    with pytest.raises(ValueError, match="Unterminated EBLOCK block"):
        _filter_cdb(source, tmp_path / "mesh.cdb", components=True)


@pytest.mark.parametrize("n_midside", [0, 1, 3])
def test_ids_mask_ignores_appended_midside_points(n_midside):
    # Grids repaired by ``fix_missing_midside`` end with ``-1`` node numbers.
    base = list(range(1, 36)) + [n for n in range(41, 61) if n not in (49, 50)]
    ids = np.array(base + list(range(61, 71)) + [81, 82, 83] + [-1] * n_midside)

    mask = _ids_mask(ids, np.array([81, 82, 83]))

    assert ids[mask].tolist() == [81, 82, 83]


def test_ids_mask_without_real_ids():
    assert not _ids_mask(np.array([-1, -1]), np.array([1])).any()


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


def test_export_cdb_writes_whole_model_with_native_cdwrite(tmp_path):
    mapdl = _cdb_mapdl(tmp_path)

    path = mapdl.export_mesh(tmp_path / "out" / ".." / "model.CDB")

    assert path == (tmp_path / "model.CDB").resolve()
    [(option, nodes, elems)] = mapdl.cdwrites
    assert option == "DB"
    assert nodes == list(range(1, 21)) and elems == [1, 2]
    assert list(mapdl.server_dir.iterdir()) == []
    assert "NUMOFF" not in path.read_text()
    assert _read(path).node_components["FIXED"].size == 8
    assert sorted(mapdl.nsel_ids) == [11] and sorted(mapdl.esel_ids) == [2]


def test_export_cdb_selected_only_keeps_active_selection(tmp_path):
    mapdl = _cdb_mapdl(tmp_path)
    mapdl.nsle("S")

    mapdl.export_mesh(tmp_path / "model.cdb", selected_only=True)

    [(_, nodes, elems)] = mapdl.cdwrites
    assert nodes == list(range(11, 21)) and elems == [2]


def test_export_selected_only_rejects_elements_using_unselected_nodes(tmp_path):
    mapdl = _cdb_mapdl(tmp_path)

    with pytest.raises(ValueError, match="use unselected nodes"):
        mapdl.export_mesh(tmp_path / "model.cdb", selected_only=True)
    assert mapdl.cdwrites == [] and sorted(mapdl.nsel_ids) == [11]


def test_export_cdb_rejects_force_linear(tmp_path):
    with pytest.raises(ValueError, match="`force_linear=True` is not supported"):
        _cdb_mapdl(tmp_path).export_mesh(tmp_path / "model.cdb", force_linear=True)


def test_export_cdb_copies_from_local_console_directory(tmp_path, monkeypatch):
    mapdl = _cdb_mapdl(tmp_path)
    mapdl._mode = "console"
    monkeypatch.setattr(type(mapdl), "directory", mapdl.server_dir, raising=False)

    path = mapdl.export_mesh(tmp_path / "model.cdb", include_components=False)

    assert "CMBLOCK" not in path.read_text()
    assert list(mapdl.server_dir.iterdir()) == []


def test_export_vtu_writes_whole_model_with_components(tmp_path):
    mapdl = _component_mapdl()

    grid = pv.read(mapdl.export_mesh(tmp_path / "model.vtu"))

    assert grid.cell_data["ansys_elem_num"].tolist() == [1, 2]
    assert grid.celltypes.tolist() == [pv.CellType.QUADRATIC_TETRA] * 2
    assert np.flatnonzero(grid.point_data["LEFT"]).tolist() == [0, 1, 2]
    assert grid.cell_data["SECOND"].tolist() == [0, 1]


def test_export_legacy_vtk_as_ascii(tmp_path):
    path = _component_mapdl().export_mesh(tmp_path / "model.vtk", binary=False)

    assert b"ASCII" in path.read_bytes()[:200]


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


def test_export_other_formats_with_meshio(tmp_path, monkeypatch):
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
    data = {key: [v.tolist() for v in values] for key, values in mesh.cell_data.items()}
    assert data["ansys_elem_num"] == [[1], [5]]
    assert data["ansys_secnum"] == [[4], [7]]
    assert data["ansys_elem_type_num"] == [[186], [189]]


def test_export_meshio_force_linear_writes_corner_nodes_only(tmp_path, monkeypatch):
    written = _fake_meshio(monkeypatch)

    _two_tet_mapdl().export_mesh(tmp_path / "model.med", force_linear=True)

    [(_, mesh)] = written
    [(kind, cells)] = mesh.cells
    assert kind == "tetra" and cells.shape == (2, 4)
    assert cells[1].tolist() == [10, 11, 12, 13]


def test_export_other_formats_requires_meshio(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "meshio", None)

    with pytest.raises(
        ImportError, match="Exporting '.xdmf' meshes requires the optional 'meshio'"
    ):
        _component_mapdl().export_mesh(tmp_path / "model.XDMF")


@pytest.mark.parametrize("name", ["model.cdb", "model.vtu", "model.msh"])
def test_export_rejects_empty_mesh(tmp_path, monkeypatch, name):
    _fake_meshio(monkeypatch)
    mapdl = _CdbMapdl(tmp_path)

    with pytest.raises(ValueError, match="The mesh is empty"):
        mapdl.export_mesh(tmp_path / name)
    assert not (tmp_path / name).exists() and mapdl.cdwrites == []


def test_export_skips_components_on_request(tmp_path):
    grid = pv.read(
        _component_mapdl().export_mesh(tmp_path / "model.vtu", include_components=False)
    )

    assert "LEFT" not in grid.point_data and "SECOND" not in grid.cell_data


def test_mesh_export_delegates_to_export_mesh(tmp_path):
    mapdl = _component_mapdl()
    calls = []
    mapdl.export_mesh = lambda *args, **kwargs: calls.append((args, kwargs)) or "out"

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
def test_live_export_cdb_includes_unselected_components(mapdl, cleared, tmp_path):
    _live_model(mapdl)
    n_node, n_elem = mapdl.mesh.n_node, mapdl.mesh.n_elem
    nfix = sorted(mapdl.components["NFIX"].items)
    mapdl.cmsel("U", "NFIX")
    mapdl.esel("S", "ELEM", "", 1)

    archive = _read(mapdl.export_mesh(tmp_path / "model.cdb"))

    assert archive.n_node == n_node and archive.n_elem == n_elem
    assert archive.node_components["NFIX"].tolist() == nfix
    assert archive.element_components["EONE"].tolist() == [1]
    assert mapdl.mesh.enum.tolist() == [1]
    assert "NFIX" not in mapdl.components


@requires("grpc")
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
def test_live_to_pyvista_includes_unselected_component(mapdl, cleared):
    _live_model(mapdl)
    nfix = sorted(mapdl.components["NFIX"].items)
    mapdl.cmsel("U", "NFIX")

    grid = mapdl.mesh.to_pyvista()

    assert grid.point_data["ansys_node_num"][grid.point_data["NFIX"]].tolist() == nfix
    assert "NFIX" not in mapdl.components
