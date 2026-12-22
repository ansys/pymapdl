# ADR-0016: Keep `mapdl_core.py` and `mapdl_extended.py` as backward-compatible re-export facades

Status: Accepted

Date: 2026-11-25

## Context

`_MapdlCore` and `_MapdlExtended` were split into responsibility mixins under `_mapdl_core/` and `_mapdl_extended/`. Code outside the package imports constants, helpers, errors and classes directly from `ansys.mapdl.core.mapdl_core` and `ansys.mapdl.core.mapdl_extended`.

## Decision

Both modules stay importable and list every name they had before the split in `__all__`, for example `_MapdlCore`, `_MapdlPurePosixPath`, `_sanitize_start_parm`, `_MapdlCommandExtended`, `MAX_DO_LOOP_LEVEL` and `CommandListingOutput`.

## Consequences

- Existing imports keep working after the split.
- Removing a name from either `__all__` is a breaking change.
- Imports in these modules that look unused exist for re-export.
