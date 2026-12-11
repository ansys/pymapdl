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

"""Benchmark ``Mapdl.export_mesh``: ``CDWRITE`` filtering and Mesh Component masks.

Run with ``python tests/benchmarks/bench_export.py [--live] [n_cells ...]``.
``--live`` also times ``export_mesh`` against the MAPDL instance on ``PYMAPDL_PORT``.
"""

from pathlib import Path
import sys
import tempfile

from _mesh_bench import fragmented_components, hex8, tet10, timed
from ansys.mapdl.reader import save_as_archive
import numpy as np

from ansys.mapdl.core.mesh._formats import _add_component_masks, _filter_cdb

_BLOCK_NOISE = b"*SET,_RETURN ,  0.0\nD,1,UX,0\nSFE,1,1,PRES,0,1.0\n" * 1000


class _NullContext:
    def __enter__(self):
        return None

    def __exit__(self, *args):
        return None


class _ComponentMapdl:
    """Answer ``_add_component_masks`` queries from in-memory components."""

    def __init__(self, components: dict[str, tuple[str, np.ndarray]]):
        self.components = components
        self.selected: np.ndarray = np.empty(0)
        self.save_selection = _NullContext()

    def _parse_cmlist(self):
        return {name: kind for name, (kind, _) in self.components.items()}, {}

    def cmsel(self, type_, name, kind, mute=True):
        self.selected = self.components[name][1]

    def get_array(self, entity, item1):
        return self.selected.astype(float)


def run_offline(n: int) -> None:
    for name, build, k, size in (("hex8", hex8, 50, 20_000), ("tet10", tet10, 5, n)):
        grid = build(n)
        print(f"--- {name}: {grid.n_cells} cells, {grid.n_points} points")
        with tempfile.TemporaryDirectory() as tmpdir:
            source, target = Path(tmpdir) / "full.cdb", Path(tmpdir) / "mesh.cdb"
            save_as_archive(str(source), grid)
            with open(source, "ab") as fid:
                fid.write(_BLOCK_NOISE)
            print(
                f"{'CDWRITE-like source':<44} {source.stat().st_size / 2**20:8.1f} MiB"
            )
            timed(
                "_filter_cdb(components=True)",
                lambda: _filter_cdb(source, target, True),
            )
            print(f"{'filtered':<44} {target.stat().st_size / 2**20:8.1f} MiB")

        grid.point_data["ansys_node_num"] = np.arange(1, grid.n_points + 1)
        grid.cell_data["ansys_elem_num"] = np.arange(1, grid.n_cells + 1)
        node_sets = fragmented_components(k, min(size, grid.n_points), grid.n_points)
        mapdl = _ComponentMapdl({n_: ("NODE", ids) for n_, ids in node_sets.items()})
        timed(
            f"_add_component_masks({k} x {min(size, grid.n_points)} scattered)",
            lambda: _add_component_masks(grid, mapdl),
        )


def run_live(n: int) -> None:
    from ansys.mapdl.core import launch_mapdl

    mapdl = launch_mapdl(start_instance=False)
    side = max(1, round(n ** (1 / 3)))
    mapdl.clear()
    mapdl.prep7()
    mapdl.et(1, 185)
    mapdl.block(0, side, 0, side, 0, side)
    mapdl.esize(1)
    mapdl.vmesh("ALL")
    mapdl.nsel("S", "LOC", "X", 0)
    mapdl.cm("NFIX", "NODE")
    mapdl.allsel()
    print(f"--- live hex8: {mapdl.mesh.n_elem} elements, {mapdl.mesh.n_node} nodes")
    with tempfile.TemporaryDirectory() as tmpdir:
        for suffix in (".cdb", ".vtu"):
            timed(
                f"export_mesh('{suffix}')",
                lambda: mapdl.export_mesh(Path(tmpdir) / f"model{suffix}"),
            )
        timed("mesh.to_pyvista() (cached grid reused)", mapdl.mesh.to_pyvista)


if __name__ == "__main__":
    live = "--live" in sys.argv
    sizes = [int(arg) for arg in sys.argv[1:] if arg != "--live"]
    for size in sizes or [250_000, 1_000_000]:
        (run_live if live else run_offline)(size)
