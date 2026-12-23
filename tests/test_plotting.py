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

"""Unit tests regarding plotting."""

from contextlib import nullcontext
import os
from unittest.mock import MagicMock, patch
import warnings

import numpy as np
import pytest

from conftest import has_dependency, requires

if not has_dependency("pyvista"):
    pytest.skip(
        allow_module_level=True, reason="Skipping because 'pyvista' is not installed"
    )


from ansys.mapdl.core.errors import ComponentDoesNotExits, MapdlRuntimeError
from ansys.mapdl.core.plotting import GraphicsBackend
from ansys.mapdl.core.plotting.visualizer import MapdlPlotter, MapdlPlotterBackend

FORCE_LABELS = [["FX", "FY", "FZ"], ["HEAT"], ["CHRG"]]
DISPL_LABELS = [["UX", "UY", "UZ"], ["TEMP"], ["VOLT"]]
ALL_LABELS = FORCE_LABELS.copy()
ALL_LABELS.extend(DISPL_LABELS)


def _get_picking_right_clicking_observer(pl):
    """Return the right-clicking observer, compatible with PyVista <0.48 and >=0.48."""
    if hasattr(pl, "_picking_right_clicking_observer"):
        return pl._picking_right_clicking_observer
    if hasattr(pl, "picking") and hasattr(
        pl.picking, "_picking_right_clicking_observer"
    ):
        return pl.picking._picking_right_clicking_observer
    return None


@pytest.fixture
def boundary_conditions_example(mapdl, cleared):
    mapdl.et("", 189)

    mapdl.n(1, 0, 0, 0)
    mapdl.n(2, 1, 0, 0)
    mapdl.n(3, 2, 0, 0)
    mapdl.n(4, 0, 0, 1)
    mapdl.n(5, 1, 0, 1)
    mapdl.n(6, 2, 0, 1)

    mapdl.nsel("s", "node", "", 1)
    mapdl.f("all", "FX", 0)
    mapdl.nsel("s", "node", "", 2)
    mapdl.f("all", "FY", 0)
    mapdl.nsel("s", "node", "", 3)
    mapdl.f("all", "FZ", 0)

    mapdl.nsel("s", "node", "", 4)
    mapdl.d("all", "UX", 0)
    mapdl.nsel("s", "node", "", 5)
    mapdl.d("all", "UY", 0)
    mapdl.nsel("s", "node", "", 6)
    mapdl.d("all", "UZ", 0)

    mapdl.n(7, 0, 1, 0)
    mapdl.n(8, 1, 1, 0)
    mapdl.n(9, 2, 1, 0)
    mapdl.n(10, 0, 2, 0)
    mapdl.n(11, 1, 2, 0)
    mapdl.n(12, 2, 2, 0)

    mapdl.nsel("s", "node", "", 7)
    mapdl.f("all", "FX", 10)
    mapdl.nsel("s", "node", "", 8)
    mapdl.f("all", "FY", 20)
    mapdl.nsel("s", "node", "", 9)
    mapdl.f("all", "FZ", 30)

    mapdl.nsel("s", "node", "", 10)
    mapdl.d("all", "UX", 20)
    mapdl.nsel("s", "node", "", 11)
    mapdl.d("all", "UY", 20)
    mapdl.nsel("s", "node", "", 12)
    mapdl.d("all", "UZ", 20)

    mapdl.nsel("all")


@pytest.fixture
def block_example_coupled(mapdl, cleared):
    mapdl.et(1, 226)
    mapdl.keyopt(1, 1, 1011)  # Thermal-Piezoelectric

    # Disp
    # UX, UY, UZ,
    # TEMP, VOLT

    # Force
    # FX, FY, FZ,
    # HEAT, CHRG
    mapdl.n(1, 0, 0, 0)
    mapdl.n(2, 1, 0, 0)
    mapdl.n(3, 2, 0, 0)


def check_geometry(mapdl, function):
    def selection():
        geometry = mapdl.geometry
        return [
            geometry.knum,
            geometry.lnum,
            geometry.anum,
            geometry.vnum,
            geometry.get_keypoints(return_as_array=True, return_ids_in_array=True),
        ]

    before = selection()
    out = function()

    for prev, new in zip(before, selection()):
        np.testing.assert_allclose(prev, new)

    return out


def test_plot_empty_mesh(mapdl, cleared):
    with pytest.warns(UserWarning):
        mapdl.nplot()

    with pytest.warns(UserWarning):
        mapdl.eplot()


def test_download_file_with_vkt_false(mapdl, cube_solve, tmpdir):
    # Testing basic behaviour
    with patch.object(mapdl, "_graphics_backend", GraphicsBackend.MAPDL):
        mapdl.eplot(savefig="myfile.png")
        assert os.path.exists("myfile.png")
        ti_m = os.path.getmtime("myfile.png")

        # Testing overwriting
        mapdl.eplot(savefig="myfile.png")
        assert not os.path.exists("myfile_1.png")
        assert os.path.getmtime("myfile.png") != ti_m  # file has been modified.
        os.remove("myfile.png")

        # Testing update name when file exists.
        mapdl.eplot(savefig=True)
        assert os.path.exists("plot.png")

        mapdl.eplot(savefig=True)
        assert os.path.exists("plot_1.png")

        os.remove("plot.png")
        os.remove("plot_1.png")

        # Testing full path for downloading
        plot_ = os.path.join(tmpdir, "myplot.png")
        mapdl.eplot(savefig=plot_)
        assert os.path.exists(plot_)

        plot_ = os.path.join(tmpdir, "myplot.png")
        mapdl.eplot(savefig=plot_)
        assert os.path.exists(plot_)


@pytest.mark.parametrize(
    "method",
    [
        "kplot",
        "lplot",
        "aplot",
        "vplot",
        "nplot",
        "eplot",
    ],
)
def test_plots_no_vtk(mapdl, cube_solve, method):
    _ = getattr(mapdl, method)(graphics_backend=GraphicsBackend.MAPDL)


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_kplot(cleared, mapdl, tmpdir, backend):
    mapdl.k("", 0, 0, 0)
    mapdl.k("", 1, 0, 0)
    mapdl.k("", 1, 1, 0)
    mapdl.k("", 0, 1, 0)

    filename = str(tmpdir.mkdir("tmpdir").join("tmp.png"))
    cpos = mapdl.kplot(graphics_backend=backend, savefig=filename)
    if backend == GraphicsBackend.MAPDL:
        assert isinstance(cpos, str)
    else:
        assert cpos is None

    assert os.path.isfile(filename)


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_lplot(cleared, mapdl, tmpdir, backend):
    k0 = mapdl.k("", 0, 0, 0)
    k1 = mapdl.k("", 1, 0, 0)
    k2 = mapdl.k("", 1, 1, 0)
    k3 = mapdl.k("", 0, 1, 0)
    mapdl.l(k0, k1)
    mapdl.l(k1, k2)
    mapdl.l(k2, k3)
    mapdl.l(k3, k0)

    filename = str(tmpdir.mkdir("tmpdir").join("tmp.png"))
    cpos = mapdl.lplot(
        graphics_backend=backend, show_keypoint_numbering=True, savefig=filename
    )
    if backend == GraphicsBackend.MAPDL:
        assert isinstance(cpos, str)
    else:
        assert cpos is None

    assert os.path.isfile(filename)


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_lplot_backend(cleared, mapdl, backend):
    mapdl.l(mapdl.k("", 0, 0, 0), mapdl.k("", 1, 0, 0))
    with (
        patch("ansys.mapdl.core.plotting.visualizer.MapdlPlotter") as pv_plotter,
        patch.object(mapdl, "_screenshot_from_output") as mapdl_plot,
    ):
        mapdl.lplot(graphics_backend=backend)

    uses_mapdl = backend is GraphicsBackend.MAPDL
    assert mapdl_plot.called is uses_mapdl
    assert pv_plotter.called is not uses_mapdl


