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

"""Benchmark ``load_mesh`` input conversion: raw arrays, ``meshio`` meshes, and ``.cdb`` files.

Run with ``python tests/benchmarks/bench_formats.py [n_cells ...]``.
"""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from _mesh_bench import tet10, timed
import numpy as np

from ansys.mapdl.core.mesh.bridge import (
    _as_grid,
    _mesh_data_from_grid,
    _write_mesh_archive,
)


def run(n: int) -> None:
    grid = tet10(n)
    elements = grid.cell_connectivity.reshape(-1, 10)
    print(f"--- tet10: {grid.n_cells} cells, {grid.n_points} points")
    timed(
        "_as_grid((nodes, uniform 2D elements))",
        lambda: _as_grid((grid.points, elements), None, {}, True),
    )
    timed(
        "_as_grid((nodes, list of 1D elements))",
        lambda: _as_grid((grid.points, list(elements)), None, {}, True),
    )
    blocks = np.array_split(elements, 100)
    mesh = SimpleNamespace(
        points=grid.points,
        cells=[SimpleNamespace(type="tetra10", data=block) for block in blocks],
        point_sets={"FIXED": np.flatnonzero(grid.points[:, 2] == 0)},
        cell_sets={"HALF": [np.arange(len(b) // 2) for b in blocks]},
        cell_data={},
        field_data={},
    )
    timed("_as_grid(meshio.Mesh, 100 blocks)", lambda: _as_grid(mesh, None, {}, True))
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "mesh.cdb"
        _write_mesh_archive(_mesh_data_from_grid(grid), path)
        print(f"{'cdb size':<44} {path.stat().st_size / 2**20:8.1f} MiB")
        timed(
            "_as_grid('.cdb') (filter + Archive)",
            lambda: _as_grid(path, None, {}, True),
        )
        target = Path(tmpdir) / "filtered.cdb"
        timed(
            "_as_grid('.cdb', direct passthrough)",
            lambda: _as_grid(
                path, None, {}, True, passthrough=target, direct_passthrough=True
            ),
        )


if __name__ == "__main__":
    for size in [int(arg) for arg in sys.argv[1:]] or [250_000]:
        run(size)
