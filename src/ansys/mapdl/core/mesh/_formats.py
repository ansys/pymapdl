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

"""Mesh file formats: Mesh Archive filtering, Mesh Component masks, and ``meshio`` output."""

import mmap
from pathlib import Path
import re
from typing import Any

import numpy as np
from numpy.typing import NDArray
import pyvista as pv
from pyvista import CellType

_INTERNAL_ARRAY = re.compile(r"origid|vtkorigid|vtk.*|ansys_.*", re.IGNORECASE)

_MESHIO_CELL_TYPES: dict[str, CellType] = {
    "vertex": CellType.VERTEX,
    "line": CellType.LINE,
    "line3": CellType.QUADRATIC_EDGE,
    "triangle": CellType.TRIANGLE,
    "triangle6": CellType.QUADRATIC_TRIANGLE,
    "quad": CellType.QUAD,
    "quad8": CellType.QUADRATIC_QUAD,
    "tetra": CellType.TETRA,
    "tetra10": CellType.QUADRATIC_TETRA,
    "pyramid": CellType.PYRAMID,
    "pyramid13": CellType.QUADRATIC_PYRAMID,
    "wedge": CellType.WEDGE,
    "wedge15": CellType.QUADRATIC_WEDGE,
    "hexahedron": CellType.HEXAHEDRON,
    "hexahedron20": CellType.QUADRATIC_HEXAHEDRON,
}
_MESHIO_CELL_POINTS = {
    CellType.VERTEX: 1,
    CellType.LINE: 2,
    CellType.QUADRATIC_EDGE: 3,
    CellType.TRIANGLE: 3,
    CellType.QUADRATIC_TRIANGLE: 6,
    CellType.QUAD: 4,
    CellType.QUADRATIC_QUAD: 8,
    CellType.TETRA: 4,
    CellType.QUADRATIC_TETRA: 10,
    CellType.PYRAMID: 5,
    CellType.QUADRATIC_PYRAMID: 13,
    CellType.WEDGE: 6,
    CellType.QUADRATIC_WEDGE: 15,
    CellType.HEXAHEDRON: 8,
    CellType.QUADRATIC_HEXAHEDRON: 20,
}

# ``N,R5.3,LOC,-1`` (``N,UNBL,LOC`` in 2026 R1) ends an ``NBLOCK``; ``-1`` ends the others.
_BLOCK_HEADER = re.compile(
    rb"^[ \t]*(ET|ETBLOCK|KEYOPT|NBLOCK|EBLOCK|CMBLOCK),[^\n]*",
    re.IGNORECASE | re.MULTILINE,
)
_BLOCK_END = re.compile(
    rb"^[ \t]*(?:-1[ \t]*\r?|N,[^,\n]*,LOC,[^\n]*)(?:\n|\Z)",
    re.IGNORECASE | re.MULTILINE,
)


def _is_mask(arr: NDArray[Any]) -> bool:
    """Return whether ``arr`` is a 1D boolean or ``0``/``1`` ``uint8`` mask."""
    return arr.ndim == 1 and (
        arr.dtype == np.bool_ or (arr.dtype == np.uint8 and arr.max(initial=0) <= 1)
    )


def _require_meshio(suffix: str, action: str = "Exporting") -> Any:
    """Import ``meshio`` or raise an ``ImportError`` naming the ``suffix`` that needs it."""
    try:
        import meshio
    except ImportError as err:
        raise ImportError(
            f"{action} '{suffix}' meshes requires the optional 'meshio' package. "
            "Install it with `pip install meshio`."
        ) from err
    return meshio