def test_aplot(cleared, mapdl):
    k0 = mapdl.k("", 0, 0, 0)
    k1 = mapdl.k("", 1, 0, 0)
    k2 = mapdl.k("", 1, 1, 0)
    k3 = mapdl.k("", 0, 1, 0)
    l0 = mapdl.l(k0, k1)
    l1 = mapdl.l(k1, k2)
    l2 = mapdl.l(k2, k3)
    l3 = mapdl.l(k3, k0)
    mapdl.al(l0, l1, l2, l3)
    mapdl.aplot(show_area_numbering=True)
    mapdl.aplot(color_areas=True, show_lines=True, show_line_numbering=True)

    mapdl.aplot(quality=10)
    mapdl.aplot(quality=1)


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_aplot_backend(cleared, mapdl, backend):
    mapdl.rectng(0, 1, 0, 1)
    with (
        patch("ansys.mapdl.core.plotting.visualizer.MapdlPlotter") as pv_plotter,
        patch.object(mapdl, "_screenshot_from_output") as mapdl_plot,
    ):
        mapdl.aplot(graphics_backend=backend)

    uses_mapdl = backend is GraphicsBackend.MAPDL
    assert mapdl_plot.called is uses_mapdl
    assert pv_plotter.called is not uses_mapdl


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_vplot(cleared, mapdl, backend):
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.vplot(graphics_backend=backend, color_areas=True)


@pytest.mark.parametrize("nnum", [True, False])
@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_nplot(cleared, mapdl, nnum, backend):
    mapdl.n(1, 0, 0, 0)
    mapdl.n(11, 10, 0, 0)
    mapdl.fill(1, 11, 9)
    mapdl.nplot(graphics_backend=backend, nnum=nnum, background="w", color="k")


def test_eplot(mapdl, make_block):
    mapdl.eplot(show_node_numbering=True, background="w", color="b")


@pytest.mark.parametrize(
    "backend", [GraphicsBackend.PYVISTA, GraphicsBackend.MAPDL, None]
)
def test_eplot_backend(mapdl, make_block, backend):
    with (
        patch("ansys.mapdl.core.plotting.visualizer.MapdlPlotter") as pv_plotter,
        patch.object(mapdl, "_screenshot_from_output") as mapdl_plot,
    ):
        mapdl.eplot(graphics_backend=backend)

    uses_mapdl = backend is GraphicsBackend.MAPDL
    assert mapdl_plot.called is uses_mapdl
    assert pv_plotter.called is not uses_mapdl


def test_aplot_keeps_mesh(mapdl, make_block):
    init_elem = mapdl.mesh.n_elem
    mapdl.aplot()
    mapdl.eplot()
    assert mapdl.mesh.n_elem == init_elem


def test_eplot_savefig(mapdl, make_block, tmpdir):
    filename = str(tmpdir.mkdir("tmpdir").join("tmp.png"))
    mapdl.eplot(
        background="w",
        show_edges=True,
        smooth_shading=True,
        window_size=[1920, 1080],
        savefig=filename,
    )
    assert os.path.isfile(filename)


@pytest.mark.parametrize(
    "field", ["UX", "UY", "UZ", "FX", "FY", "FZ", "TEMP", "HEAT", "VOLT", "CHRG"]
)
@pytest.mark.parametrize("magnitude", [0, 50, 500])
def test_single_glyph(mapdl, cleared, field, magnitude, verify_image_cache):
    mapdl.et(1, 226)
    mapdl.keyopt(1, 1, 1011)  # Thermal-Piezoelectric
    mapdl.n(1, 0, 0, 0)

    if field in [x for group in DISPL_LABELS for x in group]:
        func = getattr(mapdl, "d")
    else:
        func = getattr(mapdl, "f")

    func(1, field, magnitude)

    if magnitude > 0:
        mapdl.n(2, 1, 0, 0)
        func(2, field, magnitude * 2)

    if magnitude > 50:
        mapdl.n(3, 2, 0, 0)
        func(3, field, magnitude * 10)

    mapdl.allsel()

    p = mapdl.nplot(
        plot_bc=True,
        # point_size=max(magnitude, 10),
        # render_points_as_spheres=True,
        plot_bc_legend=True,
        plot_bc_labels=True,
        title="",
    )


@pytest.mark.parametrize("return_plotter", [True, False])
@pytest.mark.parametrize("plot_bc_legend", [True, False])
@pytest.mark.parametrize("plot_bc_labels", [True, False])
def test_bc_plot_options(
    mapdl,
    boundary_conditions_example,
    verify_image_cache,
    return_plotter,
    plot_bc_legend,
    plot_bc_labels,
    bc_labels_font_size=50,
):

    if plot_bc_legend or plot_bc_labels:
        # The legend and labels generate highly variance than other tests
        verify_image_cache.high_variance_test = True

    p = mapdl.nplot(
        return_plotter=return_plotter,
        plot_bc=True,
        plot_bc_legend=plot_bc_legend,
        plot_bc_labels=plot_bc_labels,
        title="",
    )

    if return_plotter:
        assert isinstance(p, MapdlPlotter)
        p.show()
    else:
        assert p is None


@pytest.mark.parametrize("field", ALL_LABELS)
@pytest.mark.parametrize(
    "loads", [[0, 0, 0], [10, 10, 10], [10, 20, 30], [10, 100, 1000]]
)
def test_bc_plot_options_fields(
    mapdl, block_example_coupled, verify_image_cache, field, loads
):
    mapdl.prep7()
    for i in range(len(field)):
        mapdl.nsel("s", "node", "", i + 1)
        if field[i] in [x for group in FORCE_LABELS for x in group]:
            mapdl.f("all", field[i], loads[i])
        else:
            mapdl.d("all", field[i], loads[i])

    mapdl.nsel("s", "node", "", 1, 3)

    p = mapdl.nplot(
        plot_bc=True,
        plot_bc_legend=True,
        plot_bc_labels=True,
        title="",
    )

    assert p is None


@pytest.mark.parametrize(
    "bc_labels",  # Added second part of the argument to avoid image cache name clashing.
    # See https://github.com/pyvista/pytest-pyvista/issues/93
    [
        ["Mechanical", "Title case"],
        ["mechanical", "lower case"],
        ["meCHANICAL", "Mixed case"],
        ["ux", "Lower case"],
        ["UX", "Upper case"],
        [["UX", "UY"], "List of displacements"],
        ["CSGZ", "Magnetic forces"],
    ],
)
def test_bc_plot_bc_labels(mapdl, boundary_conditions_example, bc_labels):
    p = mapdl.nplot(
        return_plotter=True,
        plot_bc=True,
        plot_bc_labels=True,
        bc_labels=bc_labels[0],
        title="",
    )
    assert isinstance(p, MapdlPlotter), bc_labels[1]
    p.show()  # plotting for catching


@pytest.mark.parametrize(
    "bc_labels",
    [
        "error",
        ["UX", "error"],
    ],
)
def test_bc_plot_bc_labels_error(mapdl, boundary_conditions_example, bc_labels):
    with pytest.raises(ValueError):
        mapdl.nplot(
            return_plotter=True,
            plot_bc=True,
            plot_bc_labels=True,
            bc_labels=bc_labels,
            title="",
        )


@pytest.mark.parametrize(
    "bc_target",
    [
        ["Nodes", "Title case"],
        ["NOdes", "Mixed case"],
    ],
)
def test_bc_plot_bc_target(mapdl, boundary_conditions_example, bc_target):
    p = mapdl.nplot(
        return_plotter=True,
        plot_bc=True,
        plot_bc_labels=True,
        bc_target=bc_target[0],
        title="",
    )
    assert isinstance(p, MapdlPlotter), bc_target[1]
    p.show()  # plotting for catching


