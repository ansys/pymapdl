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

"""Benchmark the ``mapdl.mesh.grid`` path: ``ETBLOCK`` expansion and quadratic parsing.

Run with ``python tests/benchmarks/bench_grid.py [n_cells ...]``.
"""

from pathlib import Path
import sys
import tempfile

from _mesh_bench import hex8, measure, tet10, timed
from ansys.mapdl.reader import Archive, save_as_archive

from ansys.mapdl.core.mesh.mesh import _expand_etblock, _parse_vtk

ETBLOCK_HEADER = (
    b"/PREP7\nETBLOCK,1,1\n(2i9,19a9)\n%9d%9d" + b"%9d" % 0 * 19 + b"\n%9d\n"
)


def _cdb_with_etblock(grid, number: int, path: Path) -> None:
    """Write ``grid`` as a ``CDWRITE``-like file that starts with a 2026 R1 ``ETBLOCK``."""
    path.write_bytes(ETBLOCK_HEADER % (1, number, -1))
    save_as_archive(str(path), grid, mode="a", include_etype_header=False)


def run(n: int) -> None:
    for name, build, number in (("hex8", hex8, 185), ("tet10", tet10, 187)):
        grid = build(n)
        print(f"--- {name}: {grid.n_cells} cells, {grid.n_points} points")
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "model.cdb"
            _cdb_with_etblock(grid, number, path)
            print(f"{'cdb size':<44} {path.stat().st_size / 2**20:8.1f} MiB")
            timed("_expand_etblock (streamed)", lambda: _expand_etblock(path))
            archive = timed(
                "Archive(parse_vtk=False)",
                lambda: Archive(str(path), parse_vtk=False),
            )
        for force_linear in (True, False):
            with measure(f"_parse_vtk(force_linear={force_linear})"):
                parsed = _parse_vtk(archive, force_linear=force_linear)
            print(
                f"{'':<44} -> {parsed.n_cells} cells, {parsed.n_points} points, "
                f"types {sorted(set(parsed.celltypes.tolist()))}"
            )


if __name__ == "__main__":
    for size in [int(arg) for arg in sys.argv[1:]] or [250_000, 1_000_000]:
        run(size)
