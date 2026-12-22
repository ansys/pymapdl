# ADR-0025: Restore both CDREAD archives through a driver file

Status: Accepted

Date: 2026-12-22

## Context

`CDREAD,ALL` needs both the IGES geometry and loads and the CDB database. A remote MAPDL session cannot discover a second file on the client. Streaming the CDB alone skips the geometry.

## Decision

Resolve both files on the client, deriving the default IGES name from the original `fname`, not the resolved CDB path. Run a driver file that imports IGES in `/AUX15`, leaves that processor, reads the CDB and returns to `/PREP7`.

## Consequences

The verbose streaming shortcut is unavailable for `ALL`. Other options can stream a single archive. The caller can supply a separate IGES path without relying on the server's working directory.
