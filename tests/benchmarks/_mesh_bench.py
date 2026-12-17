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

"""Shared timing, memory, and synthetic mesh helpers for the mesh bridge benchmarks."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import time
import tracemalloc
from typing import Any

import numpy as np
import psutil
import pyvista as pv


@contextmanager
def measure(label: str) -> Iterator[None]:
    """Print wall time, peak Python allocations, and RSS growth of the block."""
    process = psutil.Process()
    rss = process.memory_info().rss
    tracemalloc.start()
    start = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        grown = process.memory_info().rss - rss
        print(
            f"{label:<44} {elapsed:8.3f} s  peak {peak / 2**20:8.1f} MiB"
            f"  rss {grown / 2**20:+8.1f} MiB"
        )


def timed(label: str, func: Callable[[], Any]) -> Any:
    """Run ``func`` inside :func:`measure` and return its result."""
    with measure(label):
        return func()


def _cube_points(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the points and per-cube corner indices of an ``n``-cube lattice."""
    side = max(1, round(n ** (1 / 3)))
    axis = np.arange(side + 1, dtype=float)
    x, y, z = np.meshgrid(axis, axis, axis, indexing="ij")
    points = np.column_stack([x.ravel(), y.ravel(), z.ravel()])
    i, j, k = np.meshgrid(*(np.arange(side),) * 3, indexing="ij")
    base = (i * (side + 1) + j) * (side + 1) + k
    s1, s2 = side + 1, (side + 1) ** 2
    offsets = np.array([0, s2, s2 + s1, s1, 1, s2 + 1, s2 + s1 + 1, s1 + 1])
    return points, base.ravel()[:, None] + offsets


def hex8(n: int) -> pv.UnstructuredGrid:
    """Return a structured block of about ``n`` linear hexahedra."""
    points, corners = _cube_points(n)
    cells = np.column_stack([np.full(len(corners), 8), corners]).ravel()
    return pv.UnstructuredGrid(
        cells, np.full(len(corners), pv.CellType.HEXAHEDRON, np.uint8), points
    )


_HEX_TO_SIX_TETS_ON_DIAGONAL_0_6 = np.array(
    [[0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6], [0, 5, 1, 6]]
)
_TET_EDGES = np.array([[0, 1], [1, 2], [2, 0], [0, 3], [1, 3], [2, 3]])


def tet10(n: int) -> pv.UnstructuredGrid:
    """Return a conforming block of about ``n`` quadratic tetrahedra."""
    points, corners = _cube_points(max(1, n // 6))
    tets = corners[:, _HEX_TO_SIX_TETS_ON_DIAGONAL_0_6].reshape(-1, 4)
    edges = np.sort(tets[:, _TET_EDGES].reshape(-1, 2), axis=1)
    unique, inverse = np.unique(edges, axis=0, return_inverse=True)
    mid = (points[unique[:, 0]] + points[unique[:, 1]]) / 2
    midside = len(points) + inverse.reshape(-1, 6)
    connectivity = np.column_stack([tets, midside])
    cells = np.column_stack([np.full(len(tets), 10), connectivity]).ravel()
    return pv.UnstructuredGrid(
        cells,
        np.full(len(tets), pv.CellType.QUADRATIC_TETRA, np.uint8),
        np.vstack([points, mid]),
    )


def fragmented_components(
    k: int, size: int, n_ids: int, seed: int = 0
) -> dict[str, np.ndarray]:
    """Return ``k`` sorted ID sets of ``size`` scattered IDs in ``[1, n_ids]``."""
    rng = np.random.default_rng(seed)
    return {
        f"COMP{i}": np.sort(rng.choice(n_ids, size, replace=False) + 1)
        for i in range(k)
    }
