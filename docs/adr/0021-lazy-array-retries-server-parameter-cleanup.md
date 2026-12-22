# ADR-0021: Retry parameter cleanup without repeating a download

Status: Accepted

Date: 2026-11-25

## Context

Reading a lazy array and deleting its temporary MAPDL parameter are separate operations. Deletion can fail after the data has arrived.

## Decision

Cache the values before cleanup. Retry pending cleanup on access, even for cached values, and clear the callback only after success.

## Consequences

The caller sees deletion errors. A later access can release the parameter without downloading it again; once released, further reads stay local.
