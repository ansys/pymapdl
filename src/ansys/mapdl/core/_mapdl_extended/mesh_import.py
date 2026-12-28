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


"""The mesh import MAPDL extended mixin."""

from collections.abc import Mapping, Sequence
from pathlib import Path
import tempfile
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from numpy.typing import NDArray

from ansys.mapdl.core.misc import random_string

from . import _ExtendedMixinBase

if TYPE_CHECKING:
    from ansys.mapdl.reader.archive import Archive
    import pyvista as pv

    from ansys.mapdl.core.mesh.bridge import _MeshData
    from ansys.mapdl.core.mesh_grpc import MeshGrpc


class _ExtendedMeshImportMixin(_ExtendedMixinBase):
    """Static responsibility mixin for the extended MAPDL facade."""

    def _defined_etypes(self, wanted: set[int]) -> dict[int, int]:
        """Return the element numbers of the ``wanted`` element type IDs already defined."""
        if not wanted:
            return {}
        # ``*GET,,ETYP,<id>,ATTR,ENAM`` warns on undefined IDs, so read ``ekey`` instead.
        defined = {int(i): int(n) for i, n in self.mesh.ekey}
        if missing := sorted(wanted - defined.keys()):
            raise ValueError(
                f"Element type IDs {missing} are not defined. Define them with "
                "`mapdl.et` or pass an element name such as 'SOLID187'."
            )
        return {et_id: defined[et_id] for et_id in wanted}

    def _clear_mesh(self) -> None:
        """Delete every element, node, and ``NODE`` and ``ELEM`` Mesh Component."""
        self.allsel(mute=True)
        self.cmsel("ALL", mute=True)
        for name, kind in list(self.components.items()):
            if kind in ("NODE", "ELEM"):
                self.cmdele(name, mute=True)
        self.edele("ALL", mute=True)
        self.ndele("ALL", mute=True)

    def _read_mesh_archive(self, data: "_MeshData", *, replace: bool) -> None:
        """Write ``data`` as a Mesh Archive and read it with ``CDREAD,DB``."""
        from ansys.mapdl.core.mesh.bridge import _write_mesh_archive

        name = f"_load_mesh_{random_string()}"
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / f"{name}.cdb"
            _write_mesh_archive(data, path)
            self.prep7(mute=True)
            if replace:
                self._clear_mesh()
            try:
                self.cdread("DB", str(path))
            finally:
                # ``cdread`` uploads the file to the working directory of remote sessions.
                if not self._local:
                    self.slashdelete(name, "cdb", mute=True)

    def load_mesh(
        self,
        mesh: "pv.DataSet",
        *,
        etype: str | int | Mapping[Any, str | int] | None = None,
        on_conflict: Literal["error", "replace", "append"] = "error",
        node_ids: Sequence[int] | NDArray[np.integer] | None = None,
        elem_ids: Sequence[int] | NDArray[np.integer] | None = None,
    ) -> "MeshGrpc | Archive":
        """Load a PyVista mesh as Mechanical APDL nodes and elements.

        The mesh is converted into a standalone Mesh Archive (``ET``,
        ``KEYOPT``, ``NBLOCK``, and ``EBLOCK`` blocks) and read with
        ``CDREAD,DB`` inside ``/PREP7``. Materials, sections, real constants,
        and coordinate systems already defined in the database are kept.
        Linear and quadratic point, line, shell, planar, and solid cells are
        supported, including degenerate shapes (triangles, tetrahedra,
        pyramids, and wedges) written in Mechanical APDL node order.

        Parameters
        ----------
        mesh : pyvista.DataSet
            Mesh to load. An unstructured grid is used as is, and other
            datasets are cast to one. The ``ansys_node_num``,
            ``ansys_elem_num``, ``ansys_etype``, ``ansys_elem_type_num``,
            ``ansys_material_type``, ``ansys_real_constant``, ``ansys_secnum``,
            and ``ansys_esys`` arrays and the ``ansys_keyopt`` field array,
            such as those on ``mapdl.mesh.grid``, are reused when valid. Points
            whose ``ansys_node_num`` is ``-1`` are omitted midside nodes: they
            are not created as nodes and are written as ``0`` in element
            connectivity.

        etype : str, int, or Mapping, optional
            Element type of the new elements.

            * ``None`` (default): reuse ``ansys_etype`` and
              ``ansys_elem_type_num`` when present on ``mesh``. Otherwise,
              assign structural defaults by cell type: ``MASS21`` for
              vertices, ``BEAM188``/``BEAM189`` for lines, ``SHELL181``/
              ``SHELL281`` for triangles and quadrilaterals, ``SOLID185`` for
              linear solids, ``SOLID186`` for quadratic hexahedra, wedges, and
              pyramids, and ``SOLID187`` for quadratic tetrahedra.
            * ``str``: element name or number, such as ``"SOLID187"``,
              ``"PLANE183"``, or ``"187"``, defined as a new ``ET`` entry.
            * ``int``: ID of an element type already defined in the database
              with ``ET``.
            * ``Mapping``: per cell type element types. Keys are
              :class:`pyvista.CellType` members, VTK cell type integers, or
              ``meshio`` cell type names such as ``"tetra10"``. Values follow
              the ``str`` and ``int`` rules. Unmapped cell types use the
              structural defaults.

        on_conflict : str, default: "error"
            Behavior when nodes or elements already exist in the database.

            * ``"error"``: raise a ``ValueError``.
            * ``"replace"``: after writing the new archive, delete all existing
              elements, nodes, and ``NODE`` and ``ELEM`` Mesh Components before
              reading it.
            * ``"append"``: offset incoming node and element IDs above the
              highest existing IDs.

            New element type IDs always start above the highest element type
            ID already defined.

        node_ids : sequence of int, optional
            Unique positive node IDs, one per point. They replace
            ``ansys_node_num``. By default, nodes are numbered from 1.

        elem_ids : sequence of int, optional
            Unique positive element IDs, one per cell. They replace
            ``ansys_elem_num``. By default, elements are numbered from 1.

        Returns
        -------
        ansys.mapdl.core.mesh_grpc.MeshGrpc or ansys.mapdl.reader.Archive
            The updated :attr:`Mapdl.mesh <ansys.mapdl.core.Mapdl.mesh>`.

        Raises
        ------
        TypeError
            If ``mesh`` is not a PyVista dataset.
        ValueError
            If a cell type is unsupported or incompatible with its element
            type, an ``int`` element type is not defined, an ID array is
            invalid, or nodes or elements already exist and
            ``on_conflict="error"``.

        Examples
        --------
        Load a tetrahedral mesh as ``SOLID185`` elements.

        >>> import pyvista as pv
        >>> grid = pv.ImageData(dimensions=(3, 3, 3)).triangulate()
        >>> mesh = mapdl.load_mesh(grid)
        >>> mesh.n_node
        27

        Load quadratic tetrahedra as ``SOLID187`` elements, replacing the mesh.

        >>> tet10 = pv.examples.cells.QuadraticTetrahedron()
        >>> mapdl.load_mesh(tet10, etype="SOLID187", on_conflict="replace")

        Append a second mesh that uses an element type already defined.

        >>> mapdl.et(10, "SOLID185")
        >>> mapdl.load_mesh(
        ...     pv.ImageData(dimensions=(3, 3, 3)), etype=10, on_conflict="append"
        ... )
        """
        import pyvista as pv

        from ansys.mapdl.core.mesh.bridge import (
            _existing_etype_ids,
            _mesh_data_from_grid,
            _offset_ids,
        )

        if on_conflict not in ("error", "replace", "append"):
            raise ValueError(
                "`on_conflict` must be 'error', 'replace', or 'append', "
                f"not {on_conflict!r}."
            )
        if not isinstance(mesh, pv.DataSet):
            raise TypeError(
                f"`mesh` must be a PyVista dataset, not {type(mesh).__name__}."
            )
        grid = (
            mesh
            if isinstance(mesh, pv.UnstructuredGrid)
            else mesh.cast_to_unstructured_grid()
        )
        existing_etypes = self._defined_etypes(_existing_etype_ids(etype))
        # ``NUM,MAXD`` is the highest ID defined, independent of the selection.
        node_max = int(self.get_value("NODE", 0, "NUM", "MAXD"))
        elem_max = int(self.get_value("ELEM", 0, "NUM", "MAXD"))
        if on_conflict == "error" and (node_max or elem_max):
            raise ValueError(
                "Nodes or elements already exist in the database. Pass "
                "`on_conflict='replace'` to delete them first or "
                "`on_conflict='append'` to add the new mesh after them."
            )
        data = _mesh_data_from_grid(
            grid,
            etype=etype,
            existing_etypes=existing_etypes,
            et_offset=int(self.get_value("ETYP", 0, "NUM", "MAX")),
            node_ids=node_ids,
            elem_ids=elem_ids,
        )
        if on_conflict == "append":
            _offset_ids(data, node_max, elem_max)

        replace = on_conflict == "replace" and bool(node_max or elem_max)
        self._read_mesh_archive(data, replace=replace)
        self._reset_cache()
        return self.mesh
