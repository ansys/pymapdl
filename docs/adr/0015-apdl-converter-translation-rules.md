# ADR-0015: Preserve APDL semantics when translating commands

Status: Accepted

Date: 2026-11-25

## Context

Prefix matching can turn `SECT` into `sectinqr` rather than `sectype`. A buffered `*GET` cannot return the immediate result that `mapdl.get` expects.

## Decision

Override automatic translation when it would change the command or its execution. Map `SECT` explicitly to `sectype` and emit `mapdl.run` for `*GET` inside `non_interactive`.

## Consequences

Buffered queries execute in MAPDL without a Python return value. New prefix collisions need explicit mappings. Conversion also preserves the input line ending rather than assuming the host OS wrote the file.
