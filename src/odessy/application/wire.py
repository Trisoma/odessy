"""Small shared helpers for HTTP routes: request parsing and error shape."""
from __future__ import annotations

from .conversations.store import StorageError


def detail(exc: StorageError) -> dict[str, str]:
    return {'code': exc.code, 'message': str(exc)}


def invalid(message: str):
    from fastapi import HTTPException

    return HTTPException(400, {'code': 'invalid', 'message': message})


def fail(exc: Exception):
    from fastapi import HTTPException

    if isinstance(exc, StorageError):
        return HTTPException(status_code=exc.status, detail=detail(exc))
    status = getattr(exc, 'status', 500)
    code = 'denied' if status in (401, 403) else 'invalid'
    return HTTPException(status_code=status, detail={'code': code, 'message': str(exc)})


async def json_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise invalid('Expected a JSON object') from None
    if not isinstance(data, dict):
        raise invalid('Expected a JSON object')
    return data


def int_arg(value, name, default, *, minimum=0, maximum=None):
    if value is None or value == '':
        return default
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise invalid(f'{name} must be an integer')
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise invalid(f'{name} must be an integer') from None
    if parsed < minimum or (maximum is not None and parsed > maximum):
        bounds = f'{minimum}-{maximum}' if maximum is not None else f'>= {minimum}'
        raise invalid(f'{name} must be {bounds}')
    return parsed


def only(data, allowed):
    unknown = set(data) - allowed
    if unknown:
        raise invalid(f'Unknown fields: {", ".join(sorted(unknown))}')
