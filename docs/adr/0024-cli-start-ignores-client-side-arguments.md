# ADR-0024: `pymapdl start` accepts client-side `launch_mapdl` arguments but ignores them

Status: Accepted

Date: 2026-11-25

## Context

`pymapdl start` in `cli/start.py` replicates `launch_mapdl` from the command line, so users can reuse the options they know. It only starts a local MAPDL process with `launch_mapdl_process` and prints its address. It never builds a client, so options that configure the client or the connection, such as `mode`, `cleanup_on_exit`, `start_instance`, `ip`, `clear_on_connect` or `log_apdl`, have nothing to act on.

## Decision

`start_cli` accepts every `launch_mapdl` option for parity. The client-side ones are collected in `ignored_arguments`. Each one that is set prints a `Warn:` line saying it is not allowed in the CLI and is ignored, and it is not passed to `start`.

## Consequences

- Scripts that pass `launch_mapdl` options to `pymapdl start` keep working, but the client-side options have no effect.
- A new `launch_mapdl` option that only affects the client goes into `ignored_arguments`.
- The `test_start_command_warns_*` tests in `tests/test_cli.py` cover the warnings. `ignored_arguments` carries a `# ADR-0024` pointer.
