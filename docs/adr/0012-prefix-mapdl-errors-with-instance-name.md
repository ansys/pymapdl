# ADR-0012: Prefix MAPDL command errors with the instance name

Status: Accepted

Date: 2026-11-25

## Context

When MAPDL output contains `*** ERROR ***`, `_raise_output_errors` in `_mapdl_core/execution.py` raises `MapdlRuntimeError`. Exceptions already reach PyMAPDL's global logger, so logging the error as well would record it twice. But the global logger does not record which instance failed, and several instances can run at once, for example in a `MapdlPool`.

## Decision

Command errors are raised, not logged, and the message starts with `Error in instance {self.name}`.

`name` must therefore work on a partly initialized instance. `MapdlGrpc` defines `_ip` and `_port` as class attributes, because `name` can be called before `__init__` assigns them. `PymapdlPercentStyle._format` in `logging.py` defaults `instance_name` to an empty string, for records logged outside an instance adapter, such as exceptions.

## Consequences

- Error messages identify the failing instance, even in the global logger.
- `name` and log formatting work before an instance is fully initialized.
- Permitted errors (`_PERMITTED_ERRORS`) are only logged as warnings and do not raise.
