# ADR-0019: Download examples with `ansys-tools-common` into PyMAPDL's persistent cache

Status: Accepted

Date: 2026-11-25

## Context

`examples/downloads.py` fetches example files from the `ansys/example-data` repository. The shared `ansys-tools-common` example downloader already handles retries and caching, but by default it stores files in a temporary directory, so they would be downloaded again in every session.

## Decision

`_retrieve_file` calls `download_manager.download_file` from `ansys-tools-common` with `destination=pymapdl.EXAMPLES_PATH`, PyMAPDL's own persistent cache directory. Before downloading, it returns the file, or its decompressed form, if it is already in `EXAMPLES_PATH`.

## Consequences

- Downloaded examples survive between sessions, and a cached example needs no network access.
- Retry and download logic is maintained in `ansys-tools-common`, not in PyMAPDL.
- `test_retrieve_file_skips_download_when_already_cached` in `tests/test_examples.py` fails if a cached file is downloaded again. The download call carries a `# ADR-0019` pointer.