@pytest.mark.parametrize(
    "bc_target",
    [
        ["NOsdes"],
        "error",
        ["error"],
        {"error": "Not accepting dicts"},
    ],
)
def test_bc_plot_bc_target_error(mapdl, boundary_conditions_example, bc_target):
    with pytest.raises(ValueError):
        mapdl.nplot(
            return_plotter=True,
            plot_bc=True,
            plot_bc_labels=True,
            bc_target=bc_target,
            title="",
        )


def test_bc_no_mapdl(mapdl, cleared):
    with pytest.raises(ValueError):
        pl = MapdlPlotter()
        pl.plot([], [], [], plot_bc=True)
        pl.show()
        # mapdl should be an argument if plotting BC


def test_bc_only_one_node(mapdl, boundary_conditions_example):
    mapdl.nsel("s", "node", "", 1)
    mapdl.nplot(
        plot_bc=True,
        title="",
    )


def test_bc_nodes_plot_skips_empty_label():
    mapdl = MagicMock()
    mapdl.mesh.nodes = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    mapdl.mesh.nnum = np.array([1, 2])
    mapdl.get_nodal_loads.side_effect = lambda label: (
        np.empty((0, 3)) if label == "FX" else np.array([[2, 1.0, 0.0]])
    )

    pl = MapdlPlotter()
    pl.bc_nodes_plot(mapdl, ["FX", "FY"], plot_bc_labels=True, plot_bc_legend=True)

    assert "FY" in pl.scene.actors
    assert "FX" not in pl.scene.actors
    assert pl.scene.legend is not None
    pl.scene.close()


def test_bc_nodes_plot_all_labels_empty():
    mapdl = MagicMock()
    mapdl.mesh.nodes = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    mapdl.mesh.nnum = np.array([1, 2])
    mapdl.get_nodal_loads.return_value = np.empty((0, 3))

    pl = MapdlPlotter()
    pl.bc_nodes_plot(mapdl, ["FX", "FY"], plot_bc_labels=True, plot_bc_legend=True)

    assert pl.scene.legend is None
    pl.scene.close()


def test_bc_glyph(mapdl, boundary_conditions_example):
    mapdl.nplot(plot_bc=True, bc_glyph_size=19)
    with pytest.raises(ValueError):
        mapdl.nplot(
            plot_bc=True,
            bc_glyph_size="big",
            title="",
        )


def test_bc_bc_labels(mapdl, boundary_conditions_example, verify_image_cache):
    """Test values for 'bc_labels' keyword argument."""
    verify_image_cache.skip = True  # skipping image verification

    mapdl.nplot(plot_bc=True, bc_labels="UX")
    mapdl.nplot(plot_bc=True, bc_labels=["Ux", "uy", "VOLT"])

    with pytest.raises(ValueError):
        mapdl.nplot(plot_bc=True, bc_labels=["big"])

    with pytest.raises(ValueError):
        mapdl.nplot(plot_bc=True, bc_labels={"not": "valid"})

    with pytest.raises(ValueError):
        mapdl.nplot(plot_bc=True, bc_labels=["UX", {"not": "valid"}])


def test_all_same_values(mapdl, boundary_conditions_example):
    """Test the BC glyph size when all the BC have same magnitude."""
    mapdl.nsel("all")
    mapdl.f("all", "FX", 0)
    mapdl.nplot(
        plot_bc=True,
        bc_labels="FX",
        title="",
    )


@pytest.mark.parametrize(
    "selection",
    ["S", "R", "A", "U"],
)
def test_pick_nodes(mapdl, make_block, selection, verify_image_cache):
    # Cleaning the model a bit
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.edele("all")
    mapdl.nsel("s", "node", "", 1)
    mapdl.nsel("a", "node", "", 2)
    mapdl.nsel("inver")
    mapdl.ndele("all")

    def debug_orders(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        if _get_picking_right_clicking_observer(pl) is None:
            pl.iren._mouse_left_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_left_button_release(width, height)
        else:
            pl.iren._mouse_right_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_right_button_release(width, height)
        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))

    mapdl.nsel("S", "node", "", 1)
    if selection == "R" or selection == "U":
        point = (285 / 1024, 280 / 800)
        mapdl.nsel("a", "node", "", 2)
    elif selection == "A":
        point = (285 / 1024, 280 / 800)
    else:
        point = (0.5, 0.5)

    selected = mapdl.nsel(
        selection,
        "P",
        _debug=lambda x: debug_orders(x, point=point),
        tolerance=1,
    )  # Selects node 2

    assert isinstance(selected, (list, np.ndarray))
    if isinstance(selected, np.ndarray):
        assert selected.all(), "Array is empty"
    else:
        assert selected, "List is empty"
    assert len(selected) > 0, "The result has length zero"

    if selection != "U":
        assert sorted(selected) == sorted(
            mapdl._get_selected_("node")
        ), "Order does not match"

    if selection in ["S", "R"]:
        assert selected == [2], "Second node is not selected, nor the only one"
    elif selection == "A":
        assert 1 in selected, "Node 1 is not selected"
        assert len(selected) > 1, "There should be at least two nodes"
    elif selection == "U":
        assert 2 not in selected, "Node 2 should not be selected."
        assert 1 in selected, "Node 1 should be selected."

    mapdl.nplot()


@pytest.mark.parametrize(
    "selection",
    ["S", "R", "A", "U"],
)
def test_pick_kp(mapdl, make_block, selection):
    # Cleaning the model a bit
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.vdele("all")
    mapdl.adele("all")
    mapdl.ldele("all")
    mapdl.ksel("u", "kp", "", 1)
    mapdl.ksel("u", "kp", "", 2)
    mapdl.kdele("all")
    mapdl.ksel("all")

    def debug_orders(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        if _get_picking_right_clicking_observer(pl) is None:
            pl.iren._mouse_left_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_left_button_release(width, height)
        else:
            pl.iren._mouse_right_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_right_button_release(width, height)

        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))

    mapdl.ksel("S", "KP", "", 1)
    if selection == "R" or selection == "U":
        point = (285 / 1024, 280 / 800)
        mapdl.ksel("a", "kp", "", 2)  # Selects kp 2
    elif selection == "A":
        point = (285 / 1024, 280 / 800)
    else:
        point = (0.5, 0.5)

    selected = mapdl.ksel(
        selection,
        "P",
        _debug=lambda x: debug_orders(x, point=point),
        tolerance=1.0,
    )

    assert isinstance(selected, (list, np.ndarray))
    if isinstance(selected, np.ndarray):
        assert selected.all()
    else:
        assert selected
    assert len(selected) > 0
    if selection != "U":
        assert sorted(selected) == sorted(mapdl._get_selected_("kp"))

    if selection == "S":
        assert selected == [2]
    elif selection == "R":
        assert selected == [2]
    elif selection == "A":
        assert 1 in selected
        assert 2 in selected
    elif selection == "U":
        assert 2 not in selected
        assert 1 in selected


def test_pick_node_failure(mapdl, make_block):
    # Cleaning the model a bit
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.edele("all")
    mapdl.nsel("s", "node", "", 1)
    mapdl.nsel("a", "node", "", 2)
    mapdl.nsel("inver")
    mapdl.ndele("all")

    with pytest.raises(ValueError):
        mapdl.nsel("X", "P")

    with pytest.raises(ValueError):
        mapdl.nsel("S", "node", "", [1, 2, 3], 1)

    with pytest.raises(ValueError):
        mapdl.nsel("S", "node", "", [1, 2, 3], "", 1)


