"""Resolve and check the target an approved action will act on.

An approval binds an execution target: the host, the server identity, its transport
and any enrolled peer metadata. Two checks use it:

- ``identity()`` builds the target for the approval snapshot, including the
  preflight a delegation/handoff/plan tool adds.
- ``assert_authorized()`` refuses to dispatch to a server that was not declared an
  execution target at the composition root.

Both used to be private methods on ``OdessyAgent``, mixed into the turn loop. They
are pure with respect to turn state — they read only construction-time inputs — so
they live here and can be tested without building an agent.
"""

from __future__ import annotations

from typing import Any, Mapping


class ExecutionTargetResolver:
    """Build target identities and enforce the declared-target boundary.

    ``authorized_targets`` are the server objects the composition root wrapped in
    ``ExecutionTarget``. The delegation providers are optional: an agent without
    delegation simply never resolves those tools' targets. They are passed in as
    objects rather than read off an agent so this check has no hidden dependencies.
    """

    def __init__(
        self,
        authorized_targets: tuple[Any, ...],
        *,
        delegation_jobs: Any = None,
        delegation_runs: Any = None,
        delegation_plan_runs: Any = None,
    ) -> None:
        self._authorized = tuple(authorized_targets)
        self._jobs = delegation_jobs
        self._runs = delegation_runs
        self._plan_runs = delegation_plan_runs

    def identity(self, action: Any, registry: Mapping[str, tuple[Any, Any]]) -> dict[str, Any]:
        """The execution target an approval for ``action`` must bind to."""

        name = action.name
        _, server = registry[name]
        host = 'laptop' if name.startswith('laptop.') else 'local'
        config = getattr(server, 'config', None)
        if config is not None:
            host = config.name
        target: dict[str, Any] = {
            'host': host,
            'server_identity': str(id(server)),
            'transport': server if isinstance(server, str) else type(server).__qualname__,
        }
        if config is not None:
            # A paired host carries its enrolled alias here, so the approval binds the
            # peer identity the operator enrolled rather than just a namespace string.
            target.update(dict(getattr(config, 'target_metadata', {}) or {}))
        if name in {'ssh.run', 'device.status', 'device.image', 'servo.move', 'servo.gesture'}:
            operation_identity = getattr(server, 'operation_identity', None)
            execution_identity = getattr(server, 'execution_identity', None)
            if callable(operation_identity):
                target.update(operation_identity(name, action.arguments))
            elif callable(execution_identity):
                target.update(execution_identity(action.arguments))
        if name == 'agent.delegate':
            if self._jobs is None:
                raise PermissionError('Delegation target preflight is unavailable')
            target.update(self._jobs.preflight_submission(**action.arguments))
        if name in {'agent.run', 'agent.run_continue'}:
            if self._runs is None:
                raise PermissionError('Handoff target preflight is unavailable')
            check = self._runs.preflight_start if name == 'agent.run' else self._runs.preflight_continue
            target.update(check(**action.arguments))
        if name in {'agent.plan_run', 'agent.plan_continue'}:
            if self._plan_runs is None:
                raise PermissionError('Plan target preflight is unavailable')
            check = self._plan_runs.preflight_plan if name == 'agent.plan_run' else self._plan_runs.preflight_continue
            target.update(check(**action.arguments))
        return target

    def assert_authorized(self, name: str, registry: Mapping[str, tuple[Any, Any]]) -> None:
        """Refuse a server that is reachable but not a declared execution target.

        The action is refused in full, not merely sent unconfined: an undeclared
        target is not an execution target at all, and running there without a
        boundary would be the same as treating reachability as trust.
        """

        entry = registry.get(name)
        if entry is None:
            # An unknown tool is the dispatcher's error to report, not this one's.
            return
        _, server = entry
        if not any(server is target for target in self._authorized):
            raise PermissionError(
                f"{name} would act on a server that is not a declared execution target; "
                "wrap the server in ExecutionTarget at the composition root to authorize it"
            )