def _write_meshio(grid: pv.UnstructuredGrid, path: Path) -> None:
    """Write ``grid`` with ``meshio``: masks become point and cell sets, ``ansys_*`` cell data."""
    meshio = _require_meshio(path.suffix.lower())
    names = {celltype: name for name, celltype in _MESHIO_CELL_TYPES.items()}
    celltypes = np.asarray(grid.celltypes)
    offsets = pv.convert_array(grid.GetCells().GetOffsetsArray()).astype(np.int64)
    connectivity = np.asarray(grid.cell_connectivity, np.int64)
    _, first = np.unique(celltypes, return_index=True)
    blocks, cells = [], []
    for celltype in celltypes[np.sort(first)]:
        if celltype not in names:
            raise ValueError(
                f"{CellType(celltype).name} cells cannot be exported with meshio."
            )
        idx = np.flatnonzero(celltypes == celltype)
        # ``linear_copy()`` cells keep their midside point IDs after the corners.
        columns = np.arange(_MESHIO_CELL_POINTS[celltype])
        blocks.append(idx)
        cells.append((names[celltype], connectivity[offsets[idx][:, None] + columns]))

    point_sets, cell_sets, cell_data = {}, {}, {}
    for key in grid.point_data.keys():
        arr = np.asarray(grid.point_data[key])
        if not _INTERNAL_ARRAY.fullmatch(key) and _is_mask(arr):
            point_sets[key] = np.flatnonzero(arr)
    for key in grid.cell_data.keys():
        arr = np.asarray(grid.cell_data[key])
        if key.startswith("ansys_"):
            cell_data[key] = [arr[idx] for idx in blocks]
        elif not _INTERNAL_ARRAY.fullmatch(key) and _is_mask(arr):
            cell_sets[key] = [np.flatnonzero(arr[idx]) for idx in blocks]
    mesh = meshio.Mesh(
        np.asarray(grid.points, np.float64),
        cells,
        point_sets=point_sets,
        cell_sets=cell_sets,
        cell_data=cell_data,
    )
    meshio.write(str(path), mesh)


def _ids_mask(ids: NDArray[Any], members: NDArray[Any]) -> NDArray[np.bool_]:
    """Mask sorted mesh IDs, leaving synthetic midside points unmarked."""
    mask = np.zeros(ids.size, bool)
    if ids.size and ids[-1] == -1:
        ids = ids[: np.argmin(ids)]
    if not ids.size:
        return mask
    pos = np.searchsorted(ids, members).clip(max=ids.size - 1)
    mask[pos[ids[pos] == members]] = True
    return mask


def _add_component_masks(grid: pv.UnstructuredGrid, mapdl: Any) -> None:
    """Add one boolean mask per selected ``NODE`` and ``ELEM`` Mesh Component of ``mapdl``."""
    targets = {
        "NODE": (grid.point_data, np.asarray(grid.point_data["ansys_node_num"])),
        "ELEM": (grid.cell_data, np.asarray(grid.cell_data["ansys_elem_num"])),
    }
    components = mapdl._parse_cmlist()[0]
    with mapdl.save_selection:
        for name, kind in components.items():
            kind = str(kind).upper()
            if name.startswith("_") or kind not in targets:
                continue
            mapdl.cmsel("S", name, kind, mute=True)
            item = "NLIST" if kind == "NODE" else "ELIST"
            members = np.asarray(mapdl.get_array(kind, item1=item), np.int64)
            data, ids = targets[kind]
            data[name] = _ids_mask(ids, members[members > 0])


def _block_end(buf: Any, start: int, header: bytes) -> int:
    """Return the offset just past the block whose first line after ``header`` is ``start``."""
    fields = header.split(b"!")[0].split(b",")
    name = fields[0].strip().upper()
    start = min(start, len(buf))
    if name in (b"ET", b"KEYOPT"):
        return start
    if name == b"CMBLOCK":
        end = start
        for _ in range(1 + -(-int(fields[3]) // 8)):
            end = (buf.find(b"\n", end) + 1) or len(buf)
        return end
    match = _BLOCK_END.search(buf, start)
    if match is None:
        raise ValueError(f"Unterminated {name.decode()} block in the Mesh Archive.")
    return match.end()


def _keep_block(header: bytes, components: bool) -> bool:
    """Return whether a block is mesh data, or a visible ``NODE``/``ELEM`` ``CMBLOCK``."""
    fields = header.split(b"!")[0].split(b",")
    if fields[0].strip().upper() != b"CMBLOCK":
        return True
    # ``save_selection`` and other internal components start with ``_``.
    name, kind = fields[1].strip(), fields[2].strip().upper()
    return components and not name.startswith(b"_") and kind in (b"NODE", b"ELEM")


def _filter_cdb(source: str | Path, target: str | Path, components: bool) -> None:
    """Copy only the mesh blocks of a ``CDWRITE`` file, plus ``CMBLOCK`` when ``components``."""
    with (
        open(source, "rb") as src,
        mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as buf,
        open(target, "wb") as dst,
    ):
        dst.write(b"/PREP7\n")
        pos = 0
        while match := _BLOCK_HEADER.search(buf, pos):
            end = _block_end(buf, match.end() + 1, match.group(0))
            if _keep_block(match.group(0), components):
                dst.write(buf[match.start() : end])
            pos = end