def test_nsel_ksel_iterable_input(mapdl, make_block):
    # Testing using iterable (list/tuple/array) as vmin
    assert np.allclose(
        mapdl.nsel("S", "node", "", [1, 2, 3], "", ""), np.array([1, 2, 3])
    )

    # Special cases where the iterable is empty
    # empty list
    output = mapdl.nsel("S", "node", "", [])
    assert output is not None  # it should select nothing
    if isinstance(output, np.ndarray):
        assert output.size == 0
    elif isinstance(output, list):
        assert len(output) == 0
    assert len(mapdl._get_selected_("node")) == 0

    # empty tuple
    output = mapdl.nsel("S", "node", "", ())
    assert output is not None  # it should select nothing
    if isinstance(output, np.ndarray):
        assert output.size == 0
    elif isinstance(output, list):
        assert len(output) == 0

    assert len(mapdl._get_selected_("node")) == 0

    # empty array
    output = mapdl.nsel("S", "node", "", np.empty((0)))
    assert output is not None  # it should select nothing
    if isinstance(output, np.ndarray):
        assert output.size == 0
    elif isinstance(output, list):
        assert len(output) == 0
    assert len(mapdl._get_selected_("node")) == 0


def test_pick_node_special_cases(mapdl, make_block):
    # Cleaning the model a bit
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.edele("all")
    mapdl.nsel("s", "node", "", 1)
    mapdl.nsel("a", "node", "", 2)
    mapdl.nsel("inver")
    mapdl.ndele("all")

    # we pick nothing
    def debug_orders_0(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))

    mapdl.nsel("S", "node", "", 1)
    point = (285 / 1024, 280 / 800)
    mapdl.nsel("a", "node", "", 2)
    selected = mapdl.nsel(
        "S", "P", _debug=lambda x: debug_orders_0(x, point=point), tolerance=0.2
    )  # Selects node 2
    assert selected == []
    assert np.allclose(mapdl._get_selected_("node"), [1, 2])

    # we pick something already picked
    # we just make sure the number is not repeated and there is no error.
    def debug_orders_1(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        # First click
        pl.iren._mouse_left_button_press(int(width * point[0]), int(height * point[1]))
        pl.iren._mouse_left_button_release(width, height)
        # Second click
        pl.iren._mouse_left_button_press(int(width * point[0]), int(height * point[1]))
        pl.iren._mouse_left_button_release(width, height)
        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))

    mapdl.nsel("S", "node", "", 1)
    point = (285 / 1024, 280 / 800)
    mapdl.nsel("a", "node", "", 2)
    selected = mapdl.nsel(
        "S", "P", _debug=lambda x: debug_orders_1(x, point=point), tolerance=0.1
    )  # Selects node 2
    assert selected is not None


def test_pick_node_select_unselect_with_mouse(mapdl, make_block):
    # Cleaning the model a bit
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.edele("all")
    mapdl.nsel("s", "node", "", 1)
    mapdl.nsel("a", "node", "", 2)
    mapdl.nsel("inver")
    mapdl.ndele("all")

    # we pick something already picked
    # we just make sure the number is not repeated and there is no error.
    def debug_orders_1(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        # First click- selecting
        pl.iren._mouse_left_button_press(int(width * point[0]), int(height * point[1]))
        pl.iren._mouse_left_button_release(width, height)

        pl.iren._simulate_keypress("u")  # changing to unselecting
        pl._inver_mouse_click_selection = True  # making sure

        # Second click- unselecting
        pl.iren._mouse_left_button_press(int(width * point[0]), int(height * point[1]))
        pl.iren._mouse_left_button_release(width, height)
        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))
        # so we have selected nothing

    mapdl.nsel("S", "node", "", 1)
    point = (285 / 1024, 280 / 800)
    mapdl.nsel("a", "node", "", 2)
    selected = mapdl.nsel(
        "S", "P", _debug=lambda x: debug_orders_1(x, point=point), tolerance=0.1
    )  # Selects node 2
    assert selected == []


@pytest.mark.parametrize(
    "selection",
    ["S", "R", "A", "U"],
)
def test_pick_areas(mapdl, make_block, selection):
    mapdl.modmsh("detach")  # detaching geom and fem
    mapdl.edele("all")
    mapdl.asel("s", "area", "", 1)
    mapdl.asel("a", "area", "", 2)

    def debug_orders(pl, point):
        pl = pl.scene
        pl.show(auto_close=False)
        pl.window_size = (100, 100)
        width, height = pl.window_size
        if _get_picking_right_clicking_observer(pl) is None:
            pl.iren._mouse_left_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_left_button_release(width, height)
        else:
            pl.iren._mouse_right_button_press(
                int(width * point[0]), int(height * point[1])
            )
            pl.iren._mouse_right_button_release(width, height)
        pl.iren._mouse_move(int(width * point[0]), int(height * point[1]))

    mapdl.asel("S", "area", "", 1)
    if selection == "R" or selection == "U":
        point_to_pick = (285 / 1024, 280 / 800)
        mapdl.asel("a", "area", "", 2)
    elif selection == "A":
        point_to_pick = (285 / 1024, 280 / 800)
    else:
        point_to_pick = (0.5, 0.5)

    selected = mapdl.asel(
        selection,
        "P",
        "area",
        _debug=lambda x: debug_orders(x, point=point_to_pick),
        tolerance=0.2,
    )  # Selects node 2

    assert isinstance(selected, (list, np.ndarray))
    if isinstance(selected, np.ndarray):
        assert selected.all()
    else:
        assert selected
    assert len(selected) > 0

    if selection != "U":
        assert sorted(selected) == sorted(mapdl._get_selected_("area"))

    # Updated assertions to be more flexible and account for actual geometry
    if selection == "S":
        assert selected == [2]  # area where the point clicks is area 2.
    elif selection == "R":
        assert selected == [1]  # area where the point clicks is area 282.
    elif selection == "A":
        assert 6 in selected
        assert len(selected) > 1
    elif selection == "U":
        assert 282 not in selected
        assert 2 in selected


@requires("pyvista")
def test_plotter_input(mapdl, make_block):
    import pyvista as pv

    pl = MapdlPlotter()
    pl2 = mapdl.eplot(return_plotter=True, plotter=pl)
    assert pl is pl2
    pl2.show()  # plotting for catching

    # invalid plotter type
    with pytest.raises(TypeError):
        pl2 = mapdl.eplot(return_plotter=True, plotter=[])

    pl_pv = pv.Plotter()
    pl3 = mapdl.eplot(return_plotter=True, plotter=pl_pv)
    assert pl3.scene is pl_pv
    pl3.show()


def test_cpos_input(mapdl, make_block):
    cpos = [
        (0.3914, 0.4542, 0.7670),
        (0.0243, 0.0336, -0.0222),
        (-0.2148, 0.8998, -0.3796),
    ]

    cpos1 = mapdl.eplot(cpos=cpos, return_cpos=True)
    assert np.allclose(np.array(cpos), np.array([each for each in cpos1]), rtol=1e-4)


def test_show_bounds(mapdl, make_block):
    default_bounds = [-1.0, 1.0, -1.0, 1.0, -1.0, 1.0]
    pl = mapdl.eplot(show_bounds=True, return_plotter=True)

    assert pl.scene.bounds
    assert len(pl.scene.bounds) == 6
    assert pl.scene.bounds != default_bounds
    pl.show()  # plotting for catching


def test_background(mapdl, make_block):
    default_color = "#4c4c4cff"
    pl = mapdl.eplot(background="red", return_plotter=True)
    assert pl.scene.background_color != default_color
    assert pl.scene.background_color == "red"
    pl.show()  # plotting for catching


def test_plot_nodal_values(mapdl, make_block):
    assert mapdl.post_processing.plot_nodal_values("U", "X") is None
    assert mapdl.post_processing.plot_nodal_values("U", "Y") is None
    assert mapdl.post_processing.plot_nodal_values("U", "Z") is None


