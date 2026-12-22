# ADR-0014: Colour geometry plots per entity from at most 256 colours

Status: Accepted

Date: 2026-11-25

## Context

`lplot(color_lines=True)` and `aplot(color_areas=True)` in `_mapdl_extended/plotting_commands.py` give each line or area its own colour. Models can hold many thousands of entities, and the colours only serve to tell neighbouring entities apart on screen. `pyvista.DataSetMapper.set_scalars` already limits a colour map to 256 colours by default (`n_colors`, see <https://docs.pyvista.org/api/plotting/_autosummary/pyvista.DataSetMapper.set_scalars.html>).

## Decision

Build the palette with `get_ansys_colors(min(256, n))` and repeat it in order with `np.resize` until it covers every entity. Colour each area mesh as a whole in `_aplot_area_meshes`; never split an area into its individual surfaces, because isolating surfaces is too slow.

## Consequences

- Models with more than 256 lines or areas reuse colours, so two entities can share one.
- Colour arrays stay small regardless of model size.
- Area colouring is per area, never per surface.
- `test_aplot_area_colors_cap_the_palette_at_256` checks the cap.
