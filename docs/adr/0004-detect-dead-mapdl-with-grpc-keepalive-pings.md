# ADR-0004: Detect a dead MAPDL peer with HTTP/2 keepalive pings, not call deadlines

Status: Accepted

Date: 2026-11-25

## Context

A MAPDL server can stop answering (crash, network partition, silently dropped connection) while the client is idle or blocked in a long call, and the OS may take a long time to notice the broken TCP connection. Calls such as `SOLVE` can legitimately run for hours.

grpc-core's default server-side ping-abuse policy requires at least 5 minutes between two "no data" pings while a call is in flight. On the third closer ping it sends `GOAWAY` (`too_many_pings`), which drops the call.

## Decision

`DEFAULT_GRPC_OPTIONS` in `_mapdl_grpc/transport.py` (re-exported from `mapdl_grpc.py`) enables HTTP/2 keepalive pings: `grpc.keepalive_time_ms` and `grpc.http2.min_time_between_pings_ms` are `KEEPALIVE_TIME_MS`, `grpc.keepalive_timeout_ms` is 10 s, `grpc.keepalive_permit_without_calls` is on, and `grpc.http2.max_pings_without_data` is 0. No individual call gets a deadline.

`KEEPALIVE_TIME_MS` is 330 000 ms. That is 10% above the 5-minute floor, so timer jitter cannot land a ping just inside the window.

Rejected options:

- Per-call deadlines, because they would cut off legitimate long-running commands such as `SOLVE`.
- Resetting the server's ping strike counter with a background RPC, because MAPDL mixes up the replies of concurrent calls (a `Ctrl` reply replaces the output of a running command) and can crash under such load.

## Consequences

- A dead peer flips `channel_state` to `TRANSIENT_FAILURE` within about `keepalive_time_ms` + `keepalive_timeout_ms` (5.5 minutes plus 10 s), not seconds. Long calls on a healthy channel are never cut off.
- Detection surfaces as a channel state change; the connectivity callback (ADR-0005) and the per-command guard (ADR-0007) act on it.
- Lowering `KEEPALIVE_TIME_MS` below 5 minutes drops long calls against default gRPC servers. `test_keepalive_pings_respect_grpc_ping_abuse_floor` in `tests/test_mapdl_grpc.py` fails if it does, and `KEEPALIVE_TIME_MS` carries a `# ADR-0004` pointer.
