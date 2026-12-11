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

"""Benchmark the ``load_mesh`` Mesh Archive writer against ``save_as_archive``.

Run with ``python tests/benchmarks/bench_load_core.py [n_cells ...]``. Pass
``--writer-only`` to skip the slow ``save_as_archive`` baseline.
"""

from pathlib import Path
import sys
import tempfile

from _mesh_bench import hex8, tet10, timed
from ansys.mapdl.reader import save_as_archive

from ansys.mapdl.core.mesh.bridge import _mesh_data_from_grid, _write_mesh_archive


def run(n: int, writer_only: bool) -> None:
    for name, build in (("hex8", hex8), ("tet10", tet10)):
        grid = build(n)
        print(f"--- {name}: {grid.n_cells} cells, {grid.n_points} points")
        with tempfile.TemporaryDirectory() as tmpdir:
            data = timed("_mesh_data_from_grid", lambda: _mesh_data_from_grid(grid))
            path = Path(tmpdir) / "load_mesh.cdb"
            timed("_write_mesh_archive", lambda: _write_mesh_archive(data, path))
            print(f"{'cdb size':<44} {path.stat().st_size / 2**20:8.1f} MiB")
            if not writer_only:
                baseline = str(Path(tmpdir) / "reader.cdb")
                timed(
                    "save_as_archive (baseline)",
                    lambda: save_as_archive(baseline, grid),
                )


if __name__ == "__main__":
    args = [arg for arg in sys.argv[1:] if arg != "--writer-only"]
    for size in [int(arg) for arg in args] or [250_000]:
        run(size, "--writer-only" in sys.argv)
