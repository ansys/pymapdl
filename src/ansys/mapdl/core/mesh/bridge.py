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


"""Normalize PyVista grids and write them as Mesh Archives readable by ``CDREAD,DB``."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

import numpy as np
from numpy.typing import NDArray
import pyvista as pv
from pyvista import CellType

from ansys.mapdl.core.mesh._formats import _MESHIO_CELL_TYPES

# VTK point index written to each Mechanical APDL ``EBLOCK`` node slot, per layout.
_LAYOUTS: dict[str, dict[CellType, tuple[int, ...]]] = {
    "point": {CellType.VERTEX: (0,)},
    "line": {CellType.LINE: (0, 1)},
    "line3": {CellType.QUADRATIC_EDGE: (0, 1, 2)},
    "shell": {
        CellType.QUAD: (0, 1, 2, 3),
        CellType.PIXEL: (0, 1, 3, 2),
        CellType.TRIANGLE: (0, 1, 2, 2),
    },
    "shell8": {
        CellType.QUADRATIC_QUAD: tuple(range(8)),
        CellType.QUADRATIC_TRIANGLE: (0, 1, 2, 2, 3, 4, 2, 5),
    },
    "brick": {
        CellType.HEXAHEDRON: tuple(range(8)),
        CellType.VOXEL: (0, 1, 3, 2, 4, 5, 7, 6),
        CellType.TETRA: (0, 1, 2, 2, 3, 3, 3, 3),
        CellType.PYRAMID: (0, 1, 2, 3, 4, 4, 4, 4),
        # The reversed base keeps a positive Jacobian in Mechanical APDL.
        CellType.WEDGE: (2, 1, 0, 0, 5, 4, 3, 3),
    },
    "brick20": {
        CellType.QUADRATIC_HEXAHEDRON: tuple(range(20)),
        CellType.QUADRATIC_TETRA: (0, 1, 2, 2, 3, 3, 3, 3, 4, 5, 2, 6, 3, 3, 3, 3)
        + (7, 8, 9, 9),
        CellType.QUADRATIC_PYRAMID: (0, 1, 2, 3, 4, 4, 4, 4, 5, 6, 7, 8, 4, 4, 4, 4)
        + (9, 10, 11, 12),
        CellType.QUADRATIC_WEDGE: (2, 1, 0, 0, 5, 4, 3, 3, 7, 6, 0, 8, 10, 9, 3, 11)
        + (14, 13, 12, 12),
    },
    "tet10": {CellType.QUADRATIC_TETRA: tuple(range(10))},
}

# Leading ``EBLOCK`` slots hold corner nodes, which can never be omitted (``0``).
_CORNER_SLOTS = {
    "point": 1,
    "line": 2,
    "line3": 2,
    "shell": 4,
    "shell8": 4,
    "brick": 8,
    "brick20": 8,
    "tet10": 4,
}

_ELEMENTS: dict[int, tuple[str, str]] = {
    21: ("MASS21", "point"),
    14: ("COMBIN14", "line"),
    180: ("LINK180", "line"),
    188: ("BEAM188", "line"),
    288: ("PIPE288", "line"),
    189: ("BEAM189", "line3"),
    289: ("PIPE289", "line3"),
    55: ("PLANE55", "shell"),
    131: ("SHELL131", "shell"),
    154: ("SURF154", "shell"),
    181: ("SHELL181", "shell"),
    182: ("PLANE182", "shell"),
    77: ("PLANE77", "shell8"),
    132: ("SHELL132", "shell8"),
    183: ("PLANE183", "shell8"),
    223: ("PLANE223", "shell8"),
    281: ("SHELL281", "shell8"),
    70: ("SOLID70", "brick"),
    185: ("SOLID185", "brick"),
    278: ("SOLID278", "brick"),
    90: ("SOLID90", "brick20"),
    186: ("SOLID186", "brick20"),
    226: ("SOLID226", "brick20"),
    279: ("SOLID279", "brick20"),
    87: ("SOLID87", "tet10"),
    187: ("SOLID187", "tet10"),
    227: ("SOLID227", "tet10"),
}

_DEFAULT_ELEMENTS: dict[CellType, int] = {
    CellType.VERTEX: 21,
    CellType.LINE: 188,
    CellType.QUADRATIC_EDGE: 189,
    CellType.TRIANGLE: 181,
    CellType.QUAD: 181,
    CellType.PIXEL: 181,
    CellType.QUADRATIC_TRIANGLE: 281,
    CellType.QUADRATIC_QUAD: 281,
    CellType.TETRA: 185,
    CellType.PYRAMID: 185,
    CellType.WEDGE: 185,
    CellType.HEXAHEDRON: 185,
    CellType.VOXEL: 185,
    CellType.QUADRATIC_PYRAMID: 186,
    CellType.QUADRATIC_WEDGE: 186,
    CellType.QUADRATIC_HEXAHEDRON: 186,
    CellType.QUADRATIC_TETRA: 187,
}

# Mechanical APDL stores node and element IDs as signed 32-bit integers.
_MAX_ID = 2**31 - 1


@dataclass(slots=True)
class _Cells:
    """Array views of the cells of a grid, restricted by boolean masks without copying it."""

    celltypes: NDArray[np.uint8]
    offsets: NDArray[np.int64]
    sizes: NDArray[np.int64]
    points: NDArray[Any]
    cell_data: dict[str, NDArray[Any]]

    @classmethod
    def from_grid(cls, grid: pv.UnstructuredGrid) -> "_Cells":
        """Return the cells of ``grid``."""
        offsets = pv.convert_array(grid.GetCells().GetOffsetsArray()).astype(np.int64)
        return cls(
            np.asarray(grid.celltypes),
            offsets[:-1],
            np.diff(offsets),
            np.asarray(grid.cell_connectivity),
            {key: np.asarray(grid.cell_data[key]) for key in grid.cell_data.keys()},
        )


@dataclass(slots=True)
class _MeshData:
    """Normalized mesh ready to serialize as a Mesh Archive."""

    node_ids: NDArray[np.int64]
    nodes: NDArray[np.float64]
    node_angles: NDArray[np.float64] | None
    elem_ids: NDArray[np.int64]
    etype_ids: NDArray[np.int64]
    mat_ids: NDArray[np.int64]
    real_ids: NDArray[np.int64]
    sec_ids: NDArray[np.int64]
    esys_ids: NDArray[np.int64]
    # ``(M, 20)`` node IDs per ``EBLOCK`` slot; ``0`` is an omitted or unused slot.
    connectivity: NDArray[np.int64]
    nnodes: NDArray[np.int64]
    et_defs: dict[int, int]
    keyopts: dict[int, dict[int, int]]


def _is_int(value: Any) -> bool:
    """Return whether ``value`` is an integer and not a ``bool``."""
    return isinstance(value, (int, np.integer)) and not isinstance(value, bool)


def _existing_etype_ids(etype: Any) -> set[int]:
    """Return the IDs of element types already defined that ``etype`` references."""
    values = etype.values() if isinstance(etype, Mapping) else [etype]
    return {int(v) for v in values if _is_int(v)}


def _element_number(etype: Any) -> int:
    """Return the element number of an element name or number such as ``'SOLID187'``."""
    match = re.fullmatch(r"([A-Z]*)(\d+)", str(etype).strip().upper())
    number = int(match.group(2)) if match else 0
    if number not in _ELEMENTS or (
        match and match.group(1) and _ELEMENTS[number][0] != match.group(0)
    ):
        supported = ", ".join(name for name, _ in sorted(_ELEMENTS.values()))
        raise ValueError(
            f"Unsupported element type {etype!r}. Supported element types: {supported}."
        )
    return number


def _cell_type(key: Any) -> CellType:
    """Return the cell type of an ``etype`` mapping key."""
    if isinstance(key, str):
        name = key.strip()
        if name.lower() in _MESHIO_CELL_TYPES:
            return _MESHIO_CELL_TYPES[name.lower()]
        if name.upper() in CellType.__members__:
            return CellType[name.upper()]
        raise ValueError(f"Unknown cell type key {key!r} in `etype` mapping.")
    return CellType(int(key))


def _check_compatible(number: int, celltype: int) -> None:
    """Raise ``ValueError`` if element ``number`` cannot represent ``celltype`` cells."""
    name, layout = _ELEMENTS[_element_number(number)]
    if celltype not in _LAYOUTS[layout]:
        supported = ", ".join(c.name for c in _LAYOUTS[layout])
        raise ValueError(
            f"Element type {name} cannot represent {CellType(celltype).name} cells; "
            f"it supports {supported} cells."
        )


def _checked_max_id(ids: NDArray[Any]) -> int:
    largest = ids.max(initial=0)
    if largest > _MAX_ID:
        raise ValueError(f"Node and element IDs must not exceed {_MAX_ID}.")
    return int(largest)


def _stored_ids(values: Any, allow_omitted: bool) -> NDArray[np.int64] | None:
    """Return valid positive unique IDs, with ``-1`` as ``0`` when ``allow_omitted``."""
    if values is None:
        return None
    arr = np.asarray(values)
    if arr.ndim != 1 or not np.array_equal(arr, np.round(arr)):
        return None
    _checked_max_id(arr)
    ids = arr.astype(np.int64)
    real = ids[ids != -1] if allow_omitted else ids
    if (real <= 0).any() or np.unique(real).size != real.size:
        return None
    return np.where(ids == -1, 0, ids)


def _id_argument(values: Any, count: int, name: str) -> NDArray[np.int64]:
    """Validate a ``node_ids`` or ``elem_ids`` argument."""
    arr = np.asarray(values)
    if (
        arr.shape != (count,)
        or not np.issubdtype(arr.dtype, np.integer)
        or (arr <= 0).any()
        or np.unique(arr).size != count
    ):
        raise ValueError(f"`{name}` must contain {count} unique positive integers.")
    _checked_max_id(arr)
    return arr.astype(np.int64)


def _stored_etypes(cells: _Cells) -> tuple[NDArray[np.int64], NDArray[np.int64]] | None:
    """Return valid ``ansys_etype`` and ``ansys_elem_type_num`` cell arrays, if any."""
    arrays = [
        cells.cell_data.get(key) for key in ("ansys_etype", "ansys_elem_type_num")
    ]
    for arr in arrays:
        if (
            arr is None
            or arr.shape != cells.celltypes.shape
            or not np.array_equal(arr, np.round(arr))
            or (arr <= 0).any()
        ):
            return None
    return np.asarray(arrays[0], np.int64), np.asarray(arrays[1], np.int64)


def _cell_attribute(
    cells: _Cells, key: str, minimum: int, default: int
) -> NDArray[np.int64]:
    """Return the ``key`` cell array when valid, otherwise ``default`` for every cell."""
    stored = cells.cell_data.get(key)
    if (
        stored is not None
        and stored.shape == cells.celltypes.shape
        and np.array_equal(stored, np.round(stored))
        and (stored >= minimum).all()
    ):
        return stored.astype(np.int64)
    return np.full(cells.celltypes.size, default, np.int64)


def _resolve_element_types(
    cells: _Cells,
    keyopt_rows: Any,
    etype: Any,
    existing_etypes: Mapping[int, int],
    et_offset: int,
) -> tuple[
    NDArray[np.int64], NDArray[np.int64], dict[int, int], dict[int, dict[int, int]]
]:
    """Return per-cell ET IDs, element numbers, new ET definitions, and their KEYOPTs."""
    celltypes = cells.celltypes
    stored = _stored_etypes(cells) if etype is None else None
    keyopts: dict[int, dict[int, int]] = {}
    if stored is not None:
        stored_ids, numbers = stored
        pairs = np.unique(np.column_stack([stored_ids, numbers]), axis=0)
        if np.unique(pairs[:, 0]).size != len(pairs):
            raise ValueError("`ansys_etype` maps one ET ID to several element types.")
        etype_ids = stored_ids + et_offset
        et_defs = {int(i) + et_offset: int(n) for i, n in pairs}
        for et_id, knum, val in np.asarray(
            [] if keyopt_rows is None else keyopt_rows, np.int64
        ).reshape(-1, 3):
            if et_id + et_offset in et_defs:
                keyopts.setdefault(int(et_id) + et_offset, {})[int(knum)] = int(val)
    else:
        etype_ids = np.empty(celltypes.size, np.int64)
        numbers = np.empty(celltypes.size, np.int64)
        new_ids: dict[int, int] = {}
        unique, first, inverse = np.unique(
            celltypes, return_index=True, return_inverse=True
        )
        for index in np.argsort(first):
            celltype = int(unique[index])
            if celltype not in _DEFAULT_ELEMENTS:
                raise ValueError(
                    f"Unsupported VTK cell type {CellType(celltype).name} for a "
                    "Mesh Archive."
                )
            target = etype
            if isinstance(etype, Mapping):
                target = next(
                    (v for k, v in etype.items() if _cell_type(k) == celltype), None
                )
            if _is_int(target):
                et_id = int(target)
                number = existing_etypes[et_id]
            else:
                number = (
                    _DEFAULT_ELEMENTS[CellType(celltype)]
                    if target is None
                    else _element_number(target)
                )
                et_id = new_ids.setdefault(number, et_offset + len(new_ids) + 1)
            mask = inverse == index
            etype_ids[mask] = et_id
            numbers[mask] = number
        et_defs = {et_id: number for number, et_id in new_ids.items()}
    return etype_ids, numbers, et_defs, keyopts


def _connectivity(
    cells: _Cells, numbers: NDArray[np.int64], point_ids: NDArray[np.int64]
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Return the ``(M, 20)`` ``EBLOCK`` node IDs and the node count of every cell."""
    connectivity = np.zeros((cells.celltypes.size, 20), np.int64)
    nnodes = np.zeros(cells.celltypes.size, np.int64)
    pairs, inverse = np.unique(
        np.column_stack([cells.celltypes, numbers]), axis=0, return_inverse=True
    )
    for group, (celltype, number) in enumerate(pairs.tolist()):
        _check_compatible(number, celltype)
        layout = _ELEMENTS[number][1]
        perm = np.array(_LAYOUTS[layout][CellType(celltype)])
        idx = np.flatnonzero(inverse.ravel() == group)
        # ``linear_copy()`` cells keep their midside point IDs after the corner ones.
        if (cells.sizes[idx] <= perm.max()).any():
            raise ValueError(
                f"{CellType(celltype).name} cells must have at least "
                f"{perm.max() + 1} points."
            )
        slots = point_ids[cells.points[cells.offsets[idx][:, None] + perm]]
        if (slots[:, : _CORNER_SLOTS[layout]] == 0).any():
            raise ValueError(
                "Points with `ansys_node_num == -1` may only be used as omitted "
                "midside nodes."
            )
        connectivity[idx, : perm.size] = slots
        nnodes[idx] = perm.size
    return connectivity, nnodes


