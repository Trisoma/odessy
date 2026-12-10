from __future__ import annotations

import functools
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from odessy.execution.contract import (
    ESCALATION_TARGETS,
    WIDER_MODES,
    ExecutionPolicy,
    IsolationRequirement,
    Mode,
    Requirement,
)
from odessy.execution.escalation import (
    EscalationApproval,
    EscalationArgumentError,
    EscalationDeniedError,
    EscalationRequest,
    approve_escalation,
    validate_escalation_args,
)
from odessy.authority.command_rules import (
    CHAINING,
    FILE_READERS,
    changes_file_named,
    classify_command,
    matches_allow,
    matches_confirm,
    only_installs,
)
from odessy.config.commands import matches_preapproved
from odessy.config.sandbox import DEFAULT_SETTINGS, SandboxSettings
from odessy.tools.catalog import (
    BUILTIN_TOOLS,
    COLLABORATION_INSPECT_TOOLS,
    COLLABORATION_TOOLS,
    PATH_ARGUMENTS,
    PROCESS_TOOLS,
    READ_ONLY_TOOLS,
    target_of,
)
from odessy.tools.external_tools import ExternalTool, external_tool
from odessy.runtime.types import PolicyDecision, ToolRequest
from odessy.authority.workspace_authority import (
    WorkspaceAuthority,
    WorkspaceAuthorityError,
    is_later_effect_path,
)

#: The tools whose action spawns a process, and which therefore have an *execution*
#: isolation mode at all.
#:
#: The scoping is deliberate. What this excludes is "execution isolation does not apply
#: to this action", NOT "this action needs no security boundary". Capability classes
#: outside process execution carry their own requirement semantics: a managed-device
#: write is not a process and is still a privileged capability, so it must bring its
#: own answer rather than being waved through by the ``None`` this produces.
_PROCESS_TOOL_NAMES = PROCESS_TOOLS

#: The two arguments that together ask for a wider sandbox mode. They travel as a
#: pair; see :func:`validate_escalation_args`.
_ESCALATION_ARGUMENT_NAMES = frozenset({"sandbox_permissions", "justification"})

#: The mode each authority outcome implies for a process-spawning action.
#:
#: The mapping is derived from the authority decision rather than from a *second*
#: pass over the command rules. Re-evaluating the command could disagree with the
#: first pass, and the authority answer and the isolation answer would then be
#: describing different actions.
#:
#: ``deny`` is absent on purpose: a denied action never reaches a mode.
_MODE_BY_OUTCOME: dict[str, Mode] = {
    "allow": "read-only",
    "confirm": "workspace-write",
}

