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

"""Post-processing module using MAPDL interface"""

import weakref

from ansys.mapdl.core.errors import MapdlRuntimeError
from ansys.mapdl.core.misc import requires_package, supress_logging
import numpy as np

COMPONENT_STRESS_TYPE = ["X", "Y", "Z", "XY", "YZ", "XZ"]
PRINCIPAL_TYPE = ["1", "2", "3"]
STRESS_TYPES = ["X", "Y", "Z", "XY", "YZ", "XZ", "1", "2", "3", "INT", "EQV"]
COMP_TYPE = ["X", "Y", "Z", "SUM"]
DISP_TYPE = ["X", "Y", "Z", "NORM", "ALL"]
ROT_TYPE = ["X", "Y", "Z", "ALL"]


def elem_check_inputs(component, option, component_type):
    """Check element inputs"""
    check_elem_option(option)
    component = component.upper()
    check_comp(component, component_type)
    return component


def check_elem_option(option):
    """Check element option is valid."""
    if option.upper() not in ["AVG", "MIN", "MAX"]:
        raise ValueError("``option`` should be either 'AVG', 'MIN', or 'MAX'")


def check_result_loaded(func):
    """Verify a result has been loaded within MAPDL"""

    def wrapper(*args, **kwargs):
        return func(*args, **kwargs)

    return wrapper


def _dscale_factor(dmult, displacement, diagonal) -> float:
    """Return the factor for the ``/DSCALE`` multiplier ``dmult``, read as 0 for AUTO and 1e-60 for OFF."""
    if dmult == 0:
        umax = np.linalg.norm(displacement, axis=1).max(initial=0.0)
        return 0.05 * diagonal / umax if umax else 0.0
    return 0.0 if abs(dmult) < 1e-30 else dmult


def check_comp(component, allowed):
    """Check if a component is valid."""
    if not isinstance(component, str):
        raise TypeError("Component must be a string")
    component = component.upper().strip()
    if component not in allowed:
        raise ValueError(
            "Component %s not a valid type.  " % component
            + "Allowed items:\n%s" % str(allowed)
        )
    return component


