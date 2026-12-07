"""Bounded approval speech; the broker remains the permission authority."""
import json
import re


def binding(entry):
    return json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def spoken_review(entry):
    args = entry.get('arguments')
    if not isinstance(args, dict):return None
    target = entry.get('target_identity') or entry.get('execution_target') or entry.get('host')
    if isinstance(target, dict):
        if target.get('device_id') != args.get('device_id'):
            return None
        target = target.get('alias') or target.get('device_id') or target.get('host_id')
    operation = entry.get('operation') or entry.get('tool_name')
    args = entry.get('arguments')
    # Only a complete, bounded device action is reviewable by voice. Shell,
    # arbitrary strings and secrets stay on screen, never in generated speech.
    if operation not in ('device.status', 'device.image') or not isinstance(args, dict):
        return None
    if set(args) != {'device_id'} or not isinstance(args['device_id'], str):
        return None
    if not isinstance(target, str) or not re.fullmatch(r'[\w .():=-]{1,120}', target):
        return None
    if not re.fullmatch(r'[\w.-]{1,80}', args['device_id']):
        return None
    action = 'take one photo' if operation == 'device.image' else 'report its status'
    return f"Allow {target}, device {args['device_id']}, to {action}?"
