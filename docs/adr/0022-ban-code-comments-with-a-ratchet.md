# ADR-0022: Freeze source comments that cannot move to tests or decisions

Status: Proposed

Date: 2026-12-22

## Context

Narration drifts as code changes. A blanket ban also loses external constraints that a reader cannot infer or test. Counting comments alone lets an unrelated explanation replace one that matters.

## Decision

Apply the [comment policy](README.md) to handwritten Python under `src/ansys/mapdl/core`. Freeze remaining comments by file, text and multiplicity. The `no-new-comments` hook checks the snapshot and resolves bare ADR pointers to exactly one record.

## Consequences

Removing a comment requires `python .ci/check_no_comments.py --update`. The command only shrinks the snapshot. Moving or changing a necessary constraint requires an explicit baseline edit for review. The hook cannot judge whether an explanation belongs in a test or a decision. Generated `_commands`, license headers, tool directives and Sphinx attribute docs are outside the ratchet.
