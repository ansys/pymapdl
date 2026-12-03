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


"""The plotting MAPDL core responsibility mixin."""

import os
import pathlib
import re
from shutil import copyfile, rmtree

# Subprocess is needed to start the backend. But
# the input is controlled by the library. Excluding bandit check.
from subprocess import DEVNULL, call  # nosec B404
import sys
import tempfile
from typing import Literal, Optional, TypeAlias
from warnings import warn

from ansys.mapdl.core.contexts.plotting import (
    _InteractivePlottingContext,
    _restore_plot_device,
)
from ansys.mapdl.core.errors import MapdlRuntimeError
from ansys.mapdl.core.misc import random_string, supress_logging
from ansys.mapdl.core.plotting import GraphicsBackend

from . import _CoreMixinBase

VALID_DEVICES = ["PNG", "TIFF", "VRML", "TERM", "CLOSE"]
VALID_DEVICES_LITERAL: TypeAlias = Literal["PNG", "TIFF", "VRML", "TERM", "CLOSE"]
VALID_FILE_TYPE_FOR_PLOT = VALID_DEVICES.copy()
VALID_FILE_TYPE_FOR_PLOT.remove("CLOSE")
VALID_FILE_TYPE_FOR_PLOT_LITERAL: TypeAlias = Literal["PNG", "TIFF", "VRML", "TERM"]
# Displays print ``WRITTEN TO FILE file000.png`` (or blank before ``- RASTER MODE.``
# right after switching from another device) on one line, not always the first;
# reject other devices' files (``file000.tif``) and ``SAVE``'s
# ``WRITTEN TO FILE NAME= file.db``.
PNG_IS_WRITTEN_TO_FILE = re.compile(
    r"WRITTEN[ \t]+TO[ \t]+FILE"
    r"(?:[ \t]+(?P<filename>\S+\.png)\b|[ \t]+-[ \t]+RASTER[ \t]+MODE|[ \t]*\r?$)",
    re.IGNORECASE | re.MULTILINE,
)
PLOT_COMMANDS = [
    # Single-frame display commands captured as Server Plot Screenshots.
    # Animations (AN*), plot settings (/PLO, PLCP, PLTI) and the Removed
    # EDFPLOT are deliberately excluded.
    # Commands with a Python override (APLO, EPLO, KPLO, LPLO, NPLO, VPLO,
    # CMPL) reach this list only on the MAPDL graphics backend; every other
    # command has no PyVista equivalent yet, so it always renders on MAPDL.
    "*VPL",
    "/REP",
    "APLO",
    "CMPL",
    "EPLO",
    "FSPL",
    "GPLO",
    "KPLO",
    "LAYP",
    "LPLO",
    "MDPL",
    "MPPL",
    "NPLO",
    "PLAS",
    "PLCA",
    "PLCF",
    "PLCH",
    "PLCI",
    "PLCK",
    "PLCR",
    "PLDI",
    "PLES",
    "PLET",
    "PLF2",
    "PLFA",
    "PLGE",
    "PLLS",
    "PLMA",
    "PLMC",
    "PLNE",
    "PLNS",
    "PLOR",
    "PLPA",  # PLPAGM, PLPATH
    "PLSE",
    "PLTR",
    "PLVA",
    "PLVE",
    "PLZZ",
    "PSDG",
    "SECP",
    "SPGR",
    "SPLO",
    "SUPL",
    "SVPL",
    "TBFP",
    "TBPL",
    "VPLO",
]


