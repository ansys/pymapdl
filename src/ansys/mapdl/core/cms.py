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

"""Component mode synthesis (CMS) superelement workflow.

The fixed-interface (Craig-Bampton) CMS workflow has three passes:

1. :func:`generate_component` reduces part of a model to a superelement and
   copies its files to the client.
2. :func:`solve_modal` assembles one or more superelements with the rest of
   the model and solves the reduced modal analysis (use pass).
3. :func:`expand_component` expands the modal solution back to the full mesh
   of one component (expansion pass).

Components are independent, so you can generate them in parallel with a
:class:`MapdlPool <ansys.mapdl.core.pool.MapdlPool>` instance. ``build`` is
your own function that builds the component model, selects its elements, and
defines the ``IFACE`` node component. The results come back in completion
order, so identify them by their ``name`` attribute:

>>> def reduce(mapdl, name):
...     build(mapdl, name)
...     return cms.generate_component(mapdl, name, "IFACE", 20, f"cms/{name}")
>>> parts = {p.name: p for p in pool.map(reduce, ["parta", "partb"])}
"""

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import TYPE_CHECKING, Sequence

import numpy as np

if TYPE_CHECKING:  # pragma: no cover
    from ansys.mapdl.core.mapdl import MapdlBase

_TOLERANCE = 1e-4
_EXPANSION_FILES = ("db", "sub", "cms", "seld", "esav", "full", "LN22")
_NAME = re.compile(r"[A-Za-z](?:[A-Za-z0-9_]{0,30}[A-Za-z_])?")


@dataclass(frozen=True)
class ReducedComponent:
    """Superelement produced by the CMS generation pass.

    Parameters
    ----------
    name : str
        Superelement name. It is also the jobname of the generation pass.
    n_modes : int
        Number of fixed-interface modes kept in the superelement.
    interface_nodes : tuple[int, ...]
        Master (interface) node numbers.
    interface_coords : tuple[tuple[float, float, float], ...]
        Global Cartesian coordinates of the interface nodes.
    files : tuple[pathlib.Path, ...]
        Client-side copies of the generation-pass files.

    Examples
    --------
    >>> part = cms.generate_component(mapdl, "partb", "IFACE", 20, "cms")
    >>> part.sub_file
    WindowsPath('cms/partb.sub')
    """

    name: str
    n_modes: int
    interface_nodes: tuple[int, ...]
    interface_coords: tuple[tuple[float, float, float], ...]
    files: tuple[Path, ...]

    @property
    def sub_file(self) -> Path:
        """Client-side path of the superelement matrix file (``.sub``).

        Returns
        -------
        pathlib.Path
            Path of the ``<name>.sub`` file.

        Examples
        --------
        >>> part.sub_file.name
        'partb.sub'
        """
        return next(f for f in self.files if f.name == f"{self.name}.sub")


@dataclass(frozen=True)
class ModalSolution:
    """Result of the CMS use pass.

    Parameters
    ----------
    jobname : str
        Jobname of the use pass. The reduced solution is in ``<jobname>.dsub``.
    frequencies : tuple[float, ...]
        Natural frequencies of the assembly in Hz.
    components : tuple[ReducedComponent, ...]
        Superelements included in the assembly.

    Examples
    --------
    >>> solution = cms.solve_modal(mapdl, [part], 6)
    >>> solution.frequencies[0]
    42.17258
    """

    jobname: str
    frequencies: tuple[float, ...]
    components: tuple[ReducedComponent, ...]


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(
            f"Invalid component name {name!r}. Use 1 to 32 letters, digits, or "
            "underscores, starting with a letter and not ending with a digit, "
            "because MAPDL appends process numbers to distributed files."
        )


def _component_files(files: Sequence[str], name: str) -> list[str]:
    extensions = "|".join(_EXPANSION_FILES)
    pattern = re.compile(rf"{re.escape(name)}\d*\.(?:{extensions})")
    return sorted(f for f in files if pattern.fullmatch(f))


def _check_masters(
    existing: dict[int, list[float]], components: Sequence[ReducedComponent]
) -> dict[int, list[float]]:
    masters: dict[int, list[float]] = {}
    clashes: set[int] = set()
    for component in components:
        for node, xyz in zip(component.interface_nodes, component.interface_coords):
            other = existing.get(node, masters.get(node))
            if other is not None and math.dist(other, xyz) > _TOLERANCE:
                clashes.add(node)
            masters[node] = list(xyz)
    if clashes:
        raise ValueError(
            f"Nodes {sorted(clashes)} have the number of a superelement master "
            "node but another location. MAPDL would silently move them. "
            "Renumber the model, for example with NUMOFF or NUMSTR."
        )
    return masters


def _coincident_nodes(points: dict[int, list[float]], masters: set[int]) -> list[int]:
    from scipy.spatial import cKDTree

    numbers = list(points)
    tree = cKDTree(np.array([points[n] for n in numbers]).reshape(-1, 3))
    coupled: set[int] = set()
    for i, j in tree.query_pairs(_TOLERANCE):
        if numbers[i] in masters or numbers[j] in masters:
            coupled.update((numbers[i], numbers[j]))
    return sorted(coupled)


