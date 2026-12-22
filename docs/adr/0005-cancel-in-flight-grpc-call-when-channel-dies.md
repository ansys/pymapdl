# ADR-0005: Cancel the in-flight gRPC call from a weakly referenced connectivity callback

Status: Accepted

Date: 2026-11-25

## Context

A gRPC call blocked on a connection that has died never completes on its own. It hangs until MAPDL answers or the OS notices the broken connection. The channel connectivity callback runs on the gRPC `_poll_connectivity` daemon thread, which keeps the callback alive for as long as the subscription lasts.

## Decision

`MapdlGrpc` keeps the call currently in flight in `_current_call`, guarded by `_current_call_lock`, because the calling thread writes it and the connectivity callback thread reads and cancels it. `_watched_call` in `_mapdl_grpc/health.py` tracks the call with `_track_call` and `_untrack_call`.

The callback registered by `_subscribe_to_channel` in `_mapdl_grpc/connection.py` calls `_cancel_call_if_pending` only for the states in `dead_states` (`TRANSIENT_FAILURE`, `SHUTDOWN`), in which the transport is confirmed unusable.

The callback captures the instance through `weakref.ref`. A strong reference creates an uncollectable cycle (thread -> state -> callback -> mapdl -> channel -> state) that prevents `__del__` from ever running, which leaks both the instance and the polling thread.

## Consequences

- Cancellation does not bound how long a call may run while the channel stays healthy; `SOLVE` is unaffected.
- A cancelled call raises `grpc.FutureCancelledError`, which `protect_grpc` converts into `MapdlConnectionError` (ADR-0006).
- The callback must do nothing when the weak reference returns `None`.
- Other states, including `CONNECTING` and `IDLE`, never cancel a call.
- `_current_call` and the weak reference in `_subscribe_to_channel` carry `# ADR-0005` pointers.
