# ADR-0007: Guard each command with the cached channel state, not an `is_alive` round-trip

Status: Accepted

Date: 2026-11-25

## Context

`MapdlGrpc._run` must refuse to send a command to a dead MAPDL, and it runs for every command. `is_alive` issues a `_ctrl("VERSION")` round-trip, and `protect_grpc` calls `is_alive` while it retries a failed call.

## Decision

`_run` in `mapdl_grpc.py` reads `channel_state`, the value cached by the connectivity callback. Only `SHUTDOWN` (channel closed) and `TRANSIENT_FAILURE` (channel could not connect) set `_exited` and raise `MapdlExitedError`. `CONNECTING` is a normal transient and must not permanently mark the instance as exited.

`_run` sets `_busy` around the command and clears it in a `finally` block, because `is_alive` short-circuits to `True` on `_busy`; a `_busy` left set would permanently disable the guard.

`is_alive` in `_mapdl_grpc/health.py` probes with `_ctrl_raw`, not `_ctrl`. `_ctrl` goes through `protect_grpc`, which calls `is_alive` while retrying, so a retried probe would recurse until `RecursionError`.

## Consequences

- The per-command guard costs no network traffic.
- A dead peer is caught by the guard only after keepalive flips the channel state (ADR-0004).
- `_ctrl_raw` used by `is_alive` must stay outside `protect_grpc`.
- The guard in `_run` and the `_ctrl_raw` probe in `is_alive` carry `# ADR-0007` pointers.
