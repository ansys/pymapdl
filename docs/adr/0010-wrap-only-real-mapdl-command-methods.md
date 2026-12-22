# ADR-0010: Wrap listing and selection methods only when they are real MAPDL commands

Status: Accepted

Date: 2026-11-25

## Context

`_MapdlCore` wraps some methods at start-up to give them a richer return value. Listing commands get `to_list`/`to_array`/`to_dataframe` output (`_wrap_listing_functions` in `_mapdl_core/execution.py`, driven by `CMD_LISTING` and `CMD_BC_LISTING`). XSEL commands return the selected IDs (`_wrap_xsel_commands` in `_mapdl_core/selection.py`, driven by `CMD_XSEL`).

These lists hold four-letter MAPDL command prefixes, and the wrappers scan `dir(self)` for names whose first four letters match. A prefix match alone also catches `Mapdl` properties and helpers whose names start with the same letters as a MAPDL command. Wrapping one of those would change its return type or break it.

## Decision

A method is wrapped only if its four-letter prefix is in the command list **and** its name is in `dir(Commands)`, the generated MAPDL command API.

## Consequences

- A new property or helper whose name shares a command prefix is not wrapped.
- `CMD_RESULT_LISTING` in `commands.py` can list undocumented MAPDL commands such as `NLIN` and `PRDI`. They have no `Mapdl` method, so they only affect output parsing, never the public API.
- Removing a command from the generated `Commands` class also removes its wrapping.