class _CorePlottingMixin(_CoreMixinBase):
    """Static responsibility mixin for the MAPDL core facade."""

    @property
    def _has_matplotlib(self):
        try:
            __import__("matplotlib")

            return True
        except ModuleNotFoundError:
            return False

    @property
    def _png_mode(self):
        """Returns True when MAPDL is set to write plots as png to file."""
        with self.force_output:
            return "PNG" in self.show(mute=False)

    @property
    def default_file_type_for_plots(self):
        """Default file type for plots.

        Use when device is not properly set, for instance when the device is closed.
        """
        return self._default_file_type_for_plots

    @default_file_type_for_plots.setter
    def default_file_type_for_plots(self, value: VALID_FILE_TYPE_FOR_PLOT_LITERAL):
        """Set default file type for plots.

        Used when device is not properly set, for instance when the device is closed.
        """
        if not isinstance(value, str) or value.upper() not in VALID_FILE_TYPE_FOR_PLOT:
            raise ValueError(f"'{value}' is not allowed as file output for plots.")
        self._default_file_type_for_plots = value.upper()  # type: ignore[assignment]

    @property
    def file_type_for_plots(self):
        """Returns the current file type for plotting."""
        if not self._file_type_for_plots:
            self._run("/show, PNG")
            self._file_type_for_plots = "PNG"
        return self._file_type_for_plots

    @file_type_for_plots.setter
    def file_type_for_plots(self, value: VALID_DEVICES_LITERAL):
        """Modify the current file type for plotting."""
        if isinstance(value, str) and value.upper() in VALID_DEVICES:
            self._run(
                f"/show, {value.upper()}"
            )  # To avoid recursion we need to use _run.
            self._file_type_for_plots = value.upper()  # type: ignore[assignment]
        else:
            raise ValueError(f"'{value}' is not allowed as file output for plots.")

    @property
    def graphics_backend(self) -> GraphicsBackend:
        """Returns current graphics backend."""
        return self._graphics_backend

    @graphics_backend.setter
    def graphics_backend(self, value: GraphicsBackend):
        """Set the graphics backend to be used."""
        self._graphics_backend = value

    def open_gui(
        self,
        include_result: bool | None = None,
        inplace: bool | None = None,
        exec_file: str | None = None,
    ):  # pragma: no cover
        """Save the existing database and open it up in the MAPDL GUI.

        Parameters
        ----------
        include_result : bool, optional
            Allow the result file to be post processed in the GUI.  It is
            ignored if ``inplace`` is ``True``.  By default, ``True``.

        inplace : bool, optional
            Open the GUI on the current MAPDL working directory, instead of
            creating a new temporary directory and coping the results files
            over there.  If ``True``, ignores ``include_result`` parameter. By
            default, this ``False``.

        exec_file: str, optional
            Path to the MAPDL executable. If not provided, it will try to obtain
            it using the `ansys.tools.common` package. If this package is not
            available, it will use the same executable as the current MAPDL
            instance.

        Examples
        --------
        >>> from ansys.mapdl.core import launch_mapdl
        >>> mapdl = launch_mapdl()

        Create a square area using keypoints.

        >>> mapdl.prep7()
        >>> mapdl.k(1, 0, 0, 0)
        >>> mapdl.k(2, 1, 0, 0)
        >>> mapdl.k(3, 1, 1, 0)
        >>> mapdl.k(4, 0, 1, 0)
        >>> mapdl.l(1, 2)
        >>> mapdl.l(2, 3)
        >>> mapdl.l(3, 4)
        >>> mapdl.l(4, 1)
        >>> mapdl.al(1, 2, 3, 4)

        Open up the gui.

        >>> mapdl.open_gui()

        Resume where you left off.

        >>> mapdl.et(1, 'MESH200', 6)
        >>> mapdl.amesh('all')
        >>> mapdl.eplot()
        """
        if not self._local:
            raise MapdlRuntimeError(
                "``open_gui`` can only be called from a local MAPDL instance."
            )

        include_result, inplace = self._resolve_open_gui_options(
            include_result, inplace
        )

        name = self.jobname
        run_dir = self._prepare_gui_run_dir(inplace)

        database_file = os.path.join(run_dir, f"{name}.db")
        if os.path.isfile(database_file) and not inplace:
            os.remove(database_file)

        # cache result file, version, and routine before closing
        resultfile = self._result_file
        version = self.version
        self._cache_routine()

        # finish, save and exit the server
        self.finish(mute=True)
        self.save(database_file, mute=True)

        # Exit and do not remove the temporary directory. This is backwards
        # compatible with CONSOLE and CORBA modes.
        remove_tmp = False
        if hasattr(self, "_remove_tmp"):
            remove_tmp = self._remove_tmp  # type: ignore[has-type]  # Set by _MapdlCore.__init__.
        self._remove_tmp = False
        self.exit()

        # copy result file to temp directory
        if (
            not inplace
            and include_result
            and self._result_file is not None
            and os.path.isfile(resultfile)
        ):
            copyfile(resultfile, os.path.join(run_dir, "%s.rst" % name))

        start_files = self._write_gui_start_files(run_dir, version)

        # issue system command to run ansys in GUI mode
        cwd = os.getcwd()
        os.chdir(run_dir)

        exec_file = self._resolve_gui_exec_file(exec_file)

        nproc = self._start_parm.get("nproc", 2)
        add_sw = self._start_parm.get("additional_switches", "")

        if inplace:
            warn(
                "MAPDL GUI has been opened using 'inplace' kwarg. "
                f"The changes you make will overwrite the files in {run_dir}."
            )
        add_sw = add_sw.split()

        # Ensure exec_file is a file
        try:
            pathlib.Path(exec_file).is_file()
        except FileNotFoundError:
            raise FileNotFoundError("The executable file for ANSYS was not found. ")

        exec_array = [
            f"{exec_file}",
            "-g",
            "-j",
            f"{name}",
            "-np",
            f"{nproc}",
            *add_sw,
        ]

        # exec_array is controlled by the library. Excluding bandit check.
        call(
            exec_array,
            stdout=DEVNULL,
            cwd=run_dir,
        )  # nosec B603

        # Going back
        os.chdir(cwd)

        # Clearing
        for start_file in start_files:
            os.remove(start_file)

        # reattach to a new session and reload database
        self._launch(self._start_parm)
        self.resume(database_file, mute=True)

        # restore remove tmp state
        self._remove_tmp = remove_tmp

    @staticmethod
    def _resolve_open_gui_options(
        include_result: bool | None, inplace: bool | None
    ) -> tuple[bool, bool]:
        """Validate and fill in the defaults of the ``open_gui`` options."""
        if inplace and include_result:
            raise ValueError(
                "'inplace' and 'include_result' kwargs are not compatible."
            )

        if include_result is None:
            include_result = not inplace

        return include_result, bool(inplace)

    def _prepare_gui_run_dir(self, inplace: bool) -> str:
        """Return the directory where the MAPDL GUI is started."""
        if inplace:
            return self._start_parm.get("run_location") or str(self.directory)

        run_dir = os.path.join(tempfile.gettempdir(), f"ansys_{random_string(10)}")

        # Sanity checks
        if os.path.isdir(run_dir):
            rmtree(run_dir)
        os.mkdir(run_dir)
        return run_dir

    @staticmethod
    def _write_gui_start_files(run_dir: str, version) -> list[str]:
        """Write the start files that make the GUI resume the database."""
        # some versions of ANSYS just look for "start.ans" when starting
        start_files = [
            os.path.join(run_dir, f"start{version}.ans"),
            os.path.join(run_dir, "start.ans"),
        ]
        for start_file in start_files:
            with open(start_file, "w") as f:
                f.write("RESUME\n")
        return start_files

    def _resolve_gui_exec_file(self, exec_file: str | None) -> str:
        """Return the MAPDL executable used to open the GUI."""
        # lazy load here to avoid circular import
        from ansys.mapdl.core import _HAS_ATC

        if not exec_file:
            if _HAS_ATC:
                from ansys.mapdl.core import get_mapdl_path

                exec_file_ = get_mapdl_path(allow_input=False)
            else:
                exec_file_ = None

            exec_file = self._start_parm.get("exec_file", exec_file_)

        if not exec_file:
            raise MapdlRuntimeError(
                "The path to the MAPDL executable was not found. "
                "Please set it using the 'exec_file' parameter when "
                "launching MAPDL."
            )
        return exec_file

    @supress_logging
    def _enable_interactive_plotting(self, pixel_res: int = 1600):
        """Enables interactive plotting.  Requires matplotlib

        Parameters
        ----------
        pixel_res : int
            Pixel resolution.  Valid values are from 256 to 2400.
            Lowering the pixel resolution produces a "fuzzier" image.
            Increasing the resolution produces a "sharper" image but
            takes longer to render.
        """
        return _InteractivePlottingContext(self, pixel_res)

    def is_png_found(self, text: str) -> bool:
        return bool(PNG_IS_WRITTEN_TO_FILE.search(text))

    def _restore_plot_device(
        self,
        previous_device: VALID_FILE_TYPE_FOR_PLOT_LITERAL,
        primary_exception: Optional[BaseException],
        *,
        use_property: bool = False,
    ) -> None:
        return _restore_plot_device(
            self,
            previous_device,
            primary_exception,
            use_property=use_property,
        )

    def _get_plot_name(self, text: str) -> str:
        """Return the local path of the PNG that MAPDL reported in ``text``."""
        self._log.debug(f"Output from terminal used to find plot name: {text}")

        match = PNG_IS_WRITTEN_TO_FILE.search(text)
        # flush graphics writer
        previous_device = self.file_type_for_plots
        try:
            self.show("CLOSE", mute=True)
            filename = self._screenshot_path(match and match["filename"])
        finally:
            self._restore_plot_device(
                previous_device,
                primary_exception=sys.exc_info()[1],
            )
        self._log.debug(f"Screenshot at: {filename}")

        if os.path.isfile(filename):
            return filename
        else:  # pragma: no cover
            raise MapdlRuntimeError(f"Unable to find screenshot at {filename}")

    def _display_plot(self, filename: str) -> None:
        """Display the last generated plot (*.png) from MAPDL"""
        import matplotlib.image as mpimg

        def in_ipython():
            # from scooby.in_ipython
            # to avoid dependency here. IPython defines ``__IPYTHON__`` as a
            # builtin.
            import builtins

            return hasattr(builtins, "__IPYTHON__")

        self._log.debug("A screenshot file has been found.")
        img = mpimg.imread(filename)
        if self._show_matplotlib_figures:
            import matplotlib.pyplot as plt

            self._log.debug("Using Matplotlib to plot")
            fig, ax = plt.subplots()
            try:
                ax.imshow(img)
                ax.axis("off")
                plt.show()  # consider in-line plotting
            finally:
                plt.close(fig)
        elif in_ipython():
            from IPython.display import display
            from matplotlib.figure import Figure

            self._log.debug("Using ipython")
            # A pyplot-free ``Figure`` never starts a GUI backend such as TkAgg.
            fig = Figure()
            ax = fig.subplots()
            ax.imshow(img)
            ax.axis("off")
            display(fig)

    def _download_plot(
        self, filename: str, plot_name: str, default_name: str = "plot"
    ) -> str:
        """Copy the temporary download plot to the working directory."""
        if isinstance(plot_name, str):
            provided = True
            path_ = pathlib.Path(plot_name)
            if path_.is_dir() or path_.suffix == "":
                plot_name = f"{default_name}.png"
                plot_stem = default_name
                plot_ext = ".png"
                plot_path = str(path_)
            else:
                plot_name = path_.name
                plot_stem = path_.stem
                plot_ext = path_.suffix
                plot_path = str(path_.parent)
                if not plot_path or plot_path == ".":
                    plot_path = os.getcwd()

        elif isinstance(plot_name, bool):
            provided = False
            plot_name = f"{default_name}.png"
            plot_stem = default_name
            plot_ext = ".png"
            plot_path = os.getcwd()
        else:  # pragma: no cover
            raise ValueError("Only booleans and str are allowed.")

        id_ = 0
        plot_path_ = os.path.join(plot_path, plot_name)
        while os.path.exists(plot_path_) and not provided:
            id_ += 1
            plot_path_ = os.path.join(plot_path, f"{plot_stem}_{id_}{plot_ext}")
        copyfile(filename, plot_path_)

        self._log.debug(
            f"Copy plot file from temp directory to working directory as: {plot_path}"
        )
        if provided:
            return plot_path_
        else:
            return os.path.basename(plot_path_)

    def _screenshot_path(self, target_name: Optional[str] = None) -> str:
        """Return the local path of ``target_name`` or of the latest jobname PNG."""
        name = self._pick_screenshot_name(os.listdir(self.directory), target_name)
        return os.path.join(self.directory, name)

    def _pick_screenshot_name(
        self, filenames: list[str], target_name: Optional[str]
    ) -> str:
        """Pick ``target_name`` if listed, else the highest ``<jobname><digits>.png``."""
        if target_name and os.path.basename(target_name) in filenames:
            return os.path.basename(target_name)

        jobname = self.jobname
        candidates = [
            name
            for name in filenames
            if name.startswith(jobname) and name.endswith(".png")
        ]
        numbered = re.compile(rf"{re.escape(jobname)}(\d+)\.png")
        numbered_pngs = [
            (int(m[1]), m[0]) for name in candidates if (m := numbered.fullmatch(name))
        ]
        if numbered_pngs:
            return max(numbered_pngs)[1]
        if candidates:
            return max(candidates)
        raise MapdlRuntimeError(
            f"No '{jobname}*.png' screenshot found in the MAPDL working directory."
        )

    def screenshot(
        self, savefig: Optional[str] = None, default_name: str = "mapdl_screenshot"
    ) -> str | None:
        """Take an MAPDL screenshot and show it in a popup window.

        Parameters
        ----------
        savefig : str, optional
            Name of or path to the screenshot file.
            The default is ``None``, in which case the screenshot is displayed
            instead of saved.
        default_name : str, optional
            File stem used when ``savefig`` is ``True`` or a directory.
            The default is ``"mapdl_screenshot"``.

        Returns
        -------
        str | None
            Returns the file name if ``savefig`` is provided. Otherwise, it returns None.

        Raises
        ------
        MapdlRuntimeError
            If MAPDL does not report writing a PNG file, for example because
            the graphics device is not ``FULL``.
        FileNotFoundError
            If the path given in the ``savefig`` parameter is not found or is not consistent.
        ValueError
            If given a wrong type for the ``savefig`` parameter.

        Warns
        -----
        UserWarning
            If the preceding plot command did not write a PNG file.

        Notes
        -----
        MAPDL display commands without a PyVista equivalent, such as
        ``PLDISP``, retrieve their image the same way. Each call runs two ``/SHOW``
        commands, lists the working directory, and reads the image, plus a
        download when MAPDL is remote. To skip this cost, run the commands in
        :attr:`Mapdl.non_interactive <ansys.mapdl.core.Mapdl.non_interactive>`
        and read :attr:`Mapdl.last_response <ansys.mapdl.core.Mapdl.last_response>`
        afterwards, or pass ``mute=True`` if you need no output at all.

        Examples
        --------
        Save the current display to a PNG file.

        >>> mapdl.eplot(graphics_backend=GraphicsBackend.MAPDL)
        >>> path = mapdl.screenshot(savefig="elements.png")
        """
        text = self._replot_as_png()
        if not self.is_png_found(text):
            raise MapdlRuntimeError(
                "Unable to find plotted file in MAPDL command output. "
                "One possible reason is that the graphics device is not correct. "
                "Please check you are using FULL graphics device. "
                "For example:\n"
                ">>> mapdl.graphics('FULL')"
                f"\nThe text output from MAPDL is:\n{text}"
            )
        return self._save_or_display_plot(text, savefig, default_name)

    def _screenshot_from_output(
        self, output: str, savefig: Optional[str], default_name: str
    ) -> str | None:
        """Save or display the PNG that a plot command reported in ``output``.

        The output is passed in rather than stored on the instance, so
        concurrent plot commands cannot read each other's output.
        """
        text = output
        found = self.is_png_found(text)
        if not found and self.file_type_for_plots != "PNG":
            text = self._replot_as_png()
            found = self.is_png_found(text)
        if not found:
            warn(
                "The plot command did not write a PNG plot. "
                f"The text output from MAPDL is:\n{output}",
                UserWarning,
            )
            return None
        return self._save_or_display_plot(text, savefig, default_name)

    def _save_or_display_plot(
        self, text: str, savefig: Optional[str], default_name: str
    ) -> str | None:
        """Save or display the PNG that MAPDL reported in ``text``."""
        file_name = self._get_plot_name(text)

        if savefig:
            return self._download_plot(file_name, savefig, default_name=default_name)
        elif self._has_matplotlib:
            self._display_plot(file_name)
        else:
            self._log.debug("Since matplolib is not installed, images are not shown.")

    def _replot_as_png(self) -> str:
        """Redraw the last display on the ``PNG`` device and return MAPDL's output."""
        previous_device = self.file_type_for_plots
        try:
            self.show("PNG")
            # Raw ``_run`` so ``/REP`` in ``PLOT_COMMANDS`` cannot recurse here.
            text = self._run("/REPLOT,", mute=False)
            if not self.ignore_errors:
                self._raise_errors(text)
            return text
        finally:
            self._restore_plot_device(
                previous_device,
                primary_exception=sys.exc_info()[1],
            )
