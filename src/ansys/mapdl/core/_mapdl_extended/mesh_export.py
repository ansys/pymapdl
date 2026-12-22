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

"""The mesh export MAPDL extended mixin."""

from contextlib import nullcontext
from pathlib import Path
import shutil
import tempfile
from typing import TYPE_CHECKING

from ansys.mapdl.core.misc import random_string

from . import _ExtendedMixinBase

if TYPE_CHECKING:
    import pyvista as pv


class _ExtendedMeshExportMixin(_ExtendedMixinBase):
    """Static responsibility mixin for the extended MAPDL facade."""

    def _check_selected_nodes(self) -> None:
        """Raise ``ValueError`` if the selected elements use unselected nodes."""
        before = self.get_value("NODE", 0, "COUNT")
        with self.save_selection:
            self.nsle("A", mute=True)
            after = self.get_value("NODE", 0, "COUNT")
        if after != before:
            raise ValueError(
                "The selected elements use unselected nodes. Select them with "
                "`mapdl.nsle('A')` or pass `selected_only=False`."
            )

    def _write_mesh_cdb(self, path: Path, include_components: bool) -> None:
        """Write the selected mesh with ``CDWRITE,DB`` and keep only its mesh blocks."""
        from ansys.mapdl.core.mesh._formats import _filter_cdb

        if not self.get_value("ELEM", 0, "COUNT"):
            raise ValueError("The mesh is empty, hence no file has been written.")
        name = f"_export_mesh_{random_string()}"
        self.cdwrite("DB", name, "cdb", mute=True)
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                if self.is_grpc:
                    self.download(f"{name}.cdb", target_dir=tmpdir, progress_bar=False)
                else:
                    shutil.copy(self.directory / f"{name}.cdb", tmpdir)
                _filter_cdb(Path(tmpdir) / f"{name}.cdb", path, include_components)
        finally:
            self.slashdelete(name, "cdb", mute=True)

    def _mesh_to_grid(
        self, include_components: bool, selected_only: bool, force_linear: bool
    ) -> "pv.UnstructuredGrid":
        """Convert the mesh of a gRPC or console session to a grid."""
        from ansys.mapdl.core.mesh._formats import _add_component_masks
        from ansys.mapdl.core.mesh.mesh import _parse_vtk
        from ansys.mapdl.core.mesh_grpc import MeshGrpc

        mesh = self.mesh
        # Console sessions expose the legacy ``Mesh`` class, which has no ``to_pyvista``.
        if isinstance(mesh, MeshGrpc):
            grid = mesh.to_pyvista(
                include_components=include_components,
                selected_only=selected_only,
                force_linear=force_linear,
            )
        else:
            with nullcontext() if selected_only else self.save_selection:
                if not selected_only:
                    self.allsel(mute=True)
                    self.cmsel("ALL", mute=True)
                grid = _parse_vtk(self.mesh, force_linear=force_linear)
                if include_components and grid.n_points:
                    _add_component_masks(grid, self)
        if not grid.n_cells:
            raise ValueError("The mesh is empty, hence no file has been written.")
        return grid

    def export_mesh(
        self,
        filename: str | Path,
        *,
        include_components: bool = True,
        selected_only: bool = False,
        force_linear: bool = False,
        binary: bool = True,
    ) -> Path:
        """Export the mesh and its Mesh Components to a file.

        By default, the whole model is exported, including nodes, elements,
        and ``NODE`` and ``ELEM`` Mesh Components that are currently
        unselected. The active ``KP``, ``LINE``, ``AREA``, ``VOLU``, ``NODE``,
        ``ELEM``, and ``CMSEL`` selection is restored afterwards. Loads,
        materials, sections, and other non-mesh data are not exported; use
        ``mapdl.cdwrite("DB", ...)`` for a full database dump.

        The format is chosen from the case-insensitive file extension:

        * ``.cdb``: Mechanical APDL Mesh Archive written by ``CDWRITE,DB``
          and reduced to its element type (``ET``, ``ETBLOCK``, ``KEYOPT``),
          ``NBLOCK``, ``EBLOCK``, and ``CMBLOCK`` blocks, readable with
          ``CDREAD,DB``. Node and element IDs, element types, ``KEYOPT``
          values, element attributes, and element node lists are kept
          unchanged.
        * ``.vtk`` and ``.vtu``: PyVista unstructured grid with the
          ``ansys_*`` node and element arrays and one boolean mask per Mesh
          Component, as returned by :meth:`MeshGrpc.to_pyvista
          <ansys.mapdl.core.mesh_grpc.MeshGrpc.to_pyvista>`.
        * Other extensions, such as ``.msh``, ``.xdmf``, or ``.med``: written
          with the optional ``meshio`` package. ``NODE`` Mesh Components become
          point sets, ``ELEM`` Mesh Components become cell sets, and the
          ``ansys_*`` element arrays become cell data.

        This method works with local and remote sessions, and with gRPC and
        console sessions.

        Parameters
        ----------
        filename : str or pathlib.Path
            Path of the output file.
        include_components : bool, default: True
            Whether to export the ``NODE`` and ``ELEM`` Mesh Components.
        selected_only : bool, default: False
            Whether to export only the currently selected nodes, elements, and
            Mesh Components instead of the whole model.
        force_linear : bool, default: False
            Whether to export quadratic elements as linear cells. Not supported
            for ``.cdb`` files.
        binary : bool, default: True
            Whether to write ``.vtk`` and ``.vtu`` files in binary instead of
            ASCII format.

        Returns
        -------
        pathlib.Path
            Absolute path of the written file.

        Raises
        ------
        ValueError
            If the mesh to export has no elements, if ``selected_only=True``
            and selected elements use unselected nodes, or if
            ``force_linear=True`` with a ``.cdb`` file.
        ImportError
            If the file extension requires ``meshio`` and it is not installed.

        Examples
        --------
        Export the whole model as a Mesh Archive and read it in another
        session.

        >>> path = mapdl.export_mesh("model.cdb")
        >>> other_mapdl.cdread("DB", str(path))

        Export the selected elements to ParaView.

        >>> mapdl.esel("S", "MAT", "", 1)
        >>> mapdl.nsle("S")
        >>> mapdl.export_mesh("material_1.vtu", selected_only=True)

        Export the mesh to Gmsh with ``meshio``.

        >>> mapdl.export_mesh("model.msh")
        """
        from ansys.mapdl.core.mesh._formats import _write_meshio

        path = Path(filename).resolve()
        suffix = path.suffix.lower()
        if suffix == ".cdb" and force_linear:
            raise ValueError(
                "`force_linear=True` is not supported for '.cdb' files, which keep "
                "the Mechanical APDL element types unchanged."
            )
        if selected_only:
            self._check_selected_nodes()
        if suffix == ".cdb":
            with nullcontext() if selected_only else self.save_selection:
                if not selected_only:
                    self.allsel(mute=True)
                    self.cmsel("ALL", mute=True)
                self._write_mesh_cdb(path, include_components)
            return path

        grid = self._mesh_to_grid(include_components, selected_only, force_linear)
        if suffix in (".vtk", ".vtu"):
            grid.save(str(path), binary=binary)
        else:
            _write_meshio(grid, path)
        return path