def test_lsel_iterable(mapdl, make_block):
    assert np.allclose(
        mapdl.lsel("S", "line", "", [1, 2, 3], "", ""), np.array([1, 2, 3])
    )


def test_asel_iterable(mapdl, make_block):
    assert np.allclose(
        mapdl.asel("S", "area", "", [1, 2, 3], "", ""), np.array([1, 2, 3])
    )


def test_vsel_iterable_and_kswp(mapdl, make_block):
    mapdl.run("VGEN, 5, 1, , , 100, , , , , ")
    assert np.allclose(
        mapdl.vsel("S", "volu", "", [1, 2, 4], "", ""), np.array([1, 2, 4])
    )
    mapdl.vsel("S", "volu", "", [1], "", "", kswp=1)
    assert np.allclose(mapdl.geometry.vnum, [1]) and np.allclose(
        mapdl.geometry.anum, [1, 2, 3, 4, 5, 6]
    )


def test_color_areas(mapdl, make_block):
    mapdl.aplot(color_areas=True)


@pytest.mark.parametrize(
    "color_areas",
    [
        ["red", "green", "blue", "yellow", "white", "purple"],
        [
            [255, 255, 255],
            [255, 255, 0],
            [255, 0, 0],
            [0, 255, 0],
            [0, 255, 255],
            [0, 0, 0],
        ],
        255
        * np.array([[1, 1, 1], [1, 1, 0], [1, 0, 0], [0, 1, 0], [0, 1, 1], [0, 0, 0]]),
    ],
)
def test_color_areas_individual(mapdl, make_block, color_areas):
    # we do rely on the `pytest-pyvista` extension to deal with the differences
    mapdl.aplot(color_areas=color_areas)


def test_color_areas_error(mapdl, make_block):
    color_areas = ["red", "green", "blue"]
    with pytest.raises(ValueError):
        mapdl.aplot(color_areas=color_areas)


def test_WithInterativePlotting(mapdl, make_block):
    mapdl.eplot(graphics_backend=GraphicsBackend.MAPDL)
    jobname = mapdl.jobname.upper()

    def filtering(file_name):
        file_name = file_name.upper()
        if file_name.startswith(jobname) and file_name.endswith(".PNG"):
            return True
        else:
            return False

    list_files = sorted([each for each in mapdl.list_files() if filtering(each)])
    last_png = list_files[0]

    if mapdl.is_local:
        last_png = mapdl.directory / last_png
    else:
        mapdl.download(last_png)

    # the file size will be 3kb if the image is empty.
    assert os.path.getsize(last_png) // 1024 > 4  # kbs

    # cleaning
    os.remove(last_png)


def test_file_type_for_plots(mapdl, cleared):
    assert mapdl.file_type_for_plots in ["PNG", "TIFF", "PNG", "VRML", "TERM", "CLOSE"]

    previous_device = mapdl.file_type_for_plots
    try:
        mapdl.file_type_for_plots = "TIFF"
        assert mapdl.file_type_for_plots == "TIFF"

        with pytest.raises(ValueError):
            mapdl.file_type_for_plots = "asdf"

        n_files_ending_png_before = len(
            [each for each in mapdl.list_files() if each.endswith(".png")]
        )

        mapdl.eplot(graphics_backend=GraphicsBackend.MAPDL)
        n_files_ending_png_after = len(
            [each for each in mapdl.list_files() if each.endswith(".png")]
        )

        assert n_files_ending_png_after > n_files_ending_png_before
    finally:
        mapdl.file_type_for_plots = previous_device


@pytest.mark.parametrize("entity", ["KP", "LINE", "AREA", "VOLU", "NODE", "ELEM"])
def test_cmplot_individual(mapdl, make_block, entity):
    mapdl.allsel()
    mapdl.cm("tmp_cm", entity=entity)
    mapdl.cmplot("tmp_cm")


@pytest.mark.parametrize("label", ["N", "P"])
def test_cmplot_label_error(mapdl, make_block, label):
    with pytest.raises(ValueError):
        mapdl.cmplot(label)


def test_cmplot_entity_error(mapdl, make_block):
    with pytest.raises(ValueError):
        mapdl.cmplot("all", "non_valid_entity")


def test_cmplot_incorrect_entity(mapdl, make_block):
    mapdl.allsel()
    mapdl.cm("tmp_cm", entity="NODE")
    with pytest.raises(ValueError):
        mapdl.cmplot("tmp_cm", "KP")


def test_cmplot_component_not_exist(mapdl, make_block):
    with pytest.raises(ComponentDoesNotExits):
        mapdl.cmplot("not_exist")


@pytest.mark.parametrize("entity", ["KP", "NODE"])
def test_cmplot_all(mapdl, make_block, entity):
    mapdl.allsel()
    ids = np.array([1, 2, 3, 4])
    if entity == "KP":
        ent = mapdl.geometry.get_keypoints(return_as_array=True)
        func_sel = mapdl.ksel
    else:
        ent = mapdl.mesh.nodes
        func_sel = mapdl.nsel

    func_sel("S", vmin=ids[:2])
    mapdl.cm("tmp_cm1", entity=entity)

    func_sel("S", vmin=ids[2:])
    mapdl.cm("tmp_cm2", entity=entity)

    pl = mapdl.cmplot("all", entity, return_plotter=True)

    assert np.allclose(pl.meshes[0].points, ent[ids - 1])
    pl.show()


@pytest.mark.parametrize("background", ["white", "black", "green", "red"])
def test_labels_colors_background(mapdl, make_block, background):
    # Test if the labels change color according background
    mapdl.nplot(background=background, nnum=True)


def test_vplot_show_volume_numbering(mapdl, make_block):
    mapdl.vplot(show_volume_numbering=True)


def test_vplot_area_numbering(mapdl, make_block):
    mapdl.vplot(show_area_numbering=True)


def test_vplot_line_numbering(mapdl, make_block):
    mapdl.vplot(show_line_numbering=True)


def test_vplot_multi_numbering(mapdl, make_block):
    mapdl.vplot(
        show_area_numbering=True, show_line_numbering=True, show_volume_numbering=True
    )


def test_vplot_color(mapdl, make_block):
    mapdl.vplot(color="gray")


def test_vplot_cpos(mapdl, make_block):
    mapdl.vplot(cpos="xy")


def test_vplot_multiargs(mapdl, make_block):
    mapdl.vplot(
        color="gray",
        cpos="xy",
        show_volume_numbering=True,
        show_line_numbering=False,
        show_area_numbering=True,
    )


def test_node_numbering_order(mapdl, cleared):
    # create nodes
    for node in range(1, 6):
        mapdl.n(node, (node - 1) * 0.01)  # only need to define the X dimension

    pl = mapdl.nplot(nnum=True, return_plotter=True, font_size=32)
    assert np.allclose(mapdl.mesh.nodes, pl.meshes[0].points)
    # There is no way to retrieve labels from the plotter object. So we cannot
    # test it.
    pl.show()


def test_lplot_line(mapdl, cleared):
    # Create keypoints 3 keypoints
    mapdl.k(1, 0, 0, 0)
    mapdl.k(2, 1, 0, 0)
    mapdl.k(3, 1, 1, 0)

    # Create line connecting keypoints 1 and 2
    mapdl.l(1, 2)

    # Plot the geometry
    mapdl.lplot(
        show_line_numbering=False, show_keypoint_numbering=True, color_lines=True
    )


