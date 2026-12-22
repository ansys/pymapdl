# ADR-0023: Update the gRPC mesh cache serially, elements first

Status: Accepted

Date: 2026-11-25

## Context

`MeshGrpc._update_cache` in `mesh_grpc.py` refreshes four caches from MAPDL: elements (`_update_cache_elem`), element types (`_update_cache_element_desc`), node numbers (`_update_cache_nnum`) and node coordinates (`_update_node_coord`). The MAPDL gRPC server serves one request at a time; overlapping requests have crashed it with a segmentation violation. These updates once ran on several threads; #4738 serialised them with a lock and #4753 removed the threads.

`_update_cache_nnum`, `_update_cache_element_desc` and `_update_node_coord` each hold `_thread_lock_grpc` while they talk to MAPDL. `_update_cache_elem` does not: it issues several requests, including `get_array` through `MeshGrpc.enum`, and is not guarded by the lock.

## Decision

Run the four updates one after another in the calling thread, in the order elements, element types, node numbers, node coordinates. `_update_cache_elem` runs first, so it finishes before any lock-guarded update starts. `_thread_lock_grpc` serialises mesh requests that other threads issue through the cache properties.

## Consequences

- Only one mesh-related request is in flight at a time.
- The call order in `_update_cache` is load-bearing. Running the updates in parallel or moving `_update_cache_elem` later requires guarding it with `_thread_lock_grpc` first.
- `TestUpdateCacheIsSerial` in `tests/test_mesh_grpc.py` checks the order and that every update runs in the calling thread.
