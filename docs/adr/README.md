# Architecture decision records

## What belongs in the source?

- Delete narration. Keep license and attribution information, tool directives and Sphinx `#:` documentation.
- For a decision with a real trade-off, write one short record and put a bare `# ADR-0004` pointer at the decision site. Use the record's actual number.
- For a constraint a test can catch, add a regression test or use existing coverage. A decision can also have a test: the keepalive test guards the server's ping interval while ADR-0004 explains why PyMAPDL uses pings.
- If neither fits, keep the shortest useful reason next to the code, such as why MAPDL needs time to close a file. Fix a workaround or [track it in an issue](https://github.com/ansys/pymapdl/issues/5004) rather than leaving a guess.

## Recording a decision

Use the next available `NNNN-short-title.md`. Start with `# ADR-NNNN: Title`, status and date, then **Context** (constraint), **Decision** (choice) and **Consequences** (trade-offs). The date on a retrospective record is when it was documented.

To change an accepted decision, create a new record stating `Supersedes ADR-NNNN`, change only the old status to `Superseded by ADR-MMMM`, and update the source pointers. Keep the old file. Apart from status, correct only typos and broken links.

## Records

- [ADR-0004: Detect a dead MAPDL peer with HTTP/2 keepalive pings, not call deadlines](0004-detect-dead-mapdl-with-grpc-keepalive-pings.md)
- [ADR-0005: Cancel the in-flight gRPC call from a weakly referenced connectivity callback](0005-cancel-in-flight-grpc-call-when-channel-dies.md)
- [ADR-0006: Retry only recoverable gRPC errors in `protect_grpc`](0006-protect-grpc-retries-only-recoverable-errors.md)
- [ADR-0007: Guard each command with the cached channel state, not an `is_alive` round-trip](0007-cheap-liveness-checks-from-cached-channel-state.md)
- [ADR-0008: Tear down MAPDL in a fixed, idempotent order that is safe from `__del__`](0008-ordered-idempotent-mapdl-teardown.md)
- [ADR-0009: Order `MapdlPool` spawns and exits so no MAPDL process is orphaned](0009-mapdl-pool-spawn-and-exit-never-orphan-mapdl.md)
- [ADR-0010: Wrap listing and selection methods only when they are real MAPDL commands](0010-wrap-only-real-mapdl-command-methods.md)
- [ADR-0011: Never leave a partial or wrong node selection from `NodeSelector.select`](0011-selections-never-leave-partial-or-wrong-results.md)
- [ADR-0012: Prefix MAPDL command errors with the instance name](0012-prefix-mapdl-errors-with-instance-name.md)
- [ADR-0013: Triangulate duplicated areas, never the user's areas](0013-geometry-surfaces-from-duplicated-areas.md)
- [ADR-0014: Colour geometry plots per entity from at most 256 colours](0014-cap-geometry-plot-palette-at-256-colours.md)
- [ADR-0015: Preserve APDL semantics when translating commands](0015-apdl-converter-translation-rules.md)
- [ADR-0016: Keep `mapdl_core.py` and `mapdl_extended.py` as backward-compatible re-export facades](0016-keep-mapdl-core-and-extended-as-re-export-facades.md)
- [ADR-0017: `PYMAPDL_START_INSTANCE` takes precedence over inferring a remote instance from an IP](0017-start-instance-env-var-beats-ip-inference.md)
- [ADR-0018: Check only the `mech_1` license with `ansysli_util`](0018-license-check-via-ansysli-util.md)
- [ADR-0019: Download examples with `ansys-tools-common` into PyMAPDL's persistent cache](0019-example-downloads-use-persistent-pymapdl-cache.md)
- [ADR-0020: Prefer full unit names over aliases](0020-units-mapping-prefers-full-names.md)
- [ADR-0021: Retry parameter cleanup without repeating a download](0021-lazy-array-retries-server-parameter-cleanup.md)
- [ADR-0022: Freeze source comments that cannot move to tests or decisions](0022-ban-code-comments-with-a-ratchet.md)
- [ADR-0023: Update the gRPC mesh cache serially, elements first](0023-serial-ordered-mesh-cache-update.md)
- [ADR-0024: `pymapdl start` accepts client-side `launch_mapdl` arguments but ignores them](0024-cli-start-ignores-client-side-arguments.md)
- [ADR-0025: Restore both CDREAD archives through a driver file](0025-cdread-all-archive-order.md)
