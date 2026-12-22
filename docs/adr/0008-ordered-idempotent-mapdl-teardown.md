# ADR-0008: Tear down MAPDL in a fixed, idempotent order that is safe from `__del__`

Status: Accepted

Date: 2026-11-25

## Context

`exit()` and `__del__` share one cleanup path, `_release_resources` in `_mapdl_grpc/lifecycle.py`. The gRPC error handlers set `_exited` when MAPDL crashes without performing any cleanup. The garbage collector may run `__del__` while it interrupts gRPC itself, and logger handlers are shared by every `Mapdl` instance in the process. Child and MPI worker processes of a local MAPDL inherit the write ends of its stdout and stderr PIPEs.

## Decision

- `exit()` calls the idempotent `_disconnect_but_leave_mapdl_running` even when `exited` is already true, so an instance marked exited by a crash still releases its resources.
- During GC-driven teardown (`cleanup_loggers=False`), a local MAPDL is stopped with `_close_process` and cached process data, and no RPCs.
- If the exit request fails, a remote instance warns that MAPDL may still be running. A local process is killed by PID anyway, so the failure is only logged at debug level.
- `_exited` is set before `_remove_temp_dir_on_exit`, so its `directory` fallback cannot query the dead server.
- Logger handlers are cleaned up only when `cleanup_loggers` is true, because GC-driven teardown could race with another live `Mapdl` instance logging through them.
- In `_close_process` (`_mapdl_grpc/processes.py`), `_kill_child_processes` runs before `_kill_process`. If a descendant still holds a PIPE write end when the PIPEs close, the drainer threads blocked in `readline()` never see EOF and `stream.close()` deadlocks on the reader's lock.
- As a further guard, `_terminate_process` closes the PIPEs with `_close_process_pipes` on a daemon thread joined with a 5 s timeout, so a close blocked by an untracked grandchild cannot hang the caller.

## Consequences

- Calling `exit()` repeatedly, or after a crash, is safe and still releases resources.
- `__del__` never issues RPCs and never touches shared logger handlers. `test_gc_cleanup_releases_local_process_without_server_rpc`, `test_remote_release_warns_when_exit_fails` and `test_local_release_does_not_warn_when_exit_fails` in `tests/test_mapdl_grpc.py` cover the GC path and exit failures.
- A stuck PIPE close is abandoned after 5 s and only logged at debug level.
- Reordering the steps in `_release_resources` or `_close_process` can reintroduce hangs or server queries after death. Those sites carry `# ADR-0008` pointers.