@pytest.mark.parametrize(
    "func,entity",
    [("vplot", "VOLU"), ("aplot", "AREA"), ("lplot", "LINE"), ("kplot", "KP")],
)
@pytest.mark.parametrize("partial", [True, False])
def test_xplot_not_changing_geo_selection(mapdl, cleared, func, entity, partial):
    mapdl.prep7()
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.block(1, 2, 1, 2, 1, 2)

    mapdl.geometry._select_items(1, entity, "S")
    mapdl.cm("selection1", entity)
    mapdl.cmsel("u", "selection1")

    mapdl.geometry._select_items(2, entity, "S")
    mapdl.cm("selection2", entity)

    if not partial:
        mapdl.allsel()
        mapdl.cmsel("all")

    fn = getattr(mapdl, func)
    check_geometry(mapdl, fn)


def test_xplot_not_changing_geo_selection2(mapdl, cleared):
    mapdl.rectng(0, 1, 0, 1)
    mapdl.cm("area1", "area")
    mapdl.cmsel("u", "area1")
    mapdl.rectng(2, 4, -1, 1)
    mapdl.cm("area2", "area")
    mapdl.allsel()
    mapdl.cmsel("all")

    check_geometry(mapdl, mapdl.aplot)


@pytest.mark.parametrize("quality", [101, -2, 0, "as"])
def test_aplot_quality_fail(mapdl, make_block, quality):
    with pytest.raises(
        ValueError,
        match="The argument 'quality' can only be an integer between 1 and 10",
    ):
        mapdl.aplot(quality=quality)


@patch("ansys.mapdl.core.Mapdl.is_png_found", lambda *args, **kwargs: False)
def test_plot_path(mapdl):
    mapdl.graphics("POWER")
    try:
        with pytest.raises(
            MapdlRuntimeError,
            match="One possible reason is that the graphics device is not correct",
        ):
            mapdl.screenshot()

        with pytest.warns(UserWarning, match="did not write a PNG plot"):
            assert mapdl.eplot(graphics_backend=GraphicsBackend.MAPDL) is None
    finally:
        mapdl.graphics("FULL")


def test_add_mesh():
    """Test the add_mesh method from MapdlPlotter class."""
    import pyvista as pv

    cube1 = pv.Cube()
    pl1 = MapdlPlotter()
    pl1.add_mesh(cube1)

    cube2 = pv.Cube()
    meshes_dict = [
        {
            "mesh": cube2,
            "scalars": np.random.default_rng(seed=1).random((8, 3)),
        }
    ]

    pl2 = MapdlPlotter()
    pl2.add_mesh(meshes_dict)

    cube3 = pv.Cube()
    sphere = pv.Sphere()

    pl3 = MapdlPlotter()
    pl3.add_mesh([cube3, sphere])

    assert pl1.meshes[0] == cube1
    # pyvista >= 0.49 stores a shallow copy when scalars are given, and the
    # array order can differ, so compare the data instead of the objects.
    mesh2 = pl2.meshes[0]
    assert np.array_equal(mesh2.points, cube2.points)
    assert np.array_equal(mesh2.faces, cube2.faces)
    assert set(mesh2.array_names) == set(cube2.array_names)
    for name in cube2.array_names:
        assert np.array_equal(mesh2[name], cube2[name])
    assert pl3.meshes[0] == cube3
    assert pl3.meshes[1] == sphere


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"notebook": False}, {"notebook": False}),
        ({"notebook": True}, {"notebook": True}),
        ({"off_screen": True}, {"off_screen": True}),
        (
            {"notebook": False, "off_screen": True, "window_size": [800, 600]},
            {"notebook": False, "off_screen": True, "window_size": [800, 600]},
        ),
    ],
)
def test_show_forwards_notebook_and_off_screen(kwargs, expected):
    """Regression test for #4635.

    ``notebook``/``off_screen``/``window_size`` passed to ``show`` must reach
    the underlying backend instead of being silently dropped, since dropping
    them makes the backend fall back to its own (sometimes incorrect)
    auto-detection - for example, detecting Spyder's IPython console as a
    Jupyter notebook.
    """
    pl = MapdlPlotter()

    with patch.object(pl._backend, "show") as mock_show:
        pl.show(**kwargs)

    mock_show.assert_called_once()
    _, call_kwargs = mock_show.call_args
    for key, value in expected.items():
        assert call_kwargs.get(key) == value


@pytest.mark.parametrize("savefig", [False, True])
def test_plotter_show_returns(savefig, verify_image_cache):
    import pyvista as pv
    from pyvista.plotting.renderer import CameraPosition

    verify_image_cache.skip = True  # only the return values are checked

    def show(**kwargs):
        pl = MapdlPlotter()
        pl.plot([{"mesh": pv.Sphere()}], [], [], **kwargs)
        return pl.show(savefig=savefig, **kwargs)

    assert show() is None
    assert isinstance(show(return_cpos=True), CameraPosition)

    pl = show(return_plotter=True)
    assert isinstance(pl, MapdlPlotter)
    pl.scene.close()

    with pytest.raises(ValueError, match="cannot be both 'True'"):
        show(return_cpos=True, return_plotter=True)


def test_plot_path_screenshoot(mapdl, cleared, tmpdir):
    mapdl.graphics("POWER")
    try:
        # ``screenshot`` redraws the last display, so render one first.
        mapdl.prep7()
        mapdl.block(0, 1, 0, 1, 0, 1)
        mapdl.vplot(
            graphics_backend=GraphicsBackend.MAPDL,
            savefig=os.path.join(tmpdir, "vplot.png"),
        )

        # mapdl.screenshot is not affected by the device.
        scheenshot_path = os.path.join(tmpdir, "screenshot.png")
        mapdl.screenshot(scheenshot_path)

        assert os.path.exists(scheenshot_path)
        assert os.path.getsize(scheenshot_path) > 100  # check if it is not empty
    finally:
        mapdl.graphics("FULL")


def _prepare_mpplot(mapdl):
    mapdl.prep7()
    mapdl.mptemp(1, 0, 100)
    mapdl.mpdata("EX", 2, 1, 2e11, 1.9e11)
    return lambda **kwargs: mapdl.mpplot("EX", 2, **kwargs)


def _prepare_pldisp(mapdl):
    mapdl.post1()
    mapdl.set(1, 1)
    return lambda **kwargs: mapdl.pldisp(
        graphics_backend=GraphicsBackend.MAPDL, **kwargs
    )


def _prepare_starvplot(mapdl):
    mapdl.dim("XARR", "ARRAY", 2)
    mapdl.dim("YARR", "ARRAY", 2)
    mapdl.vfill("XARR(1)", "RAMP", 0, 1)
    mapdl.vfill("YARR(1)", "RAMP", 1, 1)
    return lambda **kwargs: mapdl.starvplot("XARR(1)", "YARR(1)", **kwargs)


def _prepare_replot(mapdl):
    _prepare_pldisp(mapdl)()  # ``/REPLOT`` redraws the last display.
    return mapdl.replot


@requires("grpc")
@requires("matplotlib")
@pytest.mark.parametrize(
    "prepare,needs_solution",
    [
        (_prepare_mpplot, True),
        (_prepare_pldisp, True),
        (_prepare_starvplot, False),
        (_prepare_replot, True),
    ],
    ids=["mpplot", "pldisp", "starvplot", "replot"],
)
def test_newly_captured_plot_command_returns_server_screenshot(
    mapdl, cleared, request, tmpdir, prepare, needs_solution
):
    if needs_solution:
        request.getfixturevalue("cube_solve")
    plot = prepare(mapdl)
    savefig = os.path.join(tmpdir, "plot.png")

    assert plot(savefig=savefig) == savefig
    assert os.path.getsize(savefig) > 100  # check if it is not empty
    assert plot() is None


def test_deprecated_params(mapdl, make_block):
    with pytest.warns(DeprecationWarning, match="'vtk' and 'use_vtk' are deprecated"):
        mapdl.eplot(vtk=True)
    with pytest.warns(DeprecationWarning, match="'vtk' and 'use_vtk' are deprecated"):
        mapdl.eplot(vtk=False)