class PostProcessing:
    """Post-processing using an active MAPDL session

    Examples
    --------
    Get all the time values after loading POST1.

    >>> mapdl.post1()
    >>> mapdl.post_processing.time_values
    [75.00054133588232,
     75.00081189985094,
     75.00121680412036,
     75.00574491751847,
     75.03939292229019,
     75.20949687626468]

    Return the number of data sets in the result file.

    >>> mapdl.post_processing.nsets
    1

    Plot the thermal equivalent strain for the second result.

    >>> mapdl.post1()
    >>> mapdl.set(1, 2)
    >>> mapdl.post_processing.plot_nodal_thermal_eqv_strain()

    Nodal rotation in all dimensions for current result.

    >>> mapdl.post1()
    >>> mapdl.set(1, 1)
    >>> mapdl.post_processing.nodal_rotation('ALL')
    array([[0., 0., 0.],
           [0., 0., 0.],
           [0., 0., 0.],
           ...,
           [0., 0., 0.],
           [0., 0., 0.],
           [0., 0., 0.]])

    Nodes corresponding to the nodal rotations.

    >>> mapdl.mesh.nnum_all
    array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
    """

    def __init__(self, mapdl):
        """Initialize postprocessing instance"""
        from ansys.mapdl.core.mapdl import MapdlBase

        if not isinstance(mapdl, MapdlBase):  # pragma: no cover
            raise TypeError("Must be initialized using Mapdl instance")
        self._mapdl_weakref = weakref.ref(mapdl)

    @property
    def _mapdl(self):
        """Return the weakly referenced instance of MAPDL"""
        return self._mapdl_weakref()

    @supress_logging
    def __repr__(self):
        info = "PyMAPDL PostProcessing Instance\n"
        info += f"\tActive Result File:    {self.filename}\n"

        # If there is no result file, this fails.
        try:
            nsets = int(self.nsets)
        except MapdlRuntimeError as error:
            self._mapdl.logger.debug(
                f"Error when obtaining the number of sets:\n{error}"
            )
            nsets = "NA"

        info += f"\tNumber of result sets: {nsets}\n"
        info += f"\tCurrent load step:     {self.load_step}\n"
        info += f"\tCurrent sub step:      {self.sub_step}\n"

        if self._mapdl.parameters.routine == "POST1":
            try:
                nlist = self._mapdl.set("LIST")
            except MapdlRuntimeError as err:
                if (
                    "An error occurred while attempting to open the results file"
                    in str(err)
                ):
                    self._mapdl.logger.debug(
                        f"List of steps could not be obtained due to error:\n{err}"
                    )
                    nlist = "Results file is not available"
                else:
                    raise err

            info += "\n\n" + nlist
        else:
            info += "\n\nEnable routine POST1 to see a table of available results"

        return info

    @property
    def time_values(self) -> np.ndarray:
        """Return an array of the time values for all result sets.

        Returns
        -------
        numpy.ndarray
            Numpy array of the time values for all result sets.

        Examples
        --------
        Get all the time values after loading POST1.

        >>> mapdl.post1()
        >>> mapdl.post_processing.time_values
        [75.00054133588232,
         75.00081189985094,
         75.00121680412036,
         75.00574491751847,
         75.03939292229019,
         75.20949687626468]
        """
        with self._mapdl.run_as_routine("POST1"):
            list_rsp = self._mapdl.set("LIST")
        return np.genfromtxt(list_rsp.splitlines(), skip_header=3)[:, 1]

    @property
    def frequency_values(self) -> np.ndarray:
        """Return an array of the frequency values for all result sets.

        Returns
        -------
        numpy.ndarray
            Numpy array of the frequency values for all result sets.

        Examples
        --------
        Get all the time values after loading POST1.

        >>> mapdl.post1()
        >>> mapdl.post_processing.frequency_values
        array([ 220.,  240.,  260.,  280.,  300.,  320.,  340.,  360.,  380.,
        400.,  420.,  440.])
        """
        # Because in MAPDL is the same.
        return self.time_values

    @property
    def filename(self) -> str:
        """Return the current result file name without extension.

        Examples
        --------
        >>> mapdl.post_processing.filename
        'file'
        """
        response = self._mapdl.run("/INQUIRE, param, RSTFILE", mute=False)
        return response.split("=")[-1].strip()

    @property
    def nsets(self) -> int:
        """Number of data sets on result file.

        Examples
        --------
        Return the number of data sets in the result file.

        >>> mapdl.post_processing.nsets
        1
        """
        return int(self._mapdl.get_value("ACTIVE", item1="SET", it1num="NSET"))

    @property
    def load_step(self) -> int:
        """Current load step number

        Examples
        --------
        >>> mapdl.post1()
        >>> mapdl.set(2, 2)
        >>> mapdl.post_processing.load_step
        2
        """
        return int(self._mapdl.get_value("ACTIVE", item1="SET", it1num="LSTP"))

    @property
    def sub_step(self) -> int:
        """Current sub step number

        Examples
        --------
        >>> mapdl.post1()
        >>> mapdl.set(2, 2)
        >>> mapdl.post_processing.load_step
        2
        """
        return int(self._mapdl.get_value("ACTIVE", item1="SET", it1num="SBST"))

    @property
    def step(self) -> int:
        """Current step number

        Examples
        --------
        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.step
        2
        """
        sets = self._mapdl.set("LIST").to_array()
        ldstep = self.load_step
        substep = self.sub_step
        return sets[(sets[:, 2] == ldstep) & (sets[:, 3] == substep)][0, 0]

    @property
    def time(self) -> float:
        """Time associated with current result in the database.

        Examples
        --------
        Time of the current result of a modal analysis

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.time
        1.0
        """
        return self._mapdl.get_value("ACTIVE", item1="SET", it1num="TIME")

    @property
    def freq(self) -> float:
        """Freqneyc associated with current result in the database.

        Applicable for a Modal, harmonic or spectral analysis.

        Examples
        --------
        Natural frequency of the current result of a modal analysis

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.freq
        956.86239847
        """
        return self._mapdl.get_value("ACTIVE", item1="SET", it1num="FREQ")

    def nodal_values(self, item, comp="") -> np.ndarray:
        """Obtain the nodal values for a given item and component.

        This method uses :func:`Mapdl.get_array()<ansys.mapdl.core.Mapdl.get_array`

        Parameters
        ----------
        item : str
            Label identifying the item.
        comp : str, optional
            Component of the item if applicable.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the requested element values for the
            given item and component.

        Notes
        -----
        Please reference your Ansys help manual ``*VGET`` command tables
        for all the available ``*VGET`` values.
        """
        # using _ndof_rst instead of get_array because it is wrapped to check the rst.
        values = self._ndof_rst(item=item, it1num=comp)
        mask = self.selected_nodes
        try:
            return values[mask]
        except IndexError:  # pragma: no cover
            raise IndexError(
                "The number of selected nodes does not match the number of nodal results returned by MAPDL."
            )

    def element_values(self, item, comp="", option="AVG") -> np.ndarray:
        """Compute the element-wise values for a given item and component.

        This method uses :func:`Mapdl.get_etable()
        <ansys.mapdl.core.Mapdl.get_etable>` and returns a
        ``numpy.ndarray`` rather than storing it within MAPDL.

        Parameters
        ----------
        item : str
            Label identifying the item.  See the table below in the
            notes section.

        comp : str, optional
            Component of the item if applicable.  See the table below
            in the notes section.

        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        Returns
        -------
        numpy.ndarray
            Numpy array containing the requested element values for a
            given item and component for the currently selected elements.

        Notes
        -----
        This method returns values for the currently selected elements,
        consistent with the other postprocessing result methods. The
        underlying :func:`Mapdl.get_etable()
        <ansys.mapdl.core.Mapdl.get_etable>` method retrieves sequential
        element-number positions regardless of selection, so this method
        filters that output with :attr:`selected_elements`.

        This an incomplete table of element values available to this
        method.  For a full table, see `ETABLE
        <https://ansyshelp.ansys.com/Views/Secured/corp/v252/en/ans_cmd/Hlp_C_ETABLE.html>`_

        +------+---------------------+--------------------------------------+
        | Item | Comp                | Description                          |
        +------+---------------------+--------------------------------------+
        | U    | X, Y, Z             | X, Y, or Z structural displacement.  |
        +------+---------------------+--------------------------------------+
        | ROT  | X, Y, Z             | X, Y, or Z structural rotation.      |
        +------+---------------------+--------------------------------------+
        | TEMP |                     | Temperature.                         |
        +------+---------------------+--------------------------------------+
        | PRES |                     | Pressure.                            |
        +------+---------------------+--------------------------------------+
        | VOLT |                     | Electric potential.                  |
        +------+---------------------+--------------------------------------+
        | MAG  |                     | Magnetic scalar potential.           |
        +------+---------------------+--------------------------------------+
        | V    | X, Y, Z             | X, Y, or Z fluid velocity.           |
        +------+---------------------+--------------------------------------+
        | A    | X, Y, Z             | X, Y, or Z magnetic vector potential |
        +------+---------------------+--------------------------------------+
        | CONC |                     | Concentration.                       |
        +------+---------------------+--------------------------------------+
        | CURR |                     | Current.                             |
        +------+---------------------+--------------------------------------+
        | EMF  |                     | Electromotive force drop.            |
        +------+---------------------+--------------------------------------+
        | S    | X, Y, Z, XY, YZ, XZ | Component stress.                    |
        |      +---------------------+--------------------------------------+
        |      | 1, 2, 3             | Principal stress.                    |
        |      +---------------------+--------------------------------------+
        |      | INT                 | Stress intensity.                    |
        |      +---------------------+--------------------------------------+
        |      | EQV                 | Equivalent stress.                   |
        +------+---------------------+--------------------------------------+
        | EPEL | X, Y, Z, XY, YZ, XZ | Component elastic strain.            |
        |      +---------------------+--------------------------------------+
        |      | 1, 2, 3             | Principal elastic strain.            |
        |      +---------------------+--------------------------------------+
        |      | INT                 | Elastic strain intensity.            |
        |      +---------------------+--------------------------------------+
        |      | EQV                 | Elastic equivalent strain.           |
        +------+---------------------+--------------------------------------+
        | EPTH | X, Y, Z, XY, YZ, XZ | Component thermal strain.            |
        |      +---------------------+--------------------------------------+
        |      | 1, 2, 3             | Principal thermal strain.            |
        |      +---------------------+--------------------------------------+
        |      | INT                 | Thermal strain intensity.            |
        |      +---------------------+--------------------------------------+
        |      | EQV                 | Thermal equivalent strain.           |
        +------+---------------------+--------------------------------------+
        | EPPL | X, Y, Z, XY, YZ, XZ | Component plastic strain.            |
        |      +---------------------+--------------------------------------+
        |      | 1, 2, 3             | Principal plastic strain.            |
        |      +---------------------+--------------------------------------+
        |      | INT                 | Plastic strain intensity.            |
        |      +---------------------+--------------------------------------+
        |      | EQV                 | Plastic equivalent strain.           |
        +------+---------------------+--------------------------------------+
        | EPCR | X, Y, Z, XY, YZ, XZ | Component creep strain.              |
        |      +---------------------+--------------------------------------+
        |      | 1, 2, 3             | Principal creep strain.              |
        |      +---------------------+--------------------------------------+
        |      | INT                 | Creep strain intensity.              |
        |      +---------------------+--------------------------------------+
        |      | EQV                 | Creep equivalent strain.             |
        +------+---------------------+--------------------------------------+

        Examples
        --------
        Return the averaged element displacement in the X
        direction.

        >>> arr = mapdl.post_processing.element_values("U", "X")
        >>> arr
        array([1.07396154e-06, 3.15631730e-06, 5.12543515e-06, ...,
               5.41204700e-06, 3.33649806e-06, 1.13836132e-06])

        Return the maximum element X component stress.

        >>> arr = mapdl.post_processing.element_values("S", "X", "max")
        >>> arr
        array([-1.12618148, -0.93902147, -0.88121128, ...,  0.        ,
                0.        ,  0.        ])

        Return the minimum element thermal equivalent strain.

        >>> arr = mapdl.post_processing.element_values("EPTH", "EQV", "min")
        >>> arr
        array([0., 0., 0., ..., 0., 0., 0.])
        """
        return self._mapdl.get_etable(item, comp, option, mute=True)[
            self.selected_elements
        ]

    def plot_nodal_values(self, item, comp, show_node_numbering=False, **kwargs):
        """Plot nodal values

        Displays solution results as continuous element contours.

        Equivalent MAPDL command:

        * ``PLNSOL``

        Parameters
        ----------
        item : str
            Label identifying the item.  See the table below in the
            notes section.

        comp : str, optional
            Component of the item if applicable.  See the table below
            in the notes section.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the contact status for the selected elements.

        >>> mapdl.post_processing.plot_nodal_values(
        ...     "CONT", "STAT", scalar_bar_args={"title": "Contact status"}
        ... )
        """

        values = self.nodal_values(item=item, comp=comp)
        kwargs.setdefault(
            "scalar_bar_args", {"title": f"item: {item}\nComponent: {comp}"}
        )
        return self._plot_point_scalars(
            values, show_node_numbering=show_node_numbering, **kwargs
        )

    def plot_element_values(
        self, item, comp, option="AVG", show_elem_numbering=False, **kwargs
    ):
        """Plot element values.

        Displays the solution results as discontinuous element contours.

        Equivalent MAPDL command:

        * ``PLESOL``

        Parameters
        ----------
        item : str
            Label identifying the item.  See the table below in the
            notes section.

        comp : str, optional
            Component of the item if applicable.  See the table below
            in the notes section.

        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        show_elem_numbering : bool, optional
            Plot the element numbers of the elements.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the contact status for the selected elements.

        >>> mapdl.post_processing.plot_element_values(
        ...     "CONT", "STAT", scalar_bar_args={"title": "Contact status"}
        ... )
        """
        kwargs.setdefault(
            "scalar_bar_args", {"title": f"item: {item}\nComponent: {comp}"}
        )
        return self._plot_cell_scalars(
            self.element_values(item, comp, option),
            show_elem_numbering=show_elem_numbering,
            **kwargs,
        )

    def _result_meshes(self, surf, scalars, stitle, kund) -> list[dict]:
        """Return ``surf`` as plotter meshes, displaced and overlaid per ``kund`` unless it is ``None``."""
        meshes = [
            {
                "mesh": surf.copy(deep=False),
                "scalar_bar_args": {"title": stitle},
                "scalars": scalars,
            }
        ]
        if kund is None:
            return meshes

        node_id = surf["ansys_node_num"].astype(np.int32) - 1
        displacement = np.column_stack(
            [self._ndof_rst("U", comp)[node_id] for comp in "XYZ"]
        )
        dmult = self._mapdl.get_value("GRAPH", 1, "DSCALE", "DMULT")
        displaced = surf.copy()
        displaced.points = (
            surf.points
            + _dscale_factor(dmult, displacement, surf.length) * displacement
        )
        meshes[0]["mesh"] = displaced

        if kund == 1:
            meshes.append({"mesh": surf.copy(deep=False), "style": "wireframe"})
        elif kund == 2:
            meshes.append({"mesh": surf.extract_feature_edges()})
        return meshes

    @requires_package("ansys.tools.visualization_interface")
    def _plot_displaced_shape(self, kund, **kwargs):
        """Plot the selected elements on their displaced shape."""
        from ansys.mapdl.core.plotting.visualizer import MapdlPlotter

        with self._mapdl.save_selection:
            self._mapdl.nsle("s", "all")
            meshes = self._result_meshes(
                self._mapdl.mesh._surf, None, kwargs.pop("stitle", ""), kund
            )
            pl = MapdlPlotter()
            pl.plot(meshes, [], [], mapdl=self._mapdl, **kwargs)
        return pl.show(**kwargs)

    @requires_package("ansys.tools.visualization_interface")
    def _plot_point_scalars(
        self, scalars, show_node_numbering=False, kund=None, **kwargs
    ):
        """Plot point scalars"""
        if not scalars.size:
            raise MapdlRuntimeError(
                "Result unavailable.  Either the result has not been loaded "
                "with ``mapdl.set(step, sub_step)`` or the result does not "
                "exist within the result file."
            )

        from ansys.mapdl.core.plotting.visualizer import MapdlPlotter

        with self._mapdl.save_selection:
            mask = self.selected_nodes
            nodes_ids = self._mapdl.get_array("NODE", item1="NLIST")
            nodes_loc = self._mapdl.mesh.nodes

            # keep selected elements touching a selected node, then their nodes to avoid a segfault
            self._mapdl.esln("R", 0, return_mapdl_output=True)
            if not self._mapdl.get_value("ELEM", 0, "COUNT"):
                raise MapdlRuntimeError(
                    "No selected element is attached to a selected node, "
                    "so there is nothing to plot."
                )
            self._mapdl.nsle("A", "all", return_mapdl_output=True)

            all_scalars = np.zeros(mask.size)
            all_scalars[mask] = scalars

            # we can directly the node numbers as the array of selected
            # nodes will be a mask sized to the highest node index - 1
            surf = self._mapdl.mesh._surf  # problem here
            node_id = surf["ansys_node_num"].astype(np.int32) - 1
            all_scalars = all_scalars[node_id]

            meshes = self._result_meshes(
                surf, all_scalars, kwargs.pop("stitle", ""), kund
            )

            labels = []
            if show_node_numbering:
                labels = [{"points": nodes_loc, "labels": nodes_ids}]

            pl = MapdlPlotter()
            pl.plot(meshes, [], labels, mapdl=self, **kwargs)

        return pl.show(**kwargs)

    @requires_package("ansys.tools.visualization_interface")
    def _plot_cell_scalars(
        self, scalars, show_elem_numbering=False, kund=None, **kwargs
    ):
        """Plot cell scalars."""
        if not scalars.size:
            raise MapdlRuntimeError(
                "Result unavailable.  Either the result has not been loaded "
                "with ``mapdl.set(step, sub_step)`` or the result does not "
                "exist within the result file."
            )

        from ansys.mapdl.core.plotting.visualizer import MapdlPlotter

        with self._mapdl.save_selection:
            # Select nodes to avoid segfault
            self._mapdl.nsle("s", "all")

            # Getting mesh
            surf = self._mapdl.mesh._surf

            # as ``disp`` returns the result for all nodes/elems, we need all node/elem numbers
            # and to index to the output node numbers
            if hasattr(self._mapdl.mesh, "enum_all"):
                enum = self._mapdl.mesh.enum_all
            else:
                enum = self._all_enum

            #######################################################################
            # Bool operations
            # ===============
            # I'm going to explain this clearly because it can be confusing for the
            # future developers (me).
            # This explanation is based in scalars (`element_values`) NOT having the
            # full elements (selected and not selected) size.
            #
            # First, it's possible that there are duplicated element numbers,
            # in the surf object returned by Pyvista.
            # Therefore we need to get the unique values and a reverse index, to
            # later convert the MAPDL values to Pyvista values.
            uni, ridx = np.unique(surf["ansys_elem_num"], return_inverse=True)
            # which means that, uni is the id of mapdl elements in the polydata
            # object. These elements does not need to be in order, and there can be
            # duplicated!
            # Hence:
            # uni[ridx] = surf["ansys_elem_num"]
            #
            # Let's notice that:
            # * enum[self.selected_elements] is mapdl selected elements ids in MAPDL notation.
            #
            # Theoretical approach
            # --------------------
            # The theoretical approach will be using an intermediate array of the
            # size of the MAPDL total number of elements (we do not care about selected).
            #
            values = np.zeros(enum.shape)
            #
            # Then assign the MAPDL values for the selected element (scalars)
            #
            values[self.selected_elements] = scalars
            #
            # Because values are in order, but with python notation, then we can do:
            #
            surf_values = values[
                uni - 1
            ]  # -1 to set MAPDL element indexing to python indexing
            #
            # Then to account for the original Pyvista object:
            #
            surf_values = surf_values[ridx]
            #
            #######################################################################

            meshes = self._result_meshes(
                surf, surf_values, kwargs.pop("stitle", ""), kund
            )

            labels = []
            if show_elem_numbering:
                labels = [
                    {
                        "points": surf.cell_centers().points,
                        "labels": surf["ansys_elem_num"],
                    }
                ]
            pl = MapdlPlotter()
            pl.plot(meshes, [], labels, mapdl=self, **kwargs)
        return pl.show(**kwargs)

    @property
    @supress_logging
    def _all_enum(self):
        with self._mapdl.save_selection:
            self._mapdl.allsel()
            enum = self._mapdl.get_array("ELEM", item1="ELIST")

            # rerun if encountered weird edge case of negative first index.
            if enum[0] == -1:
                enum = self._mapdl.get_array("ELEM", item1="ELIST")

        return enum.astype(np.int32, copy=False)

    @property
    def _nsel(self):
        """Return the MAPDL formatted selected nodes array.

        -1 for unselected
        0 for undefined
        1 for selected
        """
        return self._ndof_rst("NSEL").astype(np.int8)

    @property
    def selected_nodes(self) -> np.ndarray:
        """Mask of the selected nodes.

        Examples
        --------
        The mask of the selected nodes.

        >>> mapdl.post_processing.selected_nodes
        array([False, False, False, ..., True, True, True])

        If you want the node numbers of the selected nodes.

        >>> mapdl.post_processing.selected_nodes.nonzero()[0] + 1
        array([1, 2, 3, 4, 5, 6, 7, 8, 9])
        """
        return self._nsel == 1

    @property
    def _esel(self):
        """Return the MAPDL formatted selected elements array.

        -1 for unselected
        0 for undefined
        1 for selected
        """
        return self._edof_rst("ESEL").astype(np.int8)

    @property
    def selected_elements(self) -> np.ndarray:
        """Mask of the selected elements.

        Examples
        --------
        >>> mapdl.post_processing.selected_elements
        array([False, False, False, ..., True, True, True])

        If you want the element numbers of the selected elements.

        >>> mapdl.post_processing.selected_elements.nonzero()[0] + 1
        array([1, 2, 3, 4, 5, 6, 7, 8, 9])
        """
        return self._esel == 1

    @check_result_loaded
    def _ndof_rst(self, item, it1num="", item2=""):
        """Nodal degree of freedom result using :func:`Mapdl.get_array()<ansys.mapdl.core.Mapdl.get_array`.

        Notes
        -----
        Item2 controls whether nodal-averaged results are
        used. Valid labels are:
        * ``AUTO`` - Use nodal-averaged results, if available. Otherwise
          use element-based
          results.
        * ``ESOL`` - Use element-based results only.
        * ``NAR`` - Use nodal-averaged results only.
        """
        values = self._mapdl.get_array("NODE", item1=item, it1num=it1num, item2=item2)
        if values.size == 0:  # pragma: no cover
            raise ValueError(
                f"The results obtained with '{item},{it1num},{item2}' are empty.\n"
                "You can check the MAPDL output by issuing:\n\n"
                f"mapdl.run('*vget,temp_array, node, , {item}, {it1num}, {item2}')"
            )
        else:
            return values

    @check_result_loaded
    def _edof_rst(self, item, it1num=""):
        """Element degree of freedom result"""
        return self._mapdl.get_array("ELEM", item1=item, it1num=it1num)

    def nodal_temperature(self) -> np.ndarray:
        """The nodal temperature of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, TEMP``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal temperature of the current
            result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Return the temperature of the current result.

        >>> mapdl.post_processing.nodal_temperature()
        array([0., 0., 0., ..., 0., 0., 0.])
        """
        return self.nodal_values("TEMP")

    def plot_nodal_temperature(self, show_node_numbering=False, **kwargs):
        """Plot nodal temperature of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal temperature for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_temperature()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_temperature(off_screen=True,
        ...                                              savefig='temp_1_2.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_temperature(smooth_shading=True)
        """
        kwargs.setdefault("scalar_bar_args", {"title": "Nodal\nTemperature"})
        return self._plot_point_scalars(
            self.nodal_temperature(),
            show_node_numbering=show_node_numbering,
            **kwargs,
        )

    def nodal_displacement(self, component="NORM") -> np.ndarray:
        """Nodal X, Y, or Z structural displacement.

        Equivalent MAPDL command:

        * ``PRNSOL, U, X``

        Parameters
        ----------
        component : str, optional
            Structural displacement component to retrieve.  Must be
            ``'X'``, ``'Y'``, ``'Z'``, ``'ALL'``, or ``'NORM'``.
            Defaults to ``'NORM'``.

        Returns
        -------
        numpy.ndarray
            Array containing the nodal structural displacement.

        Examples
        --------
        Displacement in the ``'X'`` direction for the current result.

        >>> mapdl.post_processing.nodal_displacement('X')
        array([1.07512979e-04, 8.59137773e-05, 5.70690047e-05, ...,
               5.70333124e-05, 8.58600402e-05, 1.07445726e-04])

        Displacement in all dimensions.

        >>> mapdl.post_processing.nodal_displacement('ALL')
        array([[ 1.07512979e-04,  6.05382076e-05, -1.64333622e-11],
               [ 8.59137773e-05,  7.88053970e-05, -1.93668243e-11],
               [ 5.70690047e-05,  1.23100157e-04, -1.04703715e-11],
               ...,
               [ 5.70333124e-05,  1.23023176e-04, -9.77598660e-12],
               [ 8.58600402e-05,  7.87561008e-05, -9.12531408e-12],
               [ 1.07445726e-04,  6.05003408e-05, -1.23634647e-11]])

        Nodes corresponding to the nodal displacements.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, DISP_TYPE)

        if component in ["NORM", "ALL"]:
            x = self.nodal_values("U", "X")
            y = self.nodal_values("U", "Y")
            z = self.nodal_values("U", "Z")
            disp = np.vstack((x, y, z))
            if component == "NORM":
                return np.linalg.norm(disp, axis=0)
            return disp.T

        return self.nodal_values("U", component)

    def plot_nodal_displacement(
        self, component="NORM", show_node_numbering=False, **kwargs
    ):
        """Plot nodal displacement.

        Parameters
        ----------
        component : str, optional
            Structural displacement component to retrieve.  Must be
            ``'X'``, ``'Y'``, ``'Z'``, or ``'NORM'``.  Defaults to
            ``'NORM'``.
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.
        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the normalized nodal displacement for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_displacement('NORM',
        ...                                               smooth_shading=True)

        Plot the x displacement without smooth shading with individual
        node numbering.

        >>> mapdl.post_processing.plot_nodal_displacement('X',
        ...                                               show_node_numbering=True)
        """
        if isinstance(component, str):
            if component.upper() == "ALL":
                raise ValueError(
                    '"ALL" not allowed in this context. Select a '
                    'single displacement component (e.g. "X")'
                )

        disp = self.nodal_displacement(component)
        kwargs.setdefault("scalar_bar_args", {"title": "%s Displacement" % component})
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_rotation(self, component="ALL") -> np.ndarray:
        """Nodal X, Y, or Z structural rotation.

        Equivalent MAPDL commands:

        * ``PRNSOL, ROT, X``
        * ``PRNSOL, ROT, Y``
        * ``PRNSOL, ROT, Z``

        Parameters
        ----------
        component : str, optional
            Structural rotational component to retrieve.  Must be
            ``'X'``, ``'Y'``, ``'Z'``, or ``'ALL'``.  Defaults to ``'ALL'``.

        Returns
        -------
        numpy.ndarray
            Numpy array with nodal X, Y, Z, or all structural rotations.

        Examples
        --------
        Nodal rotation in all dimensions for current result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_rotation('ALL')
        array([[0., 0., 0.],
               [0., 0., 0.],
               [0., 0., 0.],
               ...,
               [0., 0., 0.],
               [0., 0., 0.],
               [0., 0., 0.]])

        Nodes corresponding to the nodal rotations.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, ROT_TYPE)

        if component == "ALL":
            x = self.nodal_values("ROT", "X")
            y = self.nodal_values("ROT", "Y")
            z = self.nodal_values("ROT", "Z")
            return np.vstack((x, y, z)).T

        return self.nodal_values("ROT", component)

    def plot_nodal_rotation(self, component, show_node_numbering=False, **kwargs):
        """Plot nodal rotation.

        Parameters
        ----------
        component : str
            Structural rotation component to retrieve.  Must be
            ``'X'``, ``'Y'``, or ``'Z'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the x rotation without smooth shading with individual
        node numbering.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_rotation('X', show_node_numbering=True)
        """
        if isinstance(component, str):
            if component.upper() == "ALL":
                raise ValueError(
                    '"ALL" not allowed in this context. Select a '
                    'single component (e.g. "X")'
                )

        disp = self.nodal_rotation(component)
        kwargs.setdefault("scalar_bar_args", {"title": f"{component} Rotation"})
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def element_displacement(self, component="ALL", option="AVG") -> np.ndarray:
        """Return element displacement.

        One value per element.  Either minimum, maximum, or average of
        all nodes in each element.

        Equivalent MAPDL commands:

        * ``ETABLE,VALUES,U,X``
        * ``PRETAB,VALUES`` or ``*VGET,TMP,ELEM,1,ETAB,VALUES``

        Parameters
        ----------
        component : str, optional
            Structural displacement component to retrieve.  Must be
            ``"X"``, ``"Y"``, ``"Z"``, ``"ALL"`` or ``"NORM"``.  Defaults to
            ``"ALL"``.
        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        Examples
        --------
        Return the average element displacement for all components.

        >>> arr = mapdl.post_processing.element_displacement("ALL")
        >>> arr.shape
        (2080, 3)
        >>> arr
        array([[ 1.07396154e-06, -9.03608033e-06, -5.17768108e-12],
               [ 3.15631730e-06, -2.65527340e-05,  1.07714512e-11],
               [ 5.12543515e-06, -4.31175194e-05,  2.19929719e-12],
               ...,
               [ 5.41204700e-06, -4.80335719e-05,  7.75819589e-11],
               [ 3.33649806e-06, -2.96109417e-05,  1.44947535e-10],
               [ 1.13836132e-06, -1.01038096e-05,  6.95566641e-11]])
        """
        check_elem_option(option)
        component = component.upper()
        check_comp(component, DISP_TYPE)

        if component in ["ALL", "NORM"]:
            disp = np.vstack(
                (
                    self.element_values("U", "X", option),
                    self.element_values("U", "Y", option),
                    self.element_values("U", "Z", option),
                )
            ).T
            if component == "NORM":
                return np.linalg.norm(disp, axis=1)
            return disp

        return self.element_values("U", component, option)

    def plot_element_displacement(
        self,
        component="NORM",
        option="AVG",
        show_elem_numbering=False,
        **kwargs,
    ):
        """Plot element displacement.

        Parameters
        ----------
        component : str, optional
            Structural displacement component to retrieve.  Must be
            ``"X"``, ``"Y"``, ``"Z"``, or ``"NORM"``.

        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        show_elem_numbering : bool, optional
            Plot the element numbers of the elements.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the mean normalized element displacement for the first
        result in the "X" direction.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.plot_element_displacement(
        ...     "NORM",
        ...     option="AVG"
        ... )
        """
        if component.upper() == "ALL":
            raise ValueError(
                '"ALL" not allowed in this context. Select a '
                'single displacement component (e.g. "X" or "NORM")'
            )

        if component.upper() == "NORM":
            disp = np.linalg.norm(
                self.element_displacement("ALL", option=option), axis=1
            )
        else:
            disp = self.element_displacement(component, option=option)
        kwargs.setdefault(
            "scalar_bar_args", {"title": f"{component} Element Displacement"}
        )
        return self._plot_cell_scalars(
            disp, show_elem_numbering=show_elem_numbering, **kwargs
        )

    def element_stress(self, component, option="AVG") -> np.ndarray:
        """Return element component or principal stress.

        One value per element.  Either minimum, maximum, or average of
        all nodes in each element.

        Equivalent MAPDL commands:

        * ``ETABLE,VALUES,S,X``
        * ``PRETAB,VALUES`` or ``*VGET,TMP,ELEM,1,ETAB,VALUES``

        Parameters
        ----------
        component : str
            Element stress to retrieve.  One of the following:

            +---------------------+--------------------+
            | X, Y, Z, XY, YZ, XZ | Component stress.  |
            +---------------------+--------------------+
            | 1, 2, 3             | Principal stress.  |
            +---------------------+--------------------+
            | INT                 | Stress intensity.  |
            +---------------------+--------------------+
            | EQV                 | Equivalent stress  |
            +---------------------+--------------------+

        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        Returns
        -------
        numpy.ndarray
            Numpy array of stresses.

        Examples
        --------
        Return the average element component stress in the X direction.

        >>> arr = mapdl.post_processing.element_stress("X")
        >>> arr.shape
        (2080, 3)
        >>> arr
        array([-0.29351357, -0.37027832, -0.37340827, ...,  0.        ,
                0.        ,  0.        ])
        """
        if not isinstance(component, str):
            component = str(component)
        component = elem_check_inputs(component, option, STRESS_TYPES)
        return self.element_values("S", component, option)

    def plot_element_stress(
        self, component, option="AVG", show_elem_numbering=False, **kwargs
    ):
        """Plot element component or principal stress.

        One value per element.  Either minimum, maximum, or average of
        all nodes in each element.

        Parameters
        ----------
        component : str
          Element stress to retrieve.  One of the following:

          +---------------------+--------------------+
          | X, Y, Z, XY, YZ, XZ | Component stress.  |
          +---------------------+--------------------+
          | 1, 2, 3             | Principal stress.  |
          +---------------------+--------------------+
          | INT                 | Stress intensity.  |
          +---------------------+--------------------+
          | EQV                 | Equivalent stress  |
          +---------------------+--------------------+

        option : str, optional
          Option for storing element table data.  One of the
          following:

          * ``"MIN"`` : Store minimum element nodal value of the
            specified item component.
          * ``"MAX"`` : Store maximum element nodal value of the
            specified item component.
          * ``"AVG"`` : Store averaged element centroid value of the
            specified item component (default).
        show_elem_numbering : bool, optional
            Plot the element numbers of the elements.
        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the average element component stress in the X direction.

        >>> mapdl.post_processing.plot_element_stress("X")
        """
        component = str(component).upper()
        stress = self.element_stress(component, option=option)

        if component in COMPONENT_STRESS_TYPE:
            kwargs.setdefault(
                "scalar_bar_args",
                {"title": f"{component} Component Element Stress"},
            )
        elif component in ["1", "2", "3"]:
            kwargs.setdefault(
                "scalar_bar_args",
                {"title": f"{component} Principal Element Stress"},
            )
        elif component == "INT":
            kwargs.setdefault("scalar_bar_args", {"title": "Element Stress Intensity"})
        elif component == "EQV":
            kwargs.setdefault("scalar_bar_args", {"title": "Element Equivalent Stress"})

        return self._plot_cell_scalars(
            stress, show_elem_numbering=show_elem_numbering, **kwargs
        )

    def element_temperature(self, option="AVG") -> np.ndarray:
        """Return element temperature.

        One value per element.  Either minimum, maximum, or average of
        all nodes in each element.

        Equivalent MAPDL commands:

        * ``ETABLE,VALUES,TEMP``
        * ``PRETAB,VALUES`` or ``*VGET,TMP,ELEM,1,ETAB,VALUES``

        Parameters
        ----------
        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item (default).

        Examples
        --------
        Return the average element temperature.

        >>> arr = mapdl.post_processing.element_temperature()
        >>> arr.shape
        (2080, 3)
        >>> arr
        array([20., 20., 20., ..., 20., 20., 20.])
        """
        return self.element_values("TEMP", option=option)

    def plot_element_temperature(
        self, option="AVG", show_elem_numbering=False, **kwargs
    ):
        """Plot element temperature.

        One value per element.  Either minimum, maximum, or average of
        all nodes in each element.

        Parameters
        ----------
        option : str, optional
            Option for storing element table data.  One of the
            following:

            * ``"MIN"`` : Store minimum element nodal value of the
              specified item component.
            * ``"MAX"`` : Store maximum element nodal value of the
              specified item component.
            * ``"AVG"`` : Store averaged element centroid value of the
              specified item component (default).

        show_elem_numbering : bool, optional
            Plot the element numbers of the elements.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the average element temperature.

        >>> arr = mapdl.post_processing.plot_element_temperature()
        """
        scalars = self.element_temperature(option)

        return self._plot_cell_scalars(
            scalars, show_elem_numbering=show_elem_numbering, **kwargs
        )

    def nodal_pressure(self) -> np.ndarray:
        """The nodal pressure of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, PRES``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal pressure of the current
            result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Return the pressure of the current result.

        >>> mapdl.post_processing.nodal_pressure()
        array([0., 0., 0., ..., 0., 0., 0.])
        """
        return self.nodal_values("PRES")

    def plot_nodal_pressure(self, show_node_numbering=False, **kwargs):
        """Plot nodal pressure of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal pressure for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_pressure()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_pressure(off_screen=True,
        ...                                           savefig='temp_1_2.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_pressure(smooth_shading=True)
        """
        kwargs.setdefault("scalar_bar_args", {"title": "Nodal\nPressure"})
        return self._plot_point_scalars(
            self.nodal_pressure(),
            show_node_numbering=show_node_numbering,
            **kwargs,
        )

    def nodal_voltage(self) -> np.ndarray:
        """The nodal voltage of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, VOLT``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal voltage of the current
            result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Return the voltage of the current result.

        >>> mapdl.post_processing.nodal_voltage()
        array([0., 0., 0., ..., 0., 0., 0.])
        """
        return self.nodal_values("VOLT")

    def plot_nodal_voltage(self, show_node_numbering=False, **kwargs):
        """Plot nodal voltage of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal voltage for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_voltage()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_voltage(off_screen=True,
        ...                                          savefig='temp_1_2.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_voltage(smooth_shading=True)
        """
        kwargs.setdefault("scalar_bar_args", {"title": "Nodal\nVoltage"})
        return self._plot_point_scalars(
            self.nodal_voltage(),
            show_node_numbering=show_node_numbering,
            **kwargs,
        )

    def nodal_component_stress(self, component) -> np.ndarray:
        """Nodal component stress.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , S, X``
        * ``PRNSOL, S, COMP``

        Parameters
        ----------
        component : str
            Nodal component stress component to retrieve.  Must be
            ``'X'``, ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or
            ``'XZ'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal component stress for the
            selected ``component``.

        Examples
        --------
        Nodal stress in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_component_stress('X')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, COMPONENT_STRESS_TYPE)
        return self.nodal_values("S", component)

    def plot_nodal_component_stress(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal component stress.

        Parameters
        ----------
        component : str
            Nodal component stress component to plot.  Must be
            ``'X'``, ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or
            ``'XZ'``.
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.
        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the x nodal component stress for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_component_stress('X')
        """
        disp = self.nodal_component_stress(component)
        kwargs.setdefault("scalar_bar_args", {"title": f"{component} Nodal\nStress"})
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_principal_stress(self, component) -> np.ndarray:
        """Nodal principal stress.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , S, 1``
        * ``PRNSOL, S, PRIN``

        Parameters
        ----------
        component : str
            Nodal principal stress component to retrieve.  Must be
            ``'1'``, ``'2'``, or ``'3'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal principal stress.

        Examples
        --------
        Nodal stress in the S1 direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_principal_stress('1')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        if isinstance(component, int):
            component = str(component)
        component = check_comp(component, PRINCIPAL_TYPE)
        return self.nodal_values("S", component)

    def plot_nodal_principal_stress(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal principal stress.

        Parameters
        ----------
        component : str
            Nodal principal stress component to plot.  Must be
            ``'1'``, ``'2'``, or ``'3'``.
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.
        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal principal stress "1" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_principal_stress('1')
        """
        disp = self.nodal_principal_stress(component)
        kwargs.setdefault(
            "scalar_bar_args", {"title": f"{component} Nodal\nPrincipal Stress"}
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_stress_intensity(self) -> np.ndarray:
        """The nodal stress intensity of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, S, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal stress intensity of the
            current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Stress intensity for result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_stress_intensity()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("S", "INT")

    def plot_nodal_stress_intensity(self, show_node_numbering=False, **kwargs):
        """Plot the nodal stress intensity of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the stress intensity for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_stress_intensity()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_stress_intensity(off_screen=True,
        ...                                                   savefig='seqv_00.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_stress_intensity(smooth_shading=True)
        """
        scalars = self.nodal_stress_intensity()
        kwargs.setdefault("scalar_bar_args", {"title": "Nodal Stress\nIntensity"})
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_eqv_stress(self) -> np.ndarray:
        """The nodal equivalent stress of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, S, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal equivalent stress of the
            current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Equivalent stress for the current result.

        >>> mapdl.post_processing.nodal_eqv_stress()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Stress from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_eqv_stress()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("S", "EQV")

    def plot_nodal_eqv_stress(self, show_node_numbering=False, **kwargs):
        """Plot nodal equivalent stress of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the equivalent stress for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_eqv_stress()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_eqv_stress(off_screen=True,
        ...                                             savefig='seqv_00.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_eqv_stress(smooth_shading=True)
        """
        scalars = self.nodal_eqv_stress()
        kwargs.setdefault("scalar_bar_args", {"title": "Nodal Equivalent\nStress"})
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_total_component_strain(self, component) -> np.ndarray:
        """Total nodal component strain.

        Includes elastic, plastic, and creep strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPTO, X``
        * ``PRNSOL, EPTO, COMP``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'X'``, ``'Y'``, ``'Z'``,
            ``'XY'``, ``'YZ'``, or ``'XZ'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the total nodal component strain
            for the specified ``component``.

        Examples
        --------
        Total component strain in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_total_component_strain('X')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, COMPONENT_STRESS_TYPE)
        return self.nodal_values("EPTO", component)

    def plot_nodal_total_component_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal total component strain.

        Includes elastic, plastic, and creep strain.

        Parameters
        ----------
        component : str
            Nodal total component to plot.  Must be ``'X'``,
            ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or ``'XZ'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot total component strain in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.plot_nodal_total_component_strain('X')
        """
        disp = self.nodal_total_component_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": f"{component} Total Nodal\nComponent Strain"},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_total_principal_strain(self, component) -> np.ndarray:
        """Total nodal principal strain.

        Includes elastic, plastic, and creep strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPTO, 1``
        * ``PRNSOL, EPTO, PRIN``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'1'``, ``'2'``, or
            ``'3'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the total nodal principal strain
            for the specified ``component``.

        Examples
        --------
        Principal nodal strain in the S1 direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_total_principal_strain('1')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        if isinstance(component, int):
            component = str(component)
        component = check_comp(component, PRINCIPAL_TYPE)
        return self.nodal_values("EPTO", component)

    def plot_nodal_total_principal_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot total nodal principal strain.

        Includes elastic, plastic, and creep strain.

        Parameters
        ----------
        component : str
            Nodal principal strain component to plot.  Must be
            ``'1'``, ``'2'``, or ``'3'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal principal strain "1" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_total_principal_strain('1')
        """
        disp = self.nodal_total_principal_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Nodal\nPrincipal Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_total_strain_intensity(self) -> np.ndarray:
        """The total nodal strain intensity of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPTO, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the total nodal strain intensity
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Total strain intensity for result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_total_strain_intensity()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPEL", "INT")

    def plot_nodal_total_strain_intensity(self, show_node_numbering=False, **kwargs):
        """Plot the total nodal strain intensity of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the total strain intensity for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_total_strain_intensity()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_total_strain_intensity(off_screen=True,
        ...                                                         savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_total_strain_intensity()
        """
        scalars = self.nodal_total_strain_intensity()
        kwargs.setdefault("scalar_bar_args", {"title": "Total Nodal\nStrain Intensity"})
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_total_eqv_strain(self) -> np.ndarray:
        """The total nodal equivalent strain of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPTO, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the total nodal equivalent strain
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Total equivalent strain for the current result.

        >>> mapdl.post_processing.nodal_total_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Strain from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_total_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPTO", "EQV")

    def plot_nodal_total_eqv_strain(self, show_node_numbering=False, **kwargs):
        """Plot the total nodal equivalent strain of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the total equivalent strain for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_total_eqv_strain()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_total_eqv_strain(off_screen=True,
        ...                                                   savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_total_eqv_strain(smooth_shading=True)
        """
        scalars = self.nodal_total_eqv_strain()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Total Nodal\nEquivalent Strain"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_elastic_component_strain(self, component) -> np.ndarray:
        """Elastic nodal component strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPEL, X``
        * ``PRNSOL, EPEL, COMP``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'X'``, ``'Y'``, ``'Z'``,
            ``'XY'``, ``'YZ'``, or ``'XZ'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the elastic nodal component strain
            for the specified ``component``.

        Examples
        --------
        Elastic component strain in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_elastic_component_strain('X')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, COMPONENT_STRESS_TYPE)
        return self.nodal_values("EPEL", component)

    def plot_nodal_elastic_component_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal elastic component strain.

        Parameters
        ----------
        component : str
            Nodal elastic component to plot.  Must be ``'X'``,
            ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or ``'XZ'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal elastic component strain "X" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_elastic_component_strain('X')
        """
        disp = self.nodal_elastic_component_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Elastic Nodal\nComponent Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_elastic_principal_strain(self, component) -> np.ndarray:
        """Elastic nodal principal strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPEL, 1``
        * ``PRNSOL, EPEL, PRIN``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'1'``, ``'2'``, or
            ``'3'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the elastic nodal principal strain
            for the specified ``component``.

        Examples
        --------
        Principal nodal strain in the S1 direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_elastic_principal_strain('1')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        if isinstance(component, int):
            component = str(component)
        component = check_comp(component, PRINCIPAL_TYPE)
        return self.nodal_values("EPEL", component)

    def plot_nodal_elastic_principal_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot elastic nodal principal strain.

        Parameters
        ----------
        component : str
            Nodal principal strain component to plot.  Must be
            ``'1'``, ``'2'``, or ``'3'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal principal strain "1" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_elastic_principal_strain('1')
        """
        disp = self.nodal_elastic_principal_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Nodal\nPrincipal Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_elastic_strain_intensity(self) -> np.ndarray:
        """The elastic nodal strain intensity of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPEL, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the elastic nodal strain intensity
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Elastic strain intensity for result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_elastic_strain_intensity()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPEL", "INT")

    def plot_nodal_elastic_strain_intensity(self, show_node_numbering=False, **kwargs):
        """Plot the elastic nodal strain intensity of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the elastic strain intensity for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_elastic_strain_intensity()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_elastic_strain_intensity(off_screen=True,
        ...                                                           savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_elastic_strain_intensity()
        """
        scalars = self.nodal_elastic_strain_intensity()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Elastic Nodal\nStrain Intensity"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_elastic_eqv_strain(self) -> np.ndarray:
        """The elastic nodal equivalent strain of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPEL, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the elastic nodal equivalent strain
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Elastic equivalent strain for the current result.

        >>> mapdl.post_processing.nodal_elastic_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Strain from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_elastic_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPEL", "EQV")

    def plot_nodal_elastic_eqv_strain(self, show_node_numbering=False, **kwargs):
        """Plot the elastic nodal equivalent strain of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the elastic equivalent strain for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_elastic_eqv_strain()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_elastic_eqv_strain(off_screen=True,
        ...                                                     savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_elastic_eqv_strain(smooth_shading=True)
        """
        scalars = self.nodal_elastic_eqv_strain()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Elastic Nodal\nEquivalent Strain"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_plastic_component_strain(self, component) -> np.ndarray:
        """Plastic nodal component strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPPL, X``
        * ``PRNSOL, EPPL, COMP``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'X'``, ``'Y'``, ``'Z'``,
            ``'XY'``, ``'YZ'``, or ``'XZ'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the plastic nodal component strain
            for the specified ``component``.

        Examples
        --------
        Plastic component strain in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_plastic_component_strain('X')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, COMPONENT_STRESS_TYPE)
        return self.nodal_values("EPPL", component)

    def plot_nodal_plastic_component_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal plastic component strain.

        Parameters
        ----------
        component : str
            Nodal plastic component to plot.  Must be ``'X'``,
            ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or ``'XZ'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal plastic component strain "X" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_plastic_component_strain('X')
        """
        disp = self.nodal_plastic_component_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Plastic Nodal\nComponent Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_plastic_principal_strain(self, component) -> np.ndarray:
        """Plastic nodal principal strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPPL, 1``
        * ``PRNSOL, EPPL, PRIN``

        Parameters
        ----------
        component : str
            Component to retrieve.  Must be ``'1'``, ``'2'``, or
            ``'3'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the plastic nodal principal strain
            for the specified ``component``.

        Examples
        --------
        Principal nodal strain in the S1 direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_plastic_principal_strain('1')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        if isinstance(component, int):
            component = str(component)
        component = check_comp(component, PRINCIPAL_TYPE)
        return self.nodal_values("EPPL", component)

    def plot_nodal_plastic_principal_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot plastic nodal principal strain.

        Parameters
        ----------
        component : str
            Nodal principal strain component to plot.  Must be
            ``'1'``, ``'2'``, or ``'3'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal principal strain "1" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_plastic_principal_strain('1')
        """
        disp = self.nodal_plastic_principal_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Nodal\nPrincipal Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_plastic_strain_intensity(self) -> np.ndarray:
        """The plastic nodal strain intensity of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPPL, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the plastic nodal strain intensity
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Plastic strain intensity for result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_plastic_strain_intensity()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPPL", "INT")

    def plot_nodal_plastic_strain_intensity(self, show_node_numbering=False, **kwargs):
        """Plot the plastic nodal strain intensity of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the plastic strain intensity for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_plastic_strain_intensity()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_plastic_strain_intensity(off_screen=True,
        ...                                                           savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_plastic_strain_intensity()
        """
        scalars = self.nodal_plastic_strain_intensity()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Plastic Nodal\nStrain Intensity"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_plastic_eqv_strain(self) -> np.ndarray:
        """The plastic nodal equivalent strain of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPPL, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the plastic nodal equivalent strain
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Plastic equivalent strain for the current result.

        >>> mapdl.post_processing.nodal_plastic_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Strain from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_plastic_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPPL", "EQV")

    def plot_nodal_plastic_eqv_strain(self, show_node_numbering=False, **kwargs):
        """Plot the plastic nodal equivalent strain of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the plastic equivalent strain for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_plastic_eqv_strain()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_plastic_eqv_strain(off_screen=True,
        ...                                                     savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_plastic_eqv_strain(smooth_shading=True)
        """
        scalars = self.nodal_plastic_eqv_strain()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Plastic Nodal\nEquivalent Strain"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_thermal_component_strain(self, component) -> np.ndarray:
        """Thermal nodal component strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPTH, X``
        * ``PRNSOL, EPTH, COMP``

        Parameters
        ----------
        component : str, optional
            Component to retrieve.  Must be ``'X'``, ``'Y'``, ``'Z'``,
            ``'XY'``, ``'YZ'``, or ``'XZ'``.

        Returns
        -------
        numpy.ndarray
            Numpy array containing the thermal nodal component strain
            for the specified ``component``.

        Examples
        --------
        Thermal component strain in the X direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_thermal_component_strain('X')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        component = check_comp(component, COMPONENT_STRESS_TYPE)
        return self.nodal_values("EPTH", component)

    def plot_nodal_thermal_component_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot nodal thermal component strain.

        Parameters
        ----------
        component : str
            Nodal thermal component to plot.  Must be ``'X'``,
            ``'Y'``, ``'Z'``, ``'XY'``, ``'YZ'``, or ``'XZ'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal thermal component strain "X" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_thermal_component_strain('X')
        """
        disp = self.nodal_thermal_component_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": f"{component} Thermal Nodal\nComponent Strain"},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_thermal_principal_strain(self, component) -> np.ndarray:
        """Thermal nodal principal strain.

        Equivalent MAPDL commands:

        * ``*VGET, PARM, NODE, , EPTH, 1``
        * ``PRNSOL, EPTH, PRIN``

        Parameters
        ----------
        component : str, optional
            Component to retrieve.  Must be ``'1'``, ``'2'``, or
            ``'3'``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the thermal nodal principal strain
            for the specified ``component``.

        Examples
        --------
        Principal nodal strain in the S1 direction for the first result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 1)
        >>> mapdl.post_processing.nodal_thermal_principal_strain('1')
            array([0.60024621, 0.61625265, 0.65081825, ...,
                   0.        , 0.        , 0.        ])

        Corresponding nodes.

        >>> mapdl.mesh.nnum_all
        array([   1,    2,    3, ..., 7215, 7216, 7217], dtype=int32)
        """
        if isinstance(component, int):
            component = str(component)
        component = check_comp(component, PRINCIPAL_TYPE)
        return self.nodal_values("EPTH", component)

    def plot_nodal_thermal_principal_strain(
        self, component, show_node_numbering=False, **kwargs
    ):
        """Plot thermal nodal principal strain.

        Parameters
        ----------
        component : str
            Nodal principal strain component to plot.  Must be
            ``'1'``, ``'2'``, or ``'3'``.

        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal principal strain "1" for the second result set.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_thermal_principal_strain('1')
        """
        disp = self.nodal_thermal_principal_strain(component)
        kwargs.setdefault(
            "scalar_bar_args",
            {"title": "%s Nodal\nPrincipal Strain" % component},
        )
        return self._plot_point_scalars(
            disp, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_thermal_strain_intensity(self) -> np.ndarray:
        """The thermal nodal strain intensity of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPTH, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the thermal nodal strain intensity
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Thermal strain intensity for result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_thermal_strain_intensity()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPTH", "INT")

    def plot_nodal_thermal_strain_intensity(self, show_node_numbering=False, **kwargs):
        """Plot the thermal nodal strain intensity of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the thermal strain intensity for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_thermal_strain_intensity()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_thermal_strain_intensity(off_screen=True,
        ...                                                           savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_thermal_strain_intensity()
        """
        scalars = self.nodal_thermal_strain_intensity()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Thermal Nodal\nStrain Intensity"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_thermal_eqv_strain(self) -> np.ndarray:
        """The thermal nodal equivalent strain of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, EPTH, PRIN``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the thermal nodal equivalent strain
            of the current result.

        Notes
        -----
        The nodal results are averaged across all selected elements.
        Not all nodes will contain valid results (e.g. midside nodes),
        and those nodes will report a zero value.

        Elements that are not selected will not contribute to the
        averaged nodal values, and if a node's attached elements are
        all unselected, the node will report a zero value.

        Examples
        --------
        Thermal equivalent strain for the current result.

        >>> mapdl.post_processing.nodal_thermal_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Strain from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_thermal_eqv_strain()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("EPTH", "EQV")

    def plot_nodal_thermal_eqv_strain(self, show_node_numbering=False, **kwargs):
        """Plot the thermal nodal equivalent strain of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the thermal equivalent strain for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_thermal_eqv_strain()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_thermal_eqv_strain(off_screen=True,
        ...                                                     savefig='seqv_00.png')

        Subselect a single result type and plot those strain results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_thermal_eqv_strain(smooth_shading=True)
        """
        scalars = self.nodal_thermal_eqv_strain()
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Thermal Nodal\nEquivalent Strain"}
        )
        return self._plot_point_scalars(
            scalars, show_node_numbering=show_node_numbering, **kwargs
        )

    def nodal_contact_friction_stress(self) -> np.ndarray:
        """Nodal contact friction stress of the current result.

        Equivalent MAPDL command:

        * ``PRNSOL, CONT, SFRIC``

        Returns
        -------
        numpy.ndarray
            Numpy array containing the nodal contact friction stress
            of the current result.

        Examples
        --------
        Contact friction stress for the current result.

        >>> mapdl.post_processing.nodal_contact_friction_stress()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])

        Stress from result 2.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.nodal_contact_friction_stress()
        array([15488.84357602, 16434.95432337, 15683.2334295 , ...,
                   0.        ,     0.        ,     0.        ])
        """
        return self.nodal_values("CONT", "SFRIC")

    def plot_nodal_contact_friction_stress(self, show_node_numbering=False, **kwargs):
        """Plot the nodal contact friction stress of the current result.

        Parameters
        ----------
        show_node_numbering : bool, optional
            Plot the node numbers of surface nodes.

        **kwargs : dict, optional
            Keyword arguments passed to :class:`MapdlPlotter
            <ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`.

        Returns
        -------
        pyvista.plotting.renderer.CameraPosition
            Camera position from plotter.  Can be reused as an input
            parameter to use the same camera position for future
            plots.
            Only returned when ``return_cpos`` is ``True``.

        pyvista.Plotter
            PyVista Plotter. In this case, the plotter is not shown yet, so
            you can still edit it using PyVista Plotter methods.
            Only when ``return_plotter`` kwarg is ``True``.

        Notes
        -----
        If ``graphics_backend=GraphicsBackend.PYVISTA`` (default), this function uses
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>`
        You can pass key arguments to
        :class:`MapdlPlotter<ansys.mapdl.core.plotting.visualizer.MapdlPlotter>` using
        ``kwargs`` argument. For example, ``show_axes`` , ``background``, etc.

        Examples
        --------
        Plot the nodal contact friction stress for the second result.

        >>> mapdl.post1()
        >>> mapdl.set(1, 2)
        >>> mapdl.post_processing.plot_nodal_contact_friction_stress()

        Plot off screen and save a screenshot.

        >>> mapdl.post_processing.plot_nodal_contact_friction_stress(off_screen=True,
        ...                                                          savefig='seqv_00.png')

        Subselect a single result type and plot those stress results.

        >>> mapdl.esel('S', 'TYPE', vmin=1)
        >>> mapdl.post_processing.plot_nodal_contact_friction_stress(smooth_shading=True)
        """
        kwargs.setdefault(
            "scalar_bar_args", {"title": "Nodal Contact\nFriction Stress"}
        )
        return self._plot_point_scalars(
            self.nodal_contact_friction_stress(),
            show_node_numbering=show_node_numbering,
            **kwargs,
        )