def generate_component(
    mapdl: "MapdlBase",
    name: str,
    interface: str,
    n_modes: int,
    target_dir: str | Path,
) -> ReducedComponent:
    """Reduce the selected elements to a CMS superelement.

    Run the fixed-interface CMS generation pass on the currently selected
    elements, then copy the generation files that the use and expansion passes
    need to ``target_dir``: ``<name>.db``, ``.sub``, ``.cms``, ``.seld``,
    ``.esav``, ``.full``, and ``.LN22``, plus the per-process copies of these
    files that a distributed run writes, such as ``<name>0.esav``.

    Parameters
    ----------
    mapdl : ansys.mapdl.core.Mapdl
        MAPDL session holding the model.
    name : str
        Superelement name, also used as the generation jobname.
    interface : str
        Name of an existing node component holding the interface nodes.
    n_modes : int
        Number of fixed-interface modes to keep.
    target_dir : str or pathlib.Path
        Client directory for the generation files. It is created if needed.
        In a local session, it must not be the MAPDL working directory.

    Returns
    -------
    ReducedComponent
        Description of the superelement and its client-side files.

    Raises
    ------
    ValueError
        If ``name`` is invalid, if ``target_dir`` is the MAPDL working
        directory of a local session, or if ``interface`` has no node on the
        selected elements. These checks run before the database is modified.

    Notes
    -----
    MAPDL requires the generation pass to have no constraints, so the
    constraints on the nodes of the selected elements are deleted from the
    session database. The jobname and the selection are restored afterwards.
    The substructure analysis settings and the master DOFs stay in the
    database, even if the generation fails, and the constraints stay deleted.
    Set the analysis type with the ``ANTYPE`` command before the next solve.

    Examples
    --------
    >>> mapdl.esel("S", "CENT", "X", 0.5, 1.0)
    >>> mapdl.nsel("S", "LOC", "X", 0.5)
    >>> mapdl.cm("IFACE", "NODE")
    >>> part = cms.generate_component(mapdl, "partb", "IFACE", 20, "cms")
    """
    _check_name(name)
    target = Path(target_dir)
    if mapdl.is_local and target.resolve() == Path(mapdl.directory).resolve():
        raise ValueError(
            "The target directory must not be the MAPDL working directory, "
            "because a later generation pass overwrites the files there."
        )
    jobname = mapdl.jobname
    try:
        with mapdl.save_selection:
            mapdl.nsle("S")
            mapdl.cmsel("R", interface, "NODE")
            nodes = mapdl.mesh.nnum.tolist()
            coords = mapdl.mesh.nodes.tolist()
            if not nodes:
                raise ValueError(
                    f"Interface component {interface!r} has no node on the "
                    "selected elements."
                )
            mapdl.jobname = name
            mapdl.slashsolu()
            mapdl.nsle("S")
            mapdl.ddele("ALL", "ALL")
            mapdl.antype("SUBSTR")
            mapdl.seopt(name, 2)
            mapdl.cmsopt("FIX", n_modes)
            mapdl.cmsel("R", interface, "NODE")
            mapdl.m("ALL", "ALL")
            mapdl.nsle("S")
            mapdl.solve()
            mapdl.finish()
            mapdl.save(name, "db")
    finally:
        mapdl.jobname = jobname

    target.mkdir(parents=True, exist_ok=True)
    names = _component_files(mapdl.list_files(), name)
    mapdl.download(names, target_dir=str(target), progress_bar=False)
    return ReducedComponent(
        name=name,
        n_modes=n_modes,
        interface_nodes=tuple(int(n) for n in nodes),
        interface_coords=tuple(tuple(c) for c in coords),
        files=tuple(target / f for f in names),
    )