@dataclass(frozen=True)
class OdessyPolicy:
    """Deny-by-default v0.1.0 policy gate for model-proposed tool calls.

    Every decision names its ``rule``: a stable identifier for the turn log, the audit
    log and ``python -m odessy permissions check``, unlike the reason, which may quote
    arguments.
    """

    workspace_root: Path
    allowed_tools: set[str] | None = None
    normal_timeout: int = 10
    max_timeout: int = 30
    #: How strict this policy is about isolation, in the execution contract's
    #: vocabulary. ``required`` means an absolute boundary was demanded, so a mode
    #: providing no confinement can never be granted -- not even by an approved
    #: escalation. Defaults to ``preferred`` because that accepts a weaker boundary,
    #: which is the behaviour every existing caller already has.
    isolation: IsolationRequirement = "preferred"
    #: Command prefixes the user approved in advance for this workspace, from
    #: ``commands.toml`` (``odessy.config.commands``). Only ``terminal.run``.
    preapproved_commands: tuple[tuple[str, ...], ...] = ()
    #: Files and folders the agent may not change: the hooks file, its folder and the
    #: hook scripts (``odessy.runtime.hooks.protected_paths``), ``sandbox.toml`` and
    #: ``commands.toml``. A hook runs as the user outside the sandbox and the other two
    #: decide what is asked, so writing any of them would be a way out.
    protected_paths: tuple[Path, ...] = ()
    #: Isolation for the paired laptop's commands when it differs from ``isolation``
    #: (``sandbox.toml`` ``[targets.laptop]``, or ``auto`` resolved per target).
    target_isolation: Mapping[str, IsolationRequirement] = field(default_factory=dict)
    #: How commands are confined beyond their mode (``sandbox.toml``): network,
    #: hidden paths, extra writable folders, limits, and whether escalation is asked.
    sandbox: SandboxSettings = DEFAULT_SETTINGS
    #: What the sandbox can do on each target: ``{target: {mode: (provider, enforcement)}}``
    #: (``odessy.execution.posture``). A target missing here is one this side cannot
    #: probe, such as the paired laptop.
    posture: Mapping[str, Mapping[str, tuple[str, str]]] = field(default_factory=dict)
    #: What that sandbox cannot do on each target even when asked:
    #: ``{target: {mode: limitations}}`` (``odessy.execution.posture.limitations_when_asked``),
    #: in the execution contract's vocabulary (``cannot_restrict_network``, ...). The
    #: approval prompt reads it so a setting the host cannot enforce is not shown as
    #: enforced.
    limitations: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)

    def identity(self) -> "OdessyPolicy":
        """What an approval binds to. A wrapper delegates this to the policy it wraps."""

        return self

    def isolation_for(self, tool_name: str) -> IsolationRequirement:
        """The isolation requirement for a command on the tool's target."""

        return self.target_isolation.get(_target(tool_name), self.isolation)

    def execution_arguments(
        self, request: ToolRequest, mode: Mode, decision: PolicyDecision | None = None
    ) -> dict[str, Any]:
        """The rest of the sandbox decision for one command, sent with its mode.

        A command the policy ran without asking gets ``network.read_only`` (deny by
        default); one you confirmed gets ``network.workspace_write``, except that a
        package install keeps the network it exists to use. A rule that cut this
        call's network (``decision.network``) has the last word.
        """

        network = self.sandbox.network_for(mode)
        command = request.arguments.get("command")
        if network == "deny" and mode == "workspace-write" and isinstance(command, str):
            if only_installs(command):
                network = "allow"
        if decision is not None and decision.network == "deny":
            network = "deny"
        arguments: dict[str, Any] = {"network": network, "hidden_paths": list(self.sandbox.hidden_paths)}
        if self.sandbox.extra_writable:
            arguments["extra_writable"] = list(self.sandbox.extra_writable)
        if self.sandbox.limits is not None:
            arguments["limits"] = self.sandbox.limits.to_arguments()
        return arguments

    def execution_plan(self, request: ToolRequest, decision: PolicyDecision) -> dict[str, Any] | None:
        """Where this call would run, or None when it spawns no process.

        The one answer the approval prompt and its snapshot, the hooks, the audit log and
        ``permissions check`` all read. ``provider`` and ``enforcement`` are a forecast
        (the host decides at the call), and None on a target this side cannot probe.
        """

        if request.name=='ssh.run':
            return {'target':'ssh','mode':'danger-full-access','isolation':'preferred',
                    'network':'allow','provider':'openssh','enforcement':'none'}
        mode = self._effective_mode(request, decision)
        if mode is None:
            return None
        target = request.arguments.get("sandbox_permissions")
        if target in ESCALATION_TARGETS:
            mode = target
        host = _target(request.name)
        forecast = self.posture.get(host, {}).get(mode)
        if mode == "danger-full-access":
            forecast = ("unconfined", "none")
        provider, enforcement = forecast if forecast is not None else (None, None)
        arguments = self.execution_arguments(request, mode, decision)
        plan: dict[str, Any] = {
            "target": host,
            "mode": mode,
            "isolation": self.isolation_for(request.name),
            "network": arguments["network"],
            "provider": provider,
            "enforcement": enforcement,
        }
        # Asked for, but not something this host's sandbox can hold to.
        gaps = () if mode == "danger-full-access" else self.limitations.get(host, {}).get(mode, ())
        unenforced = []
        if arguments["network"] == "deny" and "cannot_restrict_network" in gaps:
            unenforced.append("network")
        if arguments["hidden_paths"] and "cannot_hide_paths" in gaps:
            unenforced.append("hidden_paths")
        if unenforced:
            plan["unenforced"] = unenforced
        return plan

    @property
    def authority(self) -> WorkspaceAuthority:
        return WorkspaceAuthority(Path(self.workspace_root))

    def evaluate(self, request: ToolRequest) -> PolicyDecision:
        external = external_tool(request.name)
        if external is not None:
            return self._evaluate_external(external, request)
        allowed_tools = self.allowed_tools if self.allowed_tools is not None else BUILTIN_TOOLS
        if request.name not in allowed_tools:
            return PolicyDecision(
                action="deny",
                reason=f"Tool is not allowed: {request.name}",
                risk="high",
                rule="tool_not_allowed",
            )
        if request.name == 'device.lookup':
            from odessy.devices.hardware import display_alias
            try:
                if set(request.arguments) != {'alias'}:
                    raise ValueError('Provide exactly one display alias.')
                display_alias(request.arguments['alias'])
            except ValueError as error:
                return PolicyDecision('deny', str(error), 'low', rule='tool_arguments')
            return PolicyDecision('allow', 'Look up enabled device names without dispatch', 'low', rule='device_lookup')
        if request.name == 'device.photo':
            return PolicyDecision('allow', 'Read a photo already captured in this chat', 'low', rule='device_photo_read')
        if request.name == 'device.image':
            if (set(request.arguments) != {'device_id'} or
                    not isinstance(request.arguments.get('device_id'), str) or
                    not 0 < len(request.arguments['device_id']) <= 160):
                return PolicyDecision('deny', 'Name exactly one device identity', 'high', rule='tool_arguments')
            return PolicyDecision('confirm', 'Approve one photo on the exact device', 'high', rule='device_exact_target')
        if request.name in {'servo.move', 'servo.gesture'}:
            from odessy.devices.servo_plan import validate_motion_arguments
            try:
                validate_motion_arguments(request.name, request.arguments)
            except ValueError as error:
                return PolicyDecision('deny', str(error), 'high', rule='tool_arguments')
            action = 'gesture and repeat count' if request.name == 'servo.gesture' else 'ordered servo sequence'
            return PolicyDecision('confirm', f'Approve the exact target and {action}', 'high', rule='device_exact_target')
        if request.name == 'device.status':
            if (set(request.arguments) != {'device_id'} or
                    not isinstance(request.arguments.get('device_id'), str) or
                    not request.arguments['device_id'] or len(request.arguments['device_id']) > 160):
                return PolicyDecision('deny', 'Name exactly one device identity', 'high', rule='tool_arguments')
            return PolicyDecision('confirm', 'Run this operation on the exact selected device', 'medium', rule='device_exact_target')
        if request.name=='ssh.run':
            if self.isolation_for('ssh.run')=='required':
                return PolicyDecision('deny','SSH cannot enforce the required remote sandbox','high',rule='ssh_isolation_required')
            command=request.arguments.get('command');timeout=request.arguments.get('timeout',20)
            if (set(request.arguments)-{'command','timeout','target'}
                    or ('target' in request.arguments and (not isinstance(request.arguments['target'], str) or not request.arguments['target']))
                    or not isinstance(command,str)
                    or not command.strip() or len(command)>8192 or any(c in command for c in '\x00\r\n')
                    or type(timeout) is not int or not 1<=timeout<=60):
                return PolicyDecision('deny','Invalid SSH command or timeout','high',rule='tool_arguments')
            finding=classify_command(command)
            if finding is not None and finding.action=='deny':
                return PolicyDecision('deny',finding.reason,'high',rule=finding.rule)
            return PolicyDecision('confirm','Remote SSH command runs with the remote account permissions and no sandbox',
                                  'high',rule='ssh_exact_command')
        if request.name == "user.ask":
            from odessy.interaction.context import current_interactions
            if _ESCALATION_ARGUMENT_NAMES & set(request.arguments):
                return PolicyDecision("deny", "Clarification cannot request sandbox permissions", "high", rule="sandbox_arguments")
            if current_interactions() is None:
                return PolicyDecision("deny", "No clarification interaction is available", "low", rule="no_interaction")
            return PolicyDecision("allow", "Ask for information; answers grant no authority", "low", rule="user_ask")
        if request.name in COLLABORATION_TOOLS:
            if _ESCALATION_ARGUMENT_NAMES & set(request.arguments):
                return PolicyDecision("deny", "Collaboration tools do not accept sandbox escalation arguments", "high", rule="sandbox_arguments")
            from odessy.collaboration.context import current_service
            service = current_service()
            if service is None or not service.config.settings.enabled:
                return PolicyDecision("deny", "Collaboration is not enabled", "medium", rule="collaboration_off")
            if request.name in COLLABORATION_INSPECT_TOOLS:
                return PolicyDecision("allow", "Inspect or cancel an authorized collaboration job", "low", rule="collaboration_job")
            if request.name == "model.consult":
                participant = request.arguments.get("participant") or service.config.settings.default_participant
                profile = service.config.participants.get(participant)
                if profile is None or "consult" not in profile.capabilities:
                    return PolicyDecision("deny", "Participant or capability is not configured", "medium", rule="collaboration_participant")
                if not service.config.settings.automatic:
                    return PolicyDecision("deny", "Automatic consultation is disabled; request it explicitly", "medium", rule="collaboration_consult")
                return PolicyDecision("allow", "Consultation enabled by user settings; advice only", "low", rule="collaboration_consult")
            return collaboration_decision(request, service.config.participants,
                                          default_participant=service.config.settings.default_participant)
        if request.name not in _PROCESS_TOOL_NAMES:
            # A silent no-op would be worse than a refusal: a model that asks to widen
            # the sandbox on an action the sandbox does not govern would otherwise be
            # told nothing. Note the message is scoped to sandbox modes, which are the
            # process-execution vocabulary, and says nothing about whether the action
            # is privileged by some other means.
            stray = _ESCALATION_ARGUMENT_NAMES & set(request.arguments)
            if stray:
                name = sorted(stray)[0]
                return PolicyDecision(
                    "deny",
                    f"{request.name} does not accept {name}: sandbox modes govern "
                    "process-spawning actions, and this action spawns no process",
                    "medium",
                    rule="sandbox_arguments",
                )
        if request.name == "time.now" and request.arguments:
            return PolicyDecision(
                action="deny",
                reason="time.now does not accept arguments",
                risk="low",
                rule="tool_arguments",
            )
        if request.name == "calculator.eval":
            expression = request.arguments.get("expression")
            if set(request.arguments) != {"expression"}:
                return PolicyDecision(
                    action="deny",
                    reason="calculator.eval accepts only an expression argument",
                    risk="low",
                    rule="tool_arguments",
                )
            if not isinstance(expression, str) or not expression.strip():
                return PolicyDecision(
                    action="deny",
                    reason="calculator.eval requires a non-empty expression",
                    risk="low",
                    rule="tool_arguments",
                )
            return PolicyDecision(
                action="allow",
                reason="calculator.eval allowed as a read-only arithmetic tool",
                risk="low",
                rule="read_only_tool",
            )
        if request.name in _READ_ONLY_TOOL_NAMES:
            return self._evaluate_read_only_tool(request)
        if request.name in PROCESS_TOOLS:
            return self._evaluate_terminal_run(request)
        if request.name == "filesystem.write":
            return self._evaluate_filesystem_write(request)
        if request.name == "log.append":
            return self._evaluate_log_append(request)
        if request.name == "time.now":
            return PolicyDecision("allow", "time.now reads the clock", "low", rule="read_only_tool")
        # A tool on the list that no rule above knows has no decision to give it.
        return PolicyDecision("deny", f"No policy rule covers {request.name}", "high", rule="tool_without_rule")

    def _evaluate_terminal_run(self, request: ToolRequest) -> PolicyDecision:
        """The command's decision, then the timeout, which can only make it stricter.

        The timeout comes from the model. Judged first, it decided a call before any
        other rule looked at it, so `rm -rf .` with a timeout of 31 was only confirmed.
        """

        decision = self._judge_command(request)
        timeout = request.arguments.get("timeout", self.normal_timeout)
        if decision.action == "deny" or timeout <= self.max_timeout:
            return decision
        reason = f"{request.name} timeout {timeout} exceeds the normal execution scope"
        if decision.action == "allow":
            # Confirming a long read must not let it write.
            return PolicyDecision("confirm", reason, "medium", rule="command_timeout", mode_outcome="allow")
        return replace(decision, reason=f"{decision.reason}; {reason}", preapproved=False)

    def _judge_command(self, request: ToolRequest) -> PolicyDecision:
        tool_name = request.name
        command = request.arguments.get("command")
        cwd = request.arguments.get("cwd", ".")
        timeout = request.arguments.get("timeout", self.normal_timeout)

        if not isinstance(command, str) or not command.strip():
            return PolicyDecision("deny", f"{tool_name} requires a non-empty command", "high", rule="tool_arguments")
        if not isinstance(cwd, str) or not cwd.strip():
            return PolicyDecision("deny", f"{tool_name} requires a valid cwd", "high", rule="tool_arguments")
        if not isinstance(timeout, int):
            return PolicyDecision("deny", f"{tool_name} timeout must be an integer", "high", rule="tool_arguments")
        if timeout < 1:
            return PolicyDecision(
                "deny",
                f"{tool_name} timeout must be between 1 and the maximum execution scope",
                "high",
                rule="tool_arguments",
            )

        escalation_denial = self._check_escalation_arguments(request.arguments)
        if escalation_denial is not None:
            return escalation_denial

        cwd_decision = (
            self._check_workspace_cwd(cwd, tool_name) if tool_name == "terminal.run" else _check_foreign_cwd(cwd, tool_name)
        )
        if cwd_decision is not None:
            return cwd_decision

        lowered = command.strip().lower()
        tokens = lowered.replace("\\", "/").split()

        # The laptop has its own files; these paths are this machine's.
        if tool_name == "terminal.run" and _names_protected_path(lowered, self.protected_paths):
            return PolicyDecision(
                "deny",
                f"{tool_name} denied because it names Odessy's own configuration, which the agent may not change",
                "high",
                rule="protected_config",
            )

        finding = classify_command(command)
        if finding is not None:
            if finding.action == "deny":
                return PolicyDecision("deny", f"{tool_name} denied because {finding.reason}", "high", rule=finding.rule)
            return PolicyDecision(
                "confirm", f"{tool_name} requires confirmation because {finding.reason}", "high", rule=finding.rule
            )
        # This side cannot see the laptop's files: a link there is not visible here, so
        # whether a reader stays in that workspace is for a person to judge.
        read_only = matches_allow(lowered, tokens) or (
            tool_name == "terminal.run" and self._reads_workspace_files(command, cwd, tokens)
        )
        if (
            tool_name == "terminal.run"
            and not read_only
            and matches_preapproved(command, self.preapproved_commands)
        ):
            return PolicyDecision(
                "confirm",
                f"{tool_name} approved in advance for this workspace in commands.toml",
                "medium",
                rule="command_preapproved",
                preapproved=True,
            )
        if matches_confirm(lowered, tokens):
            return PolicyDecision(
                "confirm",
                f"{tool_name} requires confirmation because the command may modify state",
                "medium",
                rule="command_write",
            )
        if read_only and tokens[0] == "git" and self._read_only_is_unconfined(tool_name):
            # A repository's own config can make a git read run a program. Allowing one
            # unasked rests on read-only mode, and this host cannot enforce it.
            return PolicyDecision(
                "confirm",
                f"{tool_name} requires confirmation because no sandbox here can keep a repository's git config read-only",
                "medium",
                rule="command_unconfined_read",
                mode_outcome="allow",
            )
        if read_only:
            return PolicyDecision(
                "allow",
                f"{tool_name} allowed as a read-only workspace command",
                "low",
                rule="command_read_only",
            )
        return PolicyDecision(
            "confirm",
            f"{tool_name} requires confirmation because the command is outside the low-risk allow rules",
            "medium",
            rule="command_default",
        )

    def _read_only_is_unconfined(self, tool_name: str) -> bool:
        forecast = self.posture.get(_target(tool_name), {}).get("read-only")
        return forecast is not None and forecast[1] == "none"

    def _reads_workspace_files(self, command: str, cwd: str, tokens: list[str]) -> bool:
        """A file-printing command (``cat``, ``Get-Content``, ...) whose files are all here.

        Listing a directory reveals names; printing a file reveals its contents, so a
        reader runs unasked only when every argument resolves inside the workspace and
        names no credential file. Anything else (a path outside, ``~``, a variable) is
        left to the confirmation rule, not denied.
        """

        if not tokens or tokens[0] not in FILE_READERS or CHAINING.search(command.lower()):
            return False
        arguments = [part.strip("'\"") for part in command.split()[1:]]
        paths = [part for part in arguments if part and not part.startswith("-")]
        if not paths or any(mark in part for part in paths for mark in ("$", "%", "~")):
            return False
        for part in paths:
            try:
                resolved = self.authority.resolve_path(str(Path(cwd) / part), must_exist=False)
            except WorkspaceAuthorityError:
                return False
            if resolved.sensitive:
                return False
        return True

    def _check_escalation_arguments(
        self, arguments: dict[str, Any]
    ) -> PolicyDecision | None:
        """Deny a malformed escalation ask, or return None when there is none.

        :meth:`evaluate` must stay *total* -- the agent loop treats a raised error from
        it as a bug rather than an outcome -- so the pairing rule is enforced here as a
        denial. :func:`validate_escalation_args` remains the single source of truth for
        what the rule is, so the two boundaries cannot drift apart.
        """

        target = arguments.get("sandbox_permissions")
        justification = arguments.get("justification")
        if target is None and justification is None:
            return None
        if target is not None and not isinstance(target, str):
            return PolicyDecision(
                "deny", "invalid escalation: sandbox_permissions must be a mode string", "medium", rule="sandbox_arguments"
            )
        if justification is not None and not isinstance(justification, str):
            return PolicyDecision(
                "deny", "invalid escalation: justification must be a sentence", "medium", rule="sandbox_arguments"
            )
        try:
            validate_escalation_args(target, justification)
        except EscalationArgumentError as exc:
            return PolicyDecision("deny", str(exc), "medium", rule="sandbox_arguments")
        if target not in ESCALATION_TARGETS:
            # The schema advertises the closed vocabulary; this is the per-call truth.
            return PolicyDecision(
                "deny",
                f"unknown sandbox_permissions target: {target}",
                "medium",
                rule="sandbox_arguments",
            )
        return None

    def _effective_mode(self, request: ToolRequest, decision: PolicyDecision) -> Mode | None:
        """The mode this action's process runs under, or ``None`` if it spawns none.

        ``None`` is scoped to the execution axis, never read as "no boundary needed";
        see :meth:`requirement_for`.
        """

        if request.name not in _PROCESS_TOOL_NAMES:
            return None
        if decision.action == "deny":
            return None
        return _MODE_BY_OUTCOME.get(decision.mode_outcome or decision.action)

    def requirement_for(
        self, request: ToolRequest, decision: PolicyDecision
    ) -> Requirement | None:
        """The *execution* isolation requirement for one already evaluated action.

        The decision is passed in rather than recomputed so the requirement describes
        the same action the authority layer just judged.

        Returns ``None`` when the execution axis does not govern the action -- that is,
        when it spawns no process. ``None`` means "this axis of control does not apply
        here", not "no boundary is needed". A managed-device write is not a process and
        is still a privileged capability, so a device provider brings its own
        requirement semantics instead of inheriting this function's answer.
        """

        mode = self._effective_mode(request, decision)
        if mode is None:
            return None
        return Requirement(
            policy=ExecutionPolicy(
                mode=mode,
                workspace_root=str(self.workspace_root),
            ),
            isolation=self.isolation_for(request.name),
        )

    def preflight_execution_mode(
        self, request: ToolRequest, decision: PolicyDecision
    ) -> Mode | None:
        """Validate the final candidate mode without contacting an approval channel."""
        effective = self._effective_mode(request, decision)
        target = request.arguments.get("sandbox_permissions")
        justification = request.arguments.get("justification")
        if target is not None and not isinstance(target, str):
            raise EscalationArgumentError("invalid escalation: sandbox_permissions must be a mode string")
        if justification is not None and not isinstance(justification, str):
            raise EscalationArgumentError("invalid escalation: justification must be a sentence")
        validate_escalation_args(target, justification)
        if target is None:
            return effective
        if effective is None:
            raise EscalationDeniedError("This action has no execution mode to escalate")
        if target not in ESCALATION_TARGETS:
            raise EscalationArgumentError(f"unknown sandbox_permissions target: {target}")
        setting = self.sandbox.escalation_for(_target(request.name))
        if setting == "never":
            raise EscalationDeniedError("sandbox escalation is turned off in sandbox.toml (escalation = \"never\")")
        if setting == "workspace-write-only" and target == "danger-full-access":
            raise EscalationDeniedError(
                'sandbox escalation to "danger-full-access" is turned off in sandbox.toml '
                '(escalation = "workspace-write-only")'
            )
        if target == "danger-full-access" and self.isolation_for(request.name) == "required":
            raise EscalationDeniedError(
                f'sandbox escalation to "{target}" is refused because isolation is '
                "required and this mode provides no confinement"
            )
        if target not in WIDER_MODES.get(effective, ()):
            raise EscalationDeniedError(
                f'sandbox escalation to "{target}" is not strictly wider than this call\'s current "{effective}" mode'
            )
        return target

    async def resolve_execution_mode(
        self,
        request: ToolRequest,
        decision: PolicyDecision,
        *,
        approval: EscalationApproval,
    ) -> Mode:
        """Resolve the mode one process-spawning action runs under, before it runs.

        Without an escalation ask this is just the effective mode. With one, the
        request goes through the full choreography in
        :func:`odessy.execution.escalation.approve_escalation`: strict widening against
        the *effective* mode, then the approval channel, then the outcome. An approved
        escalation is a new call under a wider policy, never a mutated one.
        """

        candidate = self.preflight_execution_mode(request, decision)
        effective = self._effective_mode(request, decision)
        if effective is None:
            raise ValueError(
                f"{request.name} does not spawn a process, so it has no isolation mode"
            )

        target = request.arguments.get("sandbox_permissions")
        if target is None:
            return candidate

        justification = request.arguments.get("justification")
        return await approve_escalation(
            EscalationRequest(
                requested_mode=target,
                justification=justification if justification is not None else "",
                effective_mode=effective,
                subject="command",
            ),
            approval,
        )

    def _evaluate_external(self, tool: ExternalTool, request: ToolRequest) -> PolicyDecision:
        """A tool from a configured third-party server.

        Only the user's config can relax a decision. What the server says about its
        own tools (its annotations) is used in one way only: on a server the user
        marked ``trusted``, a tool annotated read-only and not destructive runs
        without confirmation. Everything else needs the user's yes.
        """

        name = request.name
        server = tool.server
        stray = _ESCALATION_ARGUMENT_NAMES & set(request.arguments)
        if stray and not ({"properties"} <= set(tool.input_schema) and stray <= set(tool.input_schema["properties"])):
            return PolicyDecision(
                "deny",
                f"{name} does not accept {sorted(stray)[0]}: sandbox modes govern Odessy's own "
                "command tools, not third-party tools",
                "medium",
                rule="sandbox_arguments",
            )

        configured = server.tool_policies.get(tool.remote_name)
        if configured == "deny":
            return PolicyDecision("deny", f"{name} is denied by the {server.name} server's config", "high", rule="config_deny")

        # Path arguments the user declared are held to the workspace, whatever the
        # tool-level policy says: an `allow` covers the tool, not where it reaches.
        for argument in server.workspace_paths:
            value = request.arguments.get(argument)
            if isinstance(value, str):
                decision = self._check_workspace_path(value, name)
                if decision is not None:
                    return replace(decision, rule="workspace_path")

        if configured == "allow":
            return PolicyDecision("allow", f"{name} is allowed by the {server.name} server's config", "low", rule="config_allow")
        if configured == "confirm":
            return PolicyDecision("confirm", f"{name} requires confirmation by the {server.name} server's config", "medium", rule="config_confirm")
        if server.trust != "trusted":
            return PolicyDecision(
                "confirm",
                f"{name} requires confirmation because the {server.name} server is not marked trusted",
                "medium",
                rule="untrusted_server",
            )
        if tool.read_only is True and tool.destructive is not True:
            return PolicyDecision(
                "allow",
                f"{name} is annotated read-only by the trusted {server.name} server",
                "low",
                rule="trusted_read_only",
            )
        why = "annotated destructive" if tool.destructive else "not annotated read-only"
        return PolicyDecision(
            "confirm",
            f"{name} requires confirmation because it is {why}",
            "medium" if not tool.destructive else "high",
            rule="default_confirm",
        )

    def _check_workspace_cwd(self, cwd: str, tool_name: str) -> PolicyDecision | None:
        try:
            self.authority.resolve_cwd(cwd)
        except WorkspaceAuthorityError:
            return PolicyDecision(
                "deny",
                f"{tool_name} denied because cwd is outside the allowed workspace",
                "high",
                rule="outside_workspace",
            )
        return None

    def _evaluate_read_only_tool(self, request: ToolRequest) -> PolicyDecision:
        for key, value in request.arguments.items():
            if key in PATH_ARGUMENTS and isinstance(value, str):
                path_decision = self._check_workspace_path(value, request.name)
                if path_decision is not None:
                    return path_decision
        return PolicyDecision(
            "allow",
            f"{request.name} allowed as a read-only workspace tool",
            "low",
            rule="read_only_tool",
        )

    def _check_workspace_path(self, candidate_path: str, tool_name: str) -> PolicyDecision | None:
        try:
            resolved = self.authority.resolve_path(candidate_path, must_exist=False)
        except WorkspaceAuthorityError:
            return PolicyDecision(
                "deny",
                f"{tool_name} denied because path is outside the allowed workspace",
                "high",
                rule="outside_workspace",
            )
        if resolved.sensitive:
            return PolicyDecision(
                "deny",
                f"{tool_name} denied because the path targets credentials or secrets",
                "high",
                rule="sensitive_path",
            )
        return None

    def _evaluate_filesystem_write(self, request: ToolRequest) -> PolicyDecision:
        if set(request.arguments) != {"path", "content"}:
            return PolicyDecision(
                "deny",
                "filesystem.write accepts only path and content arguments",
                "high",
                rule="tool_arguments",
            )
        path_value = request.arguments.get("path")
        content = request.arguments.get("content")
        if not isinstance(path_value, str) or not path_value.strip():
            return PolicyDecision("deny", "filesystem.write requires a valid path", "high", rule="tool_arguments")
        if not isinstance(content, str):
            return PolicyDecision("deny", "filesystem.write requires string content", "high", rule="tool_arguments")

        path_decision = self._check_workspace_path(path_value, "filesystem.write")
        if path_decision is not None:
            return path_decision
        if _is_protected_path(Path(self.workspace_root), path_value, self.protected_paths):
            return PolicyDecision(
                "deny",
                "filesystem.write denied because the path is Odessy's own configuration",
                "high",
                rule="protected_config",
            )
        if is_later_effect_path(self.authority.resolve_path(path_value, must_exist=False).relative):
            return PolicyDecision(
                "confirm",
                "filesystem.write changes a file that runs code later (git hooks, CI, editor tasks)",
                "high",
                rule="write_later_effect",
            )

        return PolicyDecision(
            "confirm",
            "filesystem.write modifies the workspace and requires confirmation",
            "medium",
            rule="workspace_write",
        )

    def _evaluate_log_append(self, request: ToolRequest) -> PolicyDecision:
        if set(request.arguments) != {"content"}:
            return PolicyDecision(
                "deny",
                "log.append accepts only a content argument",
                "high",
                rule="tool_arguments",
            )
        content = request.arguments.get("content")
        if not isinstance(content, str) or not content.strip():
            return PolicyDecision("deny", "log.append requires non-empty string content", "high", rule="tool_arguments")
        return PolicyDecision(
            "allow",
            "log.append allowed because its destination is fixed and internal",
            "low",
            rule="internal_log",
        )