def test_plvar(mapdl, coupled_example):
    mapdl.post26()
    with patch("ansys.mapdl.core.Mapdl._screenshot_from_output") as mock_screenshot:
        mapdl.plvar(4, 5)
        mock_screenshot.assert_called_once()


RESULT_PLOTS = [
    ("plnsol", ("U", "X"), "PLNSOL,U,X,,,,,"),
    ("pletab", ("SEQV",), "PLETAB,SEQV,"),
    ("pldisp", (), "PLDISP,"),
]


@pytest.fixture
def offline_mapdl(monkeypatch):
    from ansys.mapdl.core._mapdl_extended import plotting_commands
    from ansys.mapdl.core.mapdl_grpc import MapdlGrpc

    monkeypatch.setattr(plotting_commands, "_PYTHON_PLOT_ANNOUNCED", set())
    mapdl = MapdlGrpc.__new__(MapdlGrpc)
    mapdl._exited = False
    mapdl._store_commands = False
    mapdl._graphics_backend = GraphicsBackend.PYVISTA
    mapdl._post_object = MagicMock()
    mapdl.run = MagicMock(return_value="screenshot")
    mapdl._enable_interactive_plotting = nullcontext
    return mapdl


@pytest.mark.parametrize("method,args,command", RESULT_PLOTS)
def test_result_plot_mapdl_backend_sends_command(offline_mapdl, method, args, command):
    out = getattr(offline_mapdl, method)(*args, graphics_backend=GraphicsBackend.MAPDL)

    assert out == "screenshot"
    offline_mapdl.run.assert_called_once_with(command)
    assert not offline_mapdl._post_object.mock_calls


@pytest.mark.parametrize(
    "method,kwargs,command",
    [
        ("plnsol", {"item": "S", "comp": "EQV", "fact": 2}, "PLNSOL,S,EQV,,2,,,"),
        ("plnsol", {"item": "NRRE", "comp": "FX", "fileid": 3}, "PLNSOL,NRRE,FX,,,3,,"),
        ("plnsol", {"item": "U", "comp": "X", "avg": "AVG"}, "PLNSOL,U,X,,,,AVG,"),
        ("plnsol", {"item": "S", "comp": "X", "datakey": "NAR"}, "PLNSOL,S,X,,,,,NAR"),
        ("pletab", {"itlab": "SEQV", "avglab": "AVG"}, "PLETAB,SEQV,AVG"),
    ],
)
def test_result_plot_unsupported_argument_falls_back_to_screenshot(
    offline_mapdl, method, kwargs, command
):
    unsupported = list(kwargs)[-1]
    with pytest.warns(UserWarning, match=unsupported) as record:
        out = getattr(offline_mapdl, method)(**kwargs)

    assert [each.category for each in record] == [UserWarning]
    assert out == "screenshot"
    offline_mapdl.run.assert_called_once_with(command)
    assert not offline_mapdl._post_object.mock_calls


@pytest.mark.parametrize("method,args,command", RESULT_PLOTS)
def test_result_plot_announces_python_plot_once(offline_mapdl, method, args, command):
    with pytest.warns(FutureWarning, match="GraphicsBackend.MAPDL"):
        getattr(offline_mapdl, method)(*args)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        getattr(offline_mapdl, method)(*args)

    offline_mapdl.run.assert_not_called()


@pytest.mark.parametrize("avglab", ["NOAV", "noav"])
def test_pletab_noav_draws_python_plot(offline_mapdl, avglab):
    with pytest.warns(FutureWarning):
        offline_mapdl.pletab("SEQV", avglab)

    offline_mapdl.run.assert_not_called()


@pytest.mark.parametrize("method,args,command", RESULT_PLOTS)
def test_result_plot_non_interactive_sends_command(
    offline_mapdl, method, args, command
):
    offline_mapdl._store_commands = True
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        getattr(offline_mapdl, method)(*args)

    offline_mapdl.run.assert_called_once_with(command)


@pytest.mark.parametrize(
    "method,args", [("plnsol", ("U", "X", 3)), ("pldisp", (5,)), ("pldisp", ("1.5",))]
)
def test_result_plot_rejects_unknown_kund(offline_mapdl, method, args):
    with pytest.raises(ValueError, match="kund"):
        getattr(offline_mapdl, method)(*args)

    offline_mapdl.run.assert_not_called()


@pytest.fixture
def structural_result(mapdl, solved_box):
    mapdl.post1()
    mapdl.set(1, 1)
    yield
    mapdl.slashdscale(1, "AUTO")


def _node_rows(mapdl, mesh):
    """Return the rows of ``mapdl.mesh.nodes`` matching the points of ``mesh``."""
    return np.searchsorted(mapdl.mesh.nnum, mesh["ansys_node_num"])


def _plotted_meshes(pl):
    meshes = pl.get_meshes_from_plotter()
    pl.scene.close()
    return meshes


def _plotted_scalars(pl):
    """Return the last mesh added to ``pl`` and the scalars it is colored by."""
    mesh = pl.scene.mapper.dataset
    values = mesh[pl.scene.mapper.array_name]
    pl.scene.close()
    return mesh, values


@pytest.mark.parametrize("dmult", ["10", "AUTO", "OFF"])
def test_pldisp_python_plot_follows_dscale(
    mapdl, structural_result, verify_image_cache, dmult
):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mapdl.slashdscale(1, dmult)
    (displaced,) = _plotted_meshes(mapdl.pldisp(return_plotter=True))

    rows = _node_rows(mapdl, displaced)
    shift = displaced.points - mapdl.mesh.nodes[rows]
    disp = mapdl.post_processing.nodal_displacement("ALL")
    diagonal = np.linalg.norm(np.ptp(mapdl.mesh.nodes, axis=0))
    expected_max = {
        "10": 10 * np.linalg.norm(disp, axis=1).max(),
        "AUTO": 0.05 * diagonal,
        "OFF": 0.0,
    }[dmult]

    assert np.isclose(np.linalg.norm(shift, axis=1).max(), expected_max, rtol=1e-6)
    if dmult == "10":
        np.testing.assert_allclose(shift, 10 * disp[rows], rtol=1e-6, atol=1e-15)


@pytest.mark.parametrize("kund,n_meshes", [(0, 1), ("", 1), (1, 2), ("2", 2)])
def test_pldisp_kund_overlays_undisplaced_shape(
    mapdl, structural_result, verify_image_cache, kund, n_meshes
):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mapdl.slashdscale(1, 1e6)
    meshes = _plotted_meshes(mapdl.pldisp(kund, return_plotter=True))

    assert len(meshes) == n_meshes
    displaced, overlay = meshes[0], meshes[-1]
    assert not np.allclose(
        displaced.points, mapdl.mesh.nodes[_node_rows(mapdl, displaced)]
    )
    if n_meshes == 2:
        np.testing.assert_allclose(
            overlay.points, mapdl.mesh.nodes[_node_rows(mapdl, overlay)]
        )
    if str(kund) == "2":
        assert overlay.n_lines == overlay.n_cells > 0


def test_plnsol_python_plot_contours_displaced_shape(
    mapdl, structural_result, verify_image_cache
):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mapdl.slashdscale(1, 10)
    displaced, values = _plotted_scalars(mapdl.plnsol("U", "X", return_plotter=True))

    rows = _node_rows(mapdl, displaced)
    disp = mapdl.post_processing.nodal_displacement("ALL")
    np.testing.assert_allclose(values, disp[rows, 0])
    np.testing.assert_allclose(
        displaced.points - mapdl.mesh.nodes[rows], 10 * disp[rows], atol=1e-15
    )


def test_plnsol_python_plot_vector_sum(mapdl, structural_result, verify_image_cache):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mesh, values = _plotted_scalars(mapdl.plnsol("U", "SUM", return_plotter=True))

    rows = _node_rows(mapdl, mesh)
    norm = mapdl.post_processing.nodal_displacement("NORM")
    np.testing.assert_allclose(values, norm[rows])
    assert values.max() > 0