def solve_modal(
    mapdl: "MapdlBase",
    components: Sequence[ReducedComponent],
    n_modes: int,
    jobname: str = "use",
) -> ModalSolution:
    """Solve the modal analysis of an assembly of CMS superelements.

    Run the CMS use pass on top of the model built in the session: the
    selected elements and the constraints already defined form the rest of
    the assembly, and each component is added as a ``MATRIX50`` superelement.

    Parameters
    ----------
    mapdl : ansys.mapdl.core.Mapdl
        MAPDL session holding the rest of the assembly.
    components : Sequence[ReducedComponent]
        Superelements to include.
    n_modes : int
        Number of modes to extract and to keep for the expansion.
    jobname : str, default: "use"
        Jobname of the use pass. It must differ from the component names.

    Returns
    -------
    ModalSolution
        Frequencies of the assembly and data needed for the expansion.

    Raises
    ------
    ValueError
        If ``jobname`` is a component name, if the model already contains a
        ``MATRIX50`` element type, or if a model node has the number of a
        master node but another location. ``SE`` would silently move such a
        node.

    Notes
    -----
    Model nodes that coincide with master nodes but have other numbers are
    coupled with ``CPINTF``. Node merging cannot connect superelements.

    The ``<name>.sub`` file of each component is uploaded from
    ``component.sub_file``, replacing any file of the same name in the MAPDL
    working directory.

    The session is left at the Begin level with the jobname set to
    ``jobname``, the superelements and couplings added to the model, and the
    assembly selected. The reduced solution is in ``<jobname>.dsub``. To
    solve another variant, rebuild the unreduced parts in a new model, for
    example after the ``/CLEAR`` command.

    Examples
    --------
    >>> mapdl.esel("S", "CENT", "X", 0, 0.5)
    >>> solution = cms.solve_modal(mapdl, [part], 6)
    >>> solution.frequencies
    (42.17, 83.47, 261.93, 501.89, 624.78, 723.66)
    """
    components = tuple(components)
    if jobname in {c.name for c in components}:
        raise ValueError(
            f"The use-pass jobname {jobname!r} must differ from the component "
            "names, or the use pass overwrites the generation files."
        )
    if 50 in np.reshape(mapdl.mesh.ekey, (-1, 2))[:, 1]:
        raise ValueError(
            "The model already contains a MATRIX50 element type, for example from "
            "a previous use pass. Rebuild the unreduced parts in a new model."
        )
    mapdl.prep7()
    mapdl.nsel("ALL")
    existing = dict(zip(mapdl.mesh.nnum.tolist(), mapdl.mesh.nodes.tolist()))
    mapdl.nsle("S")
    model_nodes = mapdl.mesh.nnum.tolist()
    masters = _check_masters(existing, components)
    coupled = _coincident_nodes(
        {n: existing[n] for n in model_nodes} | masters, set(masters)
    )

    for component in components:
        mapdl.upload(str(component.sub_file), progress_bar=False)
    mapdl.jobname = jobname
    mapdl.prep7()
    etype = int(mapdl.get_value("ETYP", 0, "NUM", "MAX")) + 1
    mapdl.et(etype, "MATRIX50")
    mapdl.type(etype)
    for component in components:
        mapdl.se(component.name)
    if coupled:
        mapdl.nsel("S", "NODE", "", coupled)
        mapdl.cpintf("ALL", _TOLERANCE)
    mapdl.esel("A", "TYPE", "", etype)
    mapdl.nsle("S")

    mapdl.slashsolu()
    mapdl.antype("MODAL")
    mapdl.modopt("LANB", n_modes)
    mapdl.mxpand(n_modes, "", "", "YES")
    mapdl.solve()
    mapdl.finish()
    mapdl.post1()
    frequencies = tuple(float(f) for f in mapdl.post_processing.frequency_values)
    mapdl.finish()
    return ModalSolution(jobname, frequencies, components)


def expand_component(
    mapdl: "MapdlBase", solution: ModalSolution, component: ReducedComponent
) -> None:
    """Expand a CMS modal solution to the full mesh of one component.

    The generation files in ``component.files`` are uploaded, replacing any
    files of the same name in the MAPDL working directory. All of them,
    including the per-process files of a distributed generation, are checked
    before MAPDL runs, because a missing file can crash MAPDL during the
    expansion.

    Parameters
    ----------
    mapdl : ansys.mapdl.core.Mapdl
        MAPDL session that ran the use pass of ``solution``.
    solution : ModalSolution
        Use-pass solution. Its ``<jobname>.dsub`` file must be in the MAPDL
        working directory.
    component : ReducedComponent
        Component to expand. It must be part of ``solution``.

    Returns
    -------
    None
        The session is left in POST1 on the first expanded mode, so
        :attr:`mapdl.post_processing <ansys.mapdl.core.Mapdl.post_processing>`
        reads the component results.

    Raises
    ------
    ValueError
        If ``component`` is not part of ``solution``.
    FileNotFoundError
        If a file required by the expansion is missing.

    Notes
    -----
    The session model is replaced by the generation model of the component,
    and the jobname becomes the component name. The results are written to
    ``<name>.rst``, which a later expansion of the same component overwrites.

    Examples
    --------
    >>> cms.expand_component(mapdl, solution, part)
    >>> mapdl.post_processing.nodal_displacement("NORM")
    array([0.  , 0.  , ..., 0.32, 0.32])
    """
    if component not in solution.components:
        raise ValueError(
            f"Component {component.name!r} is not part of the solution "
            f"{solution.jobname!r}."
        )
    name = component.name
    known = {f.name for f in component.files}
    missing = [
        f"{name}.{ext}" for ext in _EXPANSION_FILES if f"{name}.{ext}" not in known
    ]
    if f"{solution.jobname}.dsub" not in mapdl.list_files():
        missing.append(f"{solution.jobname}.dsub (in the MAPDL working directory)")
    missing += [str(f) for f in component.files if not f.is_file()]
    if missing:
        raise FileNotFoundError(
            f"Cannot expand component {name!r}. Missing files: {', '.join(missing)}."
        )
    for file in component.files:
        mapdl.upload(str(file), progress_bar=False)

    mapdl.finish()
    mapdl.clear()
    mapdl.jobname = name
    mapdl.resume(name, "db")
    mapdl.slashsolu()
    mapdl.expass("ON")
    mapdl.seexp(name, solution.jobname)
    mapdl.numexp("ALL")
    mapdl.solve()
    mapdl.finish()
    mapdl.post1()
    mapdl.set("FIRST")
