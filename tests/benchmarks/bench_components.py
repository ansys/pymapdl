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

"""Benchmark ``load_mesh`` Mesh Components and boundary groups.

Run with ``python tests/benchmarks/bench_components.py [n_cells ...]``.
"""

from pathlib import Path
import sys
import tempfile

from _mesh_bench import fragmented_components, hex8, timed
import numpy as np
import pyvista as pv

from ansys.mapdl.core.mesh.bridge import _mesh_data_from_grid, _write_mesh_archive


def _with_boundary_quads(grid: pv.UnstructuredGrid) -> pv.UnstructuredGrid:
    """Return ``grid`` plus one boundary quad per hexahedron bottom face on ``z == 0``."""
    hexes = grid.cells_dict[pv.CellType.HEXAHEDRON]
    bottom = hexes[np.all(grid.points[hexes[:, :4], 2] == 0, axis=1), :4]
    cells = np.hstack(
        [grid.cells, np.column_stack([np.full(len(bottom), 4), bottom]).ravel()]
    )
    celltypes = np.hstack(
        [grid.celltypes, np.full(len(bottom), pv.CellType.QUAD, np.uint8)]
    )
    out = pv.UnstructuredGrid(cells, celltypes, np.array(grid.points))
    out.cell_data["FIXED"] = np.arange(out.n_cells) >= grid.n_cells
    return out


def run(n: int) -> None:
    grid = hex8(n)
    comps = fragmented_components(20, grid.n_points // 10, grid.n_points)
    print(f"--- hex8: {grid.n_cells} cells, {grid.n_points} points")
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "mesh.cdb"
        data = timed(
            "_mesh_data_from_grid (20 scattered NODE comps)",
            lambda: _mesh_data_from_grid(grid, components=comps),
        )
        timed(
            "_write_mesh_archive (20 CMBLOCKs)", lambda: _write_mesh_archive(data, path)
        )
        print(f"{'cdb size':<44} {path.stat().st_size / 2**20:8.1f} MiB")

        mixed = _with_boundary_quads(grid)
        print(f"--- + {mixed.n_cells - grid.n_cells} boundary quads in a FIXED group")
        data = timed(
            "_mesh_data_from_grid (boundary -> NODE comp)",
            lambda: _mesh_data_from_grid(mixed, mat=np.ones(mixed.n_cells, int)),
        )
        print(
            f"{'':<44} -> {data.elem_ids.size} elements, FIXED {data.components['FIXED'][1].size} nodes"
        )
        timed("_write_mesh_archive", lambda: _write_mesh_archive(data, path))


if __name__ == "__main__":
    for size in [int(arg) for arg in sys.argv[1:]] or [250_000]:
        run(size)
