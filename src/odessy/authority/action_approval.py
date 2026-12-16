"""Deterministic approval snapshots. Public presentation never defines authority."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from pathlib import PurePath
from typing import Any

from odessy.authority.redaction import looks_like_secret_name, redact_text
from odessy.authority.workspace_authority import WorkspaceAuthorityError
from odessy.tools.catalog import PATH_ARGUMENTS, PROCESS_TOOLS
from odessy.tools.external_tools import external_tool


def _plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise ValueError('Approval mappings require string keys')
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(item) for item in value)
    if isinstance(value, PurePath):
        # Host paths are lexical identities; never resolve a laptop path on Jetson.
        return str(value)
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise ValueError(f'Unsupported approval identity: {type(value).__name__}')


def approval_channels(risk: str, *, escalates: bool) -> tuple[str, ...]:
    """Where one approval may be answered. High risk and every sandbox widening need
    the keyboard or the authenticated UI: a spoken phrase is an intent, not identity."""

    if risk in ('low', 'medium') and not escalates:
        return ('voice', 'terminal', 'authenticated_ui')
    return ('terminal', 'authenticated_ui')


def _json(value: Any) -> str:
    return json.dumps(_plain(value), sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _display(value: Any) -> Any:
    if isinstance(value, dict):
        # The shared vocabulary (redaction.py) decides which field names hold secrets.
        return {key: ('[REDACTED]' if looks_like_secret_name(key) or re.search(r'api[_-]?key', key, re.I) else _display(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [_display(item) for item in value]
    if isinstance(value, str):
        value = redact_text(value)
        # Escape controls/bidi formatting for display without changing bound bytes.
        return ''.join(f'\\u{ord(char):04x}' if unicodedata.category(char) in {'Cc', 'Cf'} and char not in '\n\r\t' else {'\n': '\\n', '\r': '\\r', '\t': '\\t'}.get(char, char) for char in value)
    return value


@dataclass(frozen=True, slots=True)
class ActionApprovalPlan:
    call_id: str
    risk: str
    allowed_channels: tuple[str, ...]
    scopes: tuple[str, ...]
    authoritative_prompt: str
    fingerprint: str
    _canonical: str
    _public: str

    def public_dict(self) -> dict[str, Any]:
        return json.loads(self._public)

    def matches(self, request, decision, policy, *, execution_target) -> bool:
        try:
            other = build_action_approval(request, decision, policy, call_id=self.call_id, execution_target=execution_target)
            return self._canonical == other._canonical
        except (ValueError, TypeError, WorkspaceAuthorityError):
            return False


def _describe_execution(execution: Mapping[str, Any]) -> str:
    """Where the command would run, for the person deciding: part of what they approve."""

    if execution['enforcement'] == 'none':
        return 'Runs with NO SANDBOX: nothing limits what it can read, change or send.'
    unenforced = execution.get('unenforced') or ()
    if execution['network'] == 'allow':
        network = 'network on'
    elif 'network' in unenforced:
        network = 'network asked off, but this sandbox cannot cut it'
    else:
        network = 'network off'
    if execution['enforcement'] is None:
        where = 'the sandbox is chosen on that machine'
    else:
        where = f"{execution['provider']} sandbox, {execution['enforcement']} enforcement"
    text = f"Runs {execution['mode']}, {network}, {where}."
    if 'hidden_paths' in unenforced:
        text += ' Credential folders stay readable to it.'
    return text


def build_action_approval(request, decision, policy, *, call_id: str, execution_target) -> ActionApprovalPlan:
    if not isinstance(request.name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', request.name):
        raise ValueError('Invalid approval tool name')
    if not isinstance(call_id, str) or not call_id:
        raise ValueError('Approval requires a call ID')
    target = _plain(execution_target)
    if not isinstance(target, (str, dict)) or not target:
        raise ValueError('Approval requires a stable execution target')
    host = target if isinstance(target, str) else target.get('host', target.get('name', 'configured target'))
    if not isinstance(host, str) or not re.fullmatch(r'[A-Za-z0-9_.:/@ -]{1,160}', host):
        raise ValueError('Invalid approval host')
    args = _plain(request.arguments)
    if not isinstance(args, dict):
        raise ValueError('Approval arguments must be a mapping')
    external = external_tool(request.name)
    external_binding = None if external is None else _plain(external)
    paths = {}
    # Only local workspace tools share this authority. Laptop execution and
    # third-party server paths must not be resolved against the controller FS.
    if not request.name.startswith('laptop.') and external is None:
        selected = {key: value for key, value in args.items() if key in PATH_ARGUMENTS and isinstance(value, str)}
        if request.name == 'terminal.run':
            selected.setdefault('cwd', '.')
        for key, value in selected.items():
            resolved = policy.authority.resolve_path(value, must_exist=False)
            paths[key] = str(resolved.resolved)
    policy_data = {'policy': _plain(policy.identity()), 'external_tool': external_binding}
    policy_binding = _hash(_json(policy_data))
    scopes = []
    if decision.action != 'deny':
        if decision.requires_confirmation and (not decision.preapproved or decision.risk == 'high'):
            scopes.append('authorization')
        if 'sandbox_permissions' in args:
            scopes.append('escalation')
    channels = () if decision.action == 'deny' else approval_channels(decision.risk, escalates='sandbox_permissions' in args)
    execution = policy.execution_plan(request, decision)
    canonical = _json({'call_id': call_id, 'operation': request.name, 'arguments': args, 'resolved_paths': paths, 'workspace': str(policy.authority.workspace_root), 'host': host, 'target_identity': target, 'decision': _plain(decision), 'policy': policy_data, 'scopes': scopes, 'allowed_channels': channels, 'execution': execution})
    fingerprint = _hash(canonical)
    prompt = f'Approve {request.name} on {host} for this action only. Risk: {decision.risk}.'
    if request.name in (*PROCESS_TOOLS, 'ssh.run') and isinstance(args.get('command'), str):
        prompt += f' Exact command: {_display(args["command"])}.'
    if request.name == 'agent.run_continue' and isinstance(target, dict):
        prompt += f' Hands {_display(target.get("artifact_kind"))} {_display(target.get("artifact_sha256"))} to {_display(target.get("to_participant"))}.'
    device_label = _display(target.get('alias') or host) if isinstance(target, dict) else _display(host)
    if request.name == 'device.image':
        prompt = f'Take one photo with {device_label}. Risk: {decision.risk}.'
    elif request.name == 'device.status':
        prompt = f'Read device status for {device_label}. Risk: {decision.risk}.'
    elif request.name == 'servo.move':
        from odessy.devices.servo_plan import sequence_label
        prompt = f'{device_label} · {sequence_label(args.get("moves"))}. Risk: {decision.risk}.'
    elif request.name == 'servo.gesture':
        gesture = args.get('gesture')
        repeats = args.get('repeats')
        if not isinstance(gesture, str) or not gesture or type(repeats) is not int:
            raise ValueError('Invalid servo.gesture approval arguments')
        prompt = f'{device_label} · {gesture.title()} × {repeats}. Risk: {decision.risk}.'
    display_paths = paths or {key: value for key, value in args.items() if key in PATH_ARGUMENTS and isinstance(value, str)}
    for key, value in sorted(display_paths.items()):
        prompt += f' {key}: {_display(value)}.'
    prompt += ' Scopes: ' + (', '.join(scopes) if scopes else 'none') + '.'
    if isinstance(decision.rule, str) and decision.rule.startswith('hook:') and 'authorization' in scopes:
        prompt += f' Confirmation asked for by your {_display(decision.rule[5:])} hook.'
    if 'escalation' in scopes:
        prompt += f' Includes sandbox escalation to {_display(args.get("sandbox_permissions"))}.'
    if execution is not None:
        prompt += ' ' + _describe_execution(execution)
    public = {'authoritative_prompt': prompt, 'risk': decision.risk, 'allowed_channels': list(channels), 'scopes': scopes, 'call_id': call_id, 'operation': request.name, 'host': host, 'arguments': _display(args), 'resolved_paths': _display(paths), 'target_identity': _display(target), 'policy_binding': policy_binding, 'fingerprint': fingerprint, 'execution': execution}
    if isinstance(args.get('justification'), str):
        public['model_reason'] = _display(args['justification'])
    return ActionApprovalPlan(call_id, decision.risk, channels, tuple(scopes), prompt, fingerprint, canonical, _json(public))
