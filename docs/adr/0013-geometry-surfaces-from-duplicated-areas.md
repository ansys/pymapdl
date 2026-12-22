# ADR-0013: Triangulate duplicated areas, never the user's areas

Status: Accepted

Date: 2026-11-25

## Context

`Geometry.generate_surface` in `mapdl_geometry.py` turns the selected areas into a triangle surface for plotting, and `Geometry.get_areas` and `Geometry.get_volumes` build on it. Meshing an area in MAPDL changes the model: it creates elements, attaches them to the area and fails or replaces the mesh the user already has. A plot must not change the model it shows.

## Decision

`generate_surface` copies the selected areas with `AGEN` (`NOELEM=1`), after setting `NUMSTR,AREA` past the current maximum area number, and meshes only the copies with a temporary `MESH200` element type and `SMRTSIZE`. `AATT` is issued on the copies first, because MAPDL would otherwise keep the element/area meshing association of the originals. Afterwards it clears and deletes the copies and restores `NUMSTR`, `TYPE`, `SHPP` and `SMRTSIZE`.

The copies have new area numbers, so the per-cell `entity_num` array is filled by position from the area numbers captured before copying (`orig_anum`), not from the copies. Volumes are rebuilt from their areas, so their per-cell `entity_num` holds area numbers; `Geometry.volumes` names each block from the `entity_num` attribute set on each volume mesh instead.

## Consequences

- Plotting geometry leaves the user's areas, meshes, numbering and selection unchanged.
- `entity_num` on a surface cell refers to the user's original area number.
- Volume block names come from the mesh-level attribute, not from the cell field.
- Each surface costs an extra `AGEN`, `AMESH` and cleanup round trip.
- The cleanup in the `finally` block must undo every step that ran, even when meshing fails; `test_generate_surface_cleans_up_after_get_error` checks this.
