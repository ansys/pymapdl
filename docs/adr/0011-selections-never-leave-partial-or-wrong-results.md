# ADR-0011: Never leave a partial or wrong node selection from `NodeSelector.select`

Status: Accepted

Date: 2026-11-25

## Context

`NodeSelector.select` in `selector.py` returns the IDs of the nodes that match `x`, `y` and `z` criteria. A scalar or an interval needs one `NSEL` command, but a collection of values needs one `NSEL` per value. MAPDL can only intersect with the current selection (`NSEL,R`) one command at a time, and `CM` on an empty selection raises `ComponentNoData`. If one axis is invalid, or the commands run in the wrong order, the result is wrong or MAPDL is left with a changed selection or a stray component.

## Decision

`select` normalizes and validates every axis with `_normalize_axis_criterion` before it sends any MAPDL command.

`_apply_selection` then runs inside `save_selection`, so the user's selection is restored afterwards. It runs the multi-value axes first. The sort is stable, so `x`, `y`, `z` order is kept within each group. The first axis selects with `S`. Each later single-command axis narrows with `NSEL,R`. Each later multi-value axis saves the current set in a temporary component, selects its values, intersects with `CMSEL,R`, and always deletes the component. If the selection is already empty when a later multi-value axis comes up, the remaining axes are skipped.

## Consequences

- A validation error sends no command at all.
- The first multi-value axis never needs a component, so the common case sends the fewest commands.
- An empty intermediate result returns no nodes without triggering `ComponentNoData`.
- `tests/test_selector.py` covers these rules.
