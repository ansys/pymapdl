# ADR-0017: `PYMAPDL_START_INSTANCE` takes precedence over inferring a remote instance from an IP

Status: Accepted

Date: 2026-11-25

## Context

`resolve_start_instance` in `launcher/config.py` decides whether `launch_mapdl` starts a new local MAPDL or connects to an existing one. Three inputs can say so: the `start_instance` argument, the `PYMAPDL_START_INSTANCE` environment variable, and an IP from the `ip` argument or `PYMAPDL_IP`, which suggests a remote instance. Environments such as CI images can set `PYMAPDL_IP` globally. If the IP were checked first, an explicit `PYMAPDL_START_INSTANCE=True` would be silently overridden.

## Decision

`start_instance` is resolved in this order:

1. The explicit `start_instance` argument. `start_instance=True` together with an `ip` raises `ConfigurationError`, except for HPC launches, where MAPDL starts on a cluster node. If `PYMAPDL_START_INSTANCE` is also set, a `UserWarning` says the argument wins.
2. `PYMAPDL_START_INSTANCE`.
3. An IP from the `ip` argument or `PYMAPDL_IP` gives `False`.
4. Otherwise `True`.

## Consequences

- Setting `PYMAPDL_START_INSTANCE` is enough to choose between launching and connecting, whatever `PYMAPDL_IP` holds.
- `test_resolve_start_instance_env_var_beats_pymapdl_ip` and `test_resolve_start_instance_env_var_false_beats_pymapdl_ip` in `tests/test_launcher/test_config.py` fail if the order changes. `resolve_start_instance` carries a `# ADR-0017` pointer.
- `MapdlPool` does not follow step 2 when it gets an IP. It calls `resolve_start_instance(False, None)`, so `PYMAPDL_START_INSTANCE` is ignored there.