def _mesh_data_from_grid(
    grid: pv.UnstructuredGrid,
    *,
    etype: Any = None,
    existing_etypes: Mapping[int, int] | None = None,
    et_offset: int = 0,
    node_ids: Any = None,
    elem_ids: Any = None,
) -> _MeshData:
    """Normalize a PyVista unstructured grid into a Mesh Archive representation."""
    cells = _Cells.from_grid(grid)
    if node_ids is not None:
        point_ids = _id_argument(node_ids, grid.n_points, "node_ids")
    else:
        point_ids = _stored_ids(
            grid.point_data.get("ansys_node_num"), allow_omitted=True
        )
        if point_ids is None:
            point_ids = np.arange(1, grid.n_points + 1, dtype=np.int64)
    if elem_ids is not None:
        cell_ids = _id_argument(elem_ids, cells.celltypes.size, "elem_ids")
    else:
        cell_ids = _stored_ids(cells.cell_data.get("ansys_elem_num"), False)
        if cell_ids is None:
            cell_ids = np.arange(1, cells.celltypes.size + 1, dtype=np.int64)

    etype_ids, numbers, et_defs, keyopts = _resolve_element_types(
        cells,
        grid.field_data.get("ansys_keyopt"),
        etype,
        existing_etypes or {},
        et_offset,
    )
    connectivity, nnodes = _connectivity(cells, numbers, point_ids)

    real_points = point_ids > 0
    angles = grid.point_data.get("angles")
    node_angles = None
    if angles is not None and np.shape(angles) == (grid.n_points, 3) and np.any(angles):
        node_angles = np.asarray(angles, np.float64)[real_points]
    return _MeshData(
        node_ids=point_ids[real_points],
        nodes=np.asarray(grid.points, np.float64)[real_points],
        node_angles=node_angles,
        elem_ids=cell_ids,
        etype_ids=etype_ids,
        mat_ids=_cell_attribute(cells, "ansys_material_type", 1, 1),
        real_ids=_cell_attribute(cells, "ansys_real_constant", 1, 1),
        sec_ids=_cell_attribute(cells, "ansys_secnum", 1, 1),
        esys_ids=_cell_attribute(cells, "ansys_esys", 0, 0),
        connectivity=connectivity,
        nnodes=nnodes,
        et_defs=et_defs,
        keyopts=keyopts,
    )


