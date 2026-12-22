# ADR-0018: Check only the `mech_1` license with `ansysli_util`

Status: Accepted

Date: 2026-11-25

## Context

Before or while MAPDL starts, `LicenseChecker` in `licensing.py` checks that a license can be checked out, so a missing license is reported early. MAPDL can run with several licenses. From the most to the least complete, the ones that can solve are `ansys` (Mechanical Enterprise), `meba` (Mechanical Enterprise Solver), `mech_2` (Mechanical Premium) and `mech_1` (Mechanical Pro). `preppost` cannot solve. PyMAPDL only needs to know that a solve is possible.

## Decision

`LicenseChecker` checks out only the licenses in `LIC_TO_CHECK`, which is `["mech_1"]`, the most limited license that can solve. It runs the Ansys `ansysli_util -checkout` utility with `subprocess.Popen`. The executable path comes from the local Ansys installation and the arguments from `LIC_TO_CHECK`, not from user input, so the bandit warnings `B404` and `B603` are suppressed with `# nosec`.

## Consequences

- The check stays general: any user who can solve passes it, but it cannot tell which higher license is available, and PyMAPDL does not warn about insufficient license rights.
- Passing user input to these `subprocess` calls would invalidate the `# nosec` suppressions.
- `LIC_TO_CHECK` carries a `# ADR-0018` pointer.
