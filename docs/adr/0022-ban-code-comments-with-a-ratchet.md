# Ban code comments in `src/` with a ratchet

Code comments in `src/ansys/mapdl/core/` drifted from the code. We deleted 1,832 of the 2,109 comments counted by `.ci/check_no_comments.py`. A re-check of 40 deleted comments, read with the surrounding code, found 12 that restated the code, 1 stale comment, 5 that excused a hack instead of fixing it, and 21 that explained why. Of those 21, 20 are kept in ADRs `0004`–`0021`, a docstring, or the code itself. We decided to ban new comments with `.ci/check_no_comments.py`, run as the `no-new-comments` pre-commit hook. The hook compares per-file comment counts against `.ci/no_comments_baseline.json`. Removing all comments in one pull request was not possible, because the rest are constraints set by MAPDL, gRPC, or the OS and need code or an ADR to replace them. A ratchet lets the count only go down.

## Consequences

- A change that adds a comment to a file in scope fails pre-commit. Express it in code, a docstring, or an ADR.
- A decision recorded in an ADR is linked from the code with a one-line pointer, `# ADR-0004`, and nothing else on the comment. Pointers are not counted. A pointer to an ADR with no file in `docs/adr/` fails, so a renamed or deleted ADR cannot leave a dangling link. Constraints that a fast test can guard also get that test, which cites the ADR in its docstring (for example `test_keepalive_pings_respect_grpc_ping_abuse_floor` for ADR `0004`).
- A change that removes comments must lower the baseline with `python .ci/check_no_comments.py --update`, so the reduction cannot be lost.
- Not counted: license headers, ADR pointers, tool directives (`noqa`, `type: ignore`, `pragma`, `fmt:`, `nosec`, `isort:`, `numpydoc ignore`, `codespell`), and Sphinx `#:` attribute doc comments.
- `src/ansys/mapdl/core/_commands/` is out of scope because it is generated (ADR `0001`); its comments are fixed in the generator.
- Hacks that comments used to excuse are tracked as tickets, not in the code.