def _offset_ids(data: _MeshData, node_offset: int, elem_offset: int) -> None:
    """Shift node and element IDs and the connectivity in place."""
    data.node_ids += node_offset
    data.connectivity[data.connectivity > 0] += node_offset
    data.elem_ids += elem_offset


def _fixed_width_ints(values: NDArray[Any], width: int) -> NDArray[np.uint8]:
    """Return the ``%{width}d`` ASCII bytes of an ``(N, C)`` integer array, as ``(N, C * width)``."""
    n, c = values.shape
    out = np.full((c, width, n), ord(" "), np.uint8)
    for j, col in enumerate(np.ascontiguousarray(values.T)):
        lo, hi = (int(col.min()), int(col.max())) if n else (0, 0)
        if lo == hi:
            out[j] = np.frombuffer(b"%*d" % (width, lo), np.uint8)[:, None]
            continue
        v = np.abs(col)
        n_digits = len(str(max(-lo, hi)))
        block = out[j, width - n_digits :]
        for k in range(n_digits - 1, -1, -1):
            np.add(v % 10, ord("0"), out=block[k], casting="unsafe")
            v //= 10
        significant = np.logical_or.accumulate(block != ord("0"), axis=0)
        significant[-1] = True
        block[~significant] = ord(" ")
        if lo < 0:
            neg = np.flatnonzero(col < 0)
            first = width - n_digits + np.argmax(significant[:, neg], axis=0)
            out[j, first - 1, neg] = ord("-")
    return out.transpose(2, 0, 1).reshape(n, c * width)