_target = target_of


def collaboration_decision(request: ToolRequest, participants: Mapping[str, Any], *,
                           default_participant: str | None = None) -> PolicyDecision:
    """The decision for a collaboration call that starts or hands over work.

    One rule for both ways such a call arrives: proposed by the model (``evaluate``,
    after its own checks that collaboration is on) and asked for directly by the
    desktop (``SessionController.confirm``). It checks what the participants' config
    allows; it never allows on its own, since starting work always needs a yes.
    """

    name = request.name
    arguments = request.arguments
    if name in {"agent.run_continue", "agent.plan_continue"}:
        return PolicyDecision("confirm", "Hand one agent's output to another agent", "high", rule="collaboration_handoff")
    if name == "agent.plan_run":
        steps = arguments.get("steps")
        if not isinstance(steps, (list, tuple)) or len(steps) < 2:
            return PolicyDecision("deny", "A plan needs at least two steps", "medium", rule="collaboration_participant")
        for step in steps:
            if not isinstance(step, dict):
                return PolicyDecision("deny", "Invalid plan step", "medium", rule="collaboration_participant")
            profile = participants.get(step.get("participant"))
            if profile is None or "delegate" not in profile.capabilities:
                return PolicyDecision("deny", "Participant or capability is not configured", "medium", rule="collaboration_participant")
            if step.get("mode") not in profile.allowed_modes:
                return PolicyDecision("deny", "Delegation mode is not allowed for this participant", "high", rule="collaboration_mode")
        return PolicyDecision("confirm", "Run a multi-agent handoff plan using the configured child-agent permissions", "high", rule="collaboration_handoff")
    if name == "agent.run":
        return PolicyDecision("deny", "Multi-step handoff runs are no longer supported", "high", rule="collaboration_handoff")
    if name == "agent.apply_patch":
        return PolicyDecision("confirm", "Apply the previewed delegated patch to the workspace",
                              "high", rule="collaboration_apply_patch")
    if name == "agent.delegate":
        profile = participants.get(arguments.get("participant") or default_participant)
        if profile is None or "delegate" not in profile.capabilities:
            return PolicyDecision("deny", "Participant or capability is not configured", "medium", rule="collaboration_participant")
        mode = arguments.get("mode", "advice")
        if mode not in profile.allowed_modes:
            return PolicyDecision("deny", "Delegation mode is not allowed for this participant", "high", rule="collaboration_mode")
        return PolicyDecision("confirm", "Delegate work using the configured child-agent permissions",
                              "medium" if mode == "advice" else "high", rule="collaboration_delegate")
    return PolicyDecision("deny", f"No collaboration rule covers {name}", "high", rule="tool_without_rule")


