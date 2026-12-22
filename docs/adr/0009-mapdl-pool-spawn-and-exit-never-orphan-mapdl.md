# ADR-0009: Order `MapdlPool` spawns and exits so no MAPDL process is orphaned

Status: Accepted

Date: 2026-11-25

## Context

`MapdlPool` starts, restarts and exits MAPDL instances on several threads at once. `__init__`, `increase` and the pool monitor launch instances with `_spawn_mapdl`, and `exit`, `reduce` and `map(close_when_finished=True)` exit them on their own threads. Two problems follow.

- A single boolean "busy" flag is cleared by the first thread that finishes, while other spawns or exits are still running.
- `exit()` can run while a spawn is inside `launch_mapdl`. If the spawn stores its instance after `exit()` has gone over `_instances`, nothing ever exits that MAPDL process.

## Decision

- Spawns and exits are counted with the integers `_spawning_i` and `_exiting_i`. The `_spawning` and `_exiting` properties report busy while the counter is non-zero. `_spawn_mapdl` decrements its counter in a `finally` block.
- `_spawn_mapdl` adds its thread to `_spawn_threads` before it checks `_active`. A concurrent `exit(block=True)` then either joins that thread or the spawn sees `_active` is `False` and returns without launching.
- After `launch_mapdl` returns, `_spawn_mapdl` stores the instance in `_instances[index]` and only then checks `_active` again. An `exit()` that races with the spawn either finds the instance or has already set `_active` to `False`. In the second case the spawn exits the instance itself, logs any exit error, and clears the slot.
- `exit(block=True)` joins its exit threads, then the monitor thread, because the monitor can still start a spawn, then every thread left in `_spawn_threads`. It skips these joins when it runs on the monitor or on a spawn thread, because the monitor joins its own spawns and the wait would deadlock.

## Consequences

- No MAPDL process outlives `exit(block=True)`, and one spawn or exit finishing does not clear the busy state of the others.
- The counters are updated with `+=` and `-=` without a lock. These updates are not atomic, so the design relies on each thread pairing its increment and decrement.
- Moving the `_spawn_threads` registration after the `_active` check, or the instance store after the second `_active` check, reopens the orphan race. `test_exit_during_respawn_does_not_orphan_instance`, `test_exit_between_active_check_and_store_does_not_orphan`, `test_spawn_after_exit_does_not_launch`, `test_spawn_after_exit_cleans_up_on_exit_error` and `test_respawn_balances_spawning_counter` in `tests/test_pool.py` cover this ordering. The decision sites in `pool.py` carry `# ADR-0009` pointers.