def _fixed_width_floats(values: NDArray[np.float64]) -> NDArray[np.uint8]:
    """Return the ``%21.13E`` ASCII bytes (3-digit exponent) of an ``(N, C)`` float array."""
    if not np.isfinite(values).all():
        raise ValueError("Node coordinates and angles must be finite.")
    n, c = values.shape
    flat = values.T.ravel()
    mag = np.abs(flat)
    # Magnitudes below 1e-300 are written as 0 to keep the scaling in normal floats.
    mag[mag < 1e-300] = 0.0
    exp = np.floor(np.log10(np.where(mag > 0, mag, 1.0))).astype(np.int64)
    mantissa = np.rint(mag / 10.0**exp * 1e13).astype(np.int64)
    carry = mantissa >= 10**14
    mantissa[carry] //= 10
    exp[carry] += 1
    out = np.empty((21, flat.size), np.uint8)
    out[0] = np.where(flat < 0, ord("-"), ord(" "))
    out[2] = ord(".")
    for k in (*range(15, 2, -1), 1):
        np.add(mantissa % 10, ord("0"), out=out[k], casting="unsafe")
        mantissa //= 10
    out[16] = ord("E")
    out[17] = np.where(exp < 0, ord("-"), ord("+"))
    e = np.abs(exp)
    for k in (20, 19, 18):
        np.add(e % 10, ord("0"), out=out[k], casting="unsafe")
        e //= 10
    return out.reshape((21, c, n)).T.reshape((n, c * 21))