#: Files named on their own in a command are matched by name as well as by path.
_CONFIG_NAMES = frozenset({"hooks.toml", "sandbox.toml", "commands.toml", "servers.toml"})


@functools.lru_cache(maxsize=32)
def _protected_spellings(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """How a command might name each protected path: absolute, and relative to home.

    A command is text, so this is a screen, not a boundary: the fingerprint check in
    ``odessy.runtime.hooks`` catches a change made some other way.
    """

    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    spellings: set[str] = set()
    for path in paths:
        try:
            absolute = Path(path).expanduser().resolve()
        except OSError:
            absolute = Path(path)
        spellings.add(absolute.as_posix().lower())
        if absolute.name.lower() in _CONFIG_NAMES:
            spellings.add(absolute.name.lower())
        if home is not None:
            try:
                relative = absolute.relative_to(home).as_posix().lower()
            except ValueError:
                continue
            if "/" in relative:
                spellings.add(relative)
    return tuple(sorted(spellings))


def _names_protected_path(command: str, paths: tuple[Path, ...]) -> bool:
    """A path is protected wherever it appears. A bare file name is only protected
    from being changed: a repository can have a ``hooks.toml`` of its own."""

    if not paths:
        return False
    text = command.replace("\\", "/").replace('"', "").replace("'", "")
    return any(
        spelling in text if "/" in spelling else changes_file_named(command, spelling)
        for spelling in _protected_spellings(tuple(paths))
    )


def _check_foreign_cwd(cwd: str, tool_name: str) -> PolicyDecision | None:
    """A working directory on a host this side has no view of.

    Its folders do not exist here, so resolving it here would refuse them all. The
    host holds the path to its own grant before it runs anything; all this side can
    say is that a relative path must not climb out.
    """

    depth = 0
    for part in cwd.replace("\\", "/").split("/"):
        depth += -1 if part == ".." else 0 if part in ("", ".") else 1
        if depth < 0:
            return PolicyDecision(
                "deny", f"{tool_name} denied because cwd is outside the allowed workspace", "high", rule="outside_workspace"
            )
    return None


def _is_protected_path(workspace_root: Path, candidate: str, paths: tuple[Path, ...]) -> bool:
    if not paths:
        return False
    target = Path(candidate).expanduser()
    if not target.is_absolute():
        target = workspace_root / target
    try:
        target = target.resolve()
    except OSError:
        # A guard that cannot tell must refuse: treat the path as protected.
        return True
    key = _path_key(target)
    for path in paths:
        protected = Path(path).expanduser()
        try:
            protected = protected.resolve()
        except OSError:
            protected = protected.absolute()
        guarded = _path_key(protected)
        if key == guarded or key.startswith(guarded.rstrip("/") + "/"):
            return True
    return False


def _path_key(path: Path) -> str:
    """A path compared the way the file system does: case-folded where it is (Windows)."""

    return os.path.normcase(str(path)).replace("\\", "/")


_READ_ONLY_TOOL_NAMES = READ_ONLY_TOOLS


def decline_leaves_turn_open(decision: PolicyDecision) -> bool:
    """Whether a person's "no" stops one command rather than the whole request.

    A command the rules could not place (``find . | head``, ``pwd; ls``) is often a
    look around on the way to an answer. Declining it says "not that", and the model
    may still answer from what it has. Every other confirmation stands for a change or
    a high risk: the "no" is to the request itself, and it ends the turn.
    """

    return decision.rule == "command_default"


def refusal_leaves_turn_open(tool_name: str, decision: PolicyDecision) -> bool:
    """Whether a refusal stops one read rather than the whole request.

    Reading a secret or a path outside the workspace is refused, and stays refused. It
    says nothing about the rest of the request, which the model may already be able to
    answer. Every other refusal, a hook's among them, ends the turn.
    """

    return tool_name in _READ_ONLY_TOOL_NAMES and decision.rule in {"sensitive_path", "outside_workspace"}
