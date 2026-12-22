# ADR-0006: Retry only recoverable gRPC errors in `protect_grpc`

Status: Accepted

Date: 2026-11-25

## Context

`protect_grpc` in `errors.py` wraps the gRPC methods of `MapdlGrpc` and retries `grpc.RpcError` with exponential backoff and reconnection. Some failures cannot be repaired by replaying the call, and retrying them only delays the error or wrongly marks a live MAPDL as exited.

## Decision

`protect_grpc` raises these errors immediately instead of retrying:

- `RESOURCE_EXHAUSTED` with "Received message larger than max" is a response-size limit. It raises `MapdlgRPCError` suggesting `PYMAPDL_MAX_MESSAGE_LENGTH`.
- `UNIMPLEMENTED` means that the server refuses that method while MAPDL itself is alive. It raises `MapdlgRPCError` without marking MAPDL as exited.
- `grpc.FutureCancelledError` is raised when `_watched_call` cancels an in-flight call after the connectivity callback reports `TRANSIENT_FAILURE` or `SHUTDOWN` (ADR-0005). It becomes `MapdlConnectionError`, so the call fails fast instead of hanging. A dead channel does not prove that MAPDL died, so the message states whether the process is still running, and includes the end of the MAPDL error file unless the process is known to be alive.

Other errors are retried. When every reconnection attempt fails, `mapdl._exited` is set to `True` to stop further execution.

## Consequences

- Response-size and unimplemented-method errors cost no retry delay.
- After an `UNIMPLEMENTED` error, other commands keep working on the same instance.
- After exhausted retries the instance is unusable and raises `MapdlExitedError` on later commands; teardown still runs on `exit()` (ADR-0008).
- `is_alive`, called during retries, must not itself go through `protect_grpc` (ADR-0007).
- The `except grpc.RpcError` branch of `protect_grpc` carries a `# ADR-0006` pointer.
