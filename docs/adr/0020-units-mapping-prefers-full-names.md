# ADR-0020: Prefer full unit names over aliases

Status: Accepted

Date: 2026-11-25

## Context

MAPDL reports full names and optional short names. Case-insensitive lookup puts both in the same namespace.

## Decision

Always store the full name. Add a short name only if the key is still free.

## Consequences

A full name resolves to its own value regardless of input order. A conflicting alias is unavailable.