def test_pletab_python_plot_keeps_selection(
    mapdl, structural_result, verify_image_cache
):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mapdl.etable("SEQV", "S", "EQV")
    mapdl.esel("S", "ELEM", "", 1, 3)
    selected = mapdl.mesh.enum.copy()
    nodes = mapdl.mesh.nnum.copy()
    seqv = mapdl.post_processing.element_values("S", "EQV")

    displaced, values = _plotted_scalars(mapdl.pletab("SEQV", return_plotter=True))

    elems = displaced["ansys_elem_num"]
    assert set(elems) <= set(selected)
    np.testing.assert_allclose(values, seqv[np.searchsorted(selected, elems)])
    np.testing.assert_array_equal(mapdl.mesh.enum, selected)
    np.testing.assert_array_equal(mapdl.mesh.nnum, nodes)


def test_result_plot_without_displacement_dof(mapdl, cleared, verify_image_cache):
    verify_image_cache.skip = True  # test_result_plot_image covers the image
    mapdl.et(1, "SOLID70")
    mapdl.block(0, 1, 0, 1, 0, 1)
    mapdl.esize(0.5)
    mapdl.vmesh("ALL")
    mapdl.mp("KXX", 1, 10)
    mapdl.nsel("S", "LOC", "Z", 0)
    mapdl.d("ALL", "TEMP", 100)
    mapdl.allsel()
    mapdl.solution()
    mapdl.solve()
    mapdl.post1()
    mapdl.set(1, 1)

    mesh, values = _plotted_scalars(mapdl.plnsol("TEMP", return_plotter=True))

    np.testing.assert_allclose(mesh.points, mapdl.mesh.nodes[_node_rows(mapdl, mesh)])
    np.testing.assert_allclose(values, 100)


@pytest.mark.parametrize(
    "method,args",
    [
        pytest.param("pldisp", (0,), id="pldisp-displaced"),
        pytest.param("pldisp", (1,), id="pldisp-undisplaced_overlay"),
        pytest.param("pldisp", (2,), id="pldisp-undisplaced_edges"),
        pytest.param("plnsol", ("U", "SUM"), id="plnsol-usum"),
        pytest.param("plnsol", ("S", "EQV", 2), id="plnsol-seqv_undisplaced_edges"),
        pytest.param("pletab", ("SEQV",), id="pletab-seqv"),
    ],
)
def test_result_plot_image(mapdl, structural_result, verify_image_cache, method, args):
    mapdl.etable("SEQV", "S", "EQV")
    getattr(mapdl, method)(*args)


@pytest.mark.parametrize("method,args,command", RESULT_PLOTS)
@pytest.mark.flaky(reruns=1)
def test_result_plot_mapdl_backend_returns_screenshot(
    mapdl, structural_result, tmpdir, method, args, command
):
    mapdl.etable("SEQV", "S", "EQV")
    filename = str(tmpdir.join(f"{method}.png"))

    getattr(mapdl, method)(
        *args, graphics_backend=GraphicsBackend.MAPDL, savefig=filename
    )

    assert os.path.getsize(filename) > 4 * 1024


# =============================================================================
# Tests for MapdlPlotterBackend abstract method implementations
# =============================================================================


@pytest.fixture(scope="module")
def backend():
    """Return a ``MapdlPlotterBackend`` with off-screen rendering."""
    import pyvista as pv

    pv.OFF_SCREEN = True
    return MapdlPlotterBackend(use_trame=False)


def test_backend_add_points(backend):
    """Test that ``add_points`` delegates to the PyVista scene correctly."""
    pts = [[0, 0, 0], [1, 0, 0]]
    with patch.object(
        type(backend),
        "scene",
        new_callable=lambda: property(lambda self: self._pl.scene),
    ):
        with patch.object(backend._pl.scene, "add_points") as mock_add:
            backend.add_points(pts, color="blue", size=8.0)
            mock_add.assert_called_once()
            _, kwargs = mock_add.call_args
            assert kwargs["color"] == "blue"
            assert kwargs["point_size"] == 8.0


def test_backend_add_points_no_point_size_collision(backend):
    """``point_size`` in kwargs must not collide with the ``size`` parameter."""
    pts = [[0, 0, 0]]
    with patch.object(backend._pl.scene, "add_points") as mock_add:
        # Passing explicit point_size should not raise TypeError and should
        # take precedence over the default size.
        backend.add_points(pts, size=5.0, point_size=20.0)
        mock_add.assert_called_once()
        _, kwargs = mock_add.call_args
        assert kwargs["point_size"] == 20.0


def test_backend_add_labels(backend):
    """Test that ``add_labels`` delegates to ``add_point_labels``."""
    pts = [[0, 0, 0], [1, 0, 0]]
    labels = ["A", "B"]
    with patch.object(backend._pl.scene, "add_point_labels") as mock_add:
        backend.add_labels(pts, labels, font_size=14, point_size=6.0)
        mock_add.assert_called_once()
        _, kwargs = mock_add.call_args
        assert kwargs["font_size"] == 14
        assert kwargs["point_size"] == 6.0


def test_backend_add_lines_sequential(backend):
    """Test ``add_lines`` with sequential (connected) points."""
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0]]
    with patch.object(backend._pl.scene, "add_lines") as mock_add:
        backend.add_lines(pts, color="red", width=2.0)
        mock_add.assert_called_once()
        _, kwargs = mock_add.call_args
        assert kwargs["color"] == "red"
        assert kwargs["width"] == 2.0
        assert kwargs.get("connected") is True


def test_backend_add_lines_with_connections(backend):
    """Test ``add_lines`` with explicit connectivity builds a PolyData mesh."""
    import pyvista as pv

    pts = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    conns = [[0, 1], [1, 2]]
    with patch.object(backend._pl.scene, "add_mesh") as mock_add:
        backend.add_lines(pts, connections=conns, color="green", width=1.5)
        mock_add.assert_called_once()
        args, kwargs = mock_add.call_args
        mesh = args[0]
        assert isinstance(mesh, pv.PolyData)
        assert kwargs["color"] == "green"
        assert kwargs["line_width"] == 1.5


def test_backend_add_planes(backend):
    """Test that ``add_planes`` creates a ``pv.Plane`` and adds it as a mesh."""
    import pyvista as pv

    with patch.object(backend._pl.scene, "add_mesh") as mock_add:
        backend.add_planes(center=(1, 2, 3), normal=(0, 1, 0), i_size=2.0, j_size=3.0)
        mock_add.assert_called_once()
        args, _ = mock_add.call_args
        plane = args[0]
        assert isinstance(plane, pv.PolyData)


def test_backend_add_text_default_position(backend):
    """Test that ``add_text`` uses ``'upper_left'`` when no position is given."""
    with patch.object(backend._pl.scene, "add_text") as mock_add:
        backend.add_text("hello")
        mock_add.assert_called_once()
        _, kwargs = mock_add.call_args
        assert kwargs["position"] == "upper_left"


def test_backend_add_text_custom(backend):
    """Test that ``add_text`` forwards all parameters correctly."""
    with patch.object(backend._pl.scene, "add_text") as mock_add:
        backend.add_text("label", position="lower_right", font_size=18, color="yellow")
        mock_add.assert_called_once()
        _, kwargs = mock_add.call_args
        assert kwargs["position"] == "lower_right"
        assert kwargs["font_size"] == 18
        assert kwargs["color"] == "yellow"


def test_backend_clear(backend):
    """Test that ``clear`` delegates to the PyVista scene."""
    with patch.object(backend._pl.scene, "clear") as mock_clear:
        backend.clear()
        mock_clear.assert_called_once()