def _sorted_order(ids: NDArray[np.int64]) -> NDArray[np.int64] | slice:
    """Return the order that sorts ``ids``, or a no-op slice when they already are."""
    if ids.size < 2 or (ids[1:] > ids[:-1]).all():
        return slice(None)
    return np.argsort(ids, kind="stable")


# Rows formatted per write, which bounds the memory of the text buffers.
_CHUNK = 2**16


def _write_lines(fid: Any, n_rows: int, fmt: Any, breaks: tuple[int, ...] = ()) -> None:
    """Write the byte rows ``fmt(slice)`` per chunk, ending lines after ``breaks`` columns."""
    for start in range(0, n_rows, _CHUNK):
        text = fmt(slice(start, start + _CHUNK))
        newline = np.full((len(text), 1), ord("\n"), np.uint8)
        parts = np.split(text, list(breaks), axis=1)
        fid.write(np.hstack([x for part in parts for x in (part, newline)]).tobytes())


def _write_mesh_archive(data: _MeshData, path: str | Path) -> None:
    """Write ``data`` as a Mesh Archive readable by ``CDREAD,DB``."""
    node_max = _checked_max_id(data.node_ids)
    elem_max = _checked_max_id(data.elem_ids)
    width = max(10, len(str(max(node_max, elem_max))) + 1)
    # LF endings on every platform: remote Linux MAPDL and the reader expect them.
    with open(path, "wb") as fid:
        fid.write(b"/PREP7\n")
        for et_id, number in data.et_defs.items():
            fid.write(b"ET,%d,%d\n" % (et_id, number))
        for et_id, options in data.keyopts.items():
            for knum, value in options.items():
                fid.write(b"KEYOPT,%d,%d,%d\n" % (et_id, knum, value))

        if data.node_ids.size:
            order = _sorted_order(data.node_ids)
            ints = np.zeros((data.node_ids.size, 3), np.int32)
            ints[:, 0] = data.node_ids[order]
            floats = [data.nodes[order]]
            if data.node_angles is not None:
                floats.append(data.node_angles[order])
            coords = np.hstack(floats)
            fid.write(
                b"NBLOCK,6,SOLID,%d,%d\n(3i%d,6e21.13e3)\n"
                % (ints[-1, 0], len(ints), width)
            )
            _write_lines(
                fid,
                len(ints),
                lambda part: np.hstack(
                    [
                        _fixed_width_ints(ints[part], width),
                        _fixed_width_floats(coords[part]),
                    ]
                ),
            )
            fid.write(b"N,R5.3,LOC,%*d,\n" % (width, -1))

        if data.elem_ids.size:
            records = np.zeros((data.elem_ids.size, 31), np.int32)
            records[:, :5] = np.column_stack(
                [
                    data.mat_ids,
                    data.etype_ids,
                    data.real_ids,
                    data.sec_ids,
                    data.esys_ids,
                ]
            )
            records[:, 8] = data.nnodes
            records[:, 10] = data.elem_ids
            records[:, 11:] = data.connectivity
            fid.write(
                b"EBLOCK,19,SOLID,%d,%d\n(19i%d)\n"
                % (elem_max, data.elem_ids.size, width)
            )
            # Rows are grouped by node count, each group in ascending element ID order.
            for n in np.unique(data.nnodes).tolist():
                group = np.flatnonzero(data.nnodes == n)
                rows = records[group[_sorted_order(data.elem_ids[group])], : 11 + n]
                _write_lines(
                    fid,
                    len(rows),
                    lambda part: _fixed_width_ints(rows[part], width),
                    (19 * width,) if n > 8 else (),
                )
            fid.write(b"%*d\n" % (width, -1))
