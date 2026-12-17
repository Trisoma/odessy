"""Independently check a native setup ZIP against its CI provenance receipt."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
from typing import BinaryIO, NoReturn
import zipfile


REQUIRED_INPUTS = frozenset({
    'pyproject.toml',
    'services/monitoring/go.mod',
    'services/monitoring/go.sum',
    'native/odessy-link/Cargo.lock',
})
CONTEXT = 'setup-context.json'


def _digest(stream: BinaryIO) -> str:
    hasher = hashlib.sha256()
    while chunk := stream.read(1024 * 1024):
        hasher.update(chunk)
    return hasher.hexdigest()


def _file_digest(path: Path) -> str:
    with path.open('rb') as stream:
        return _digest(stream)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key!r}')
        result[key] = value
    return result


def _object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f'{label} must be a JSON object')
    return value


def _hash_value(value: object, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError(f'{label} must be a lowercase SHA-256 digest')
    return value


def _inventory_failure(expected: set[str], actual: set[str], label: str) -> NoReturn:
    raise ValueError(f'{label} mismatch: missing {sorted(expected - actual)!r}; '
                     f'unexpected {sorted(actual - expected)!r}')


def _member_path(name: str, *, directory: bool = False) -> None:
    path = name.removesuffix('/') if directory else name
    if ('\\' in path or ':' in path or '\0' in path
            or any(piece in ('', '.', '..') for piece in path.split('/'))):
        raise ValueError(f'invalid ZIP member path: {name!r}')


def verify(receipt: Path, archive: Path, revision: str, root: Path) -> None:
    metadata = _object(json.loads(receipt.read_text(encoding='utf-8'),
                                  object_pairs_hook=_unique_object), 'receipt')
    if not re.fullmatch('[a-f0-9]{40}', revision) or metadata.get('source_revision') != revision:
        raise ValueError('source revision does not match the expected full commit SHA')

    artifact = _object(metadata.get('artifact'), 'artifact')
    if artifact.get('name') != archive.name:
        raise ValueError(f'archive basename does not match the receipt: {archive.name!r}')
    artifact_digest = _hash_value(artifact.get('sha256'), 'artifact.sha256')

    inputs = _object(metadata.get('dependency_inputs'), 'dependency_inputs')
    if set(inputs) != REQUIRED_INPUTS:
        _inventory_failure(set(REQUIRED_INPUTS), set(inputs), 'dependency input inventory')
    root = root.resolve(strict=True)
    for name in sorted(REQUIRED_INPUTS):
        expected = _hash_value(inputs[name], f'dependency input {name}')
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f'dependency input is not a regular file inside the checkout: {name}')
        if _file_digest(path) != expected:
            raise ValueError(f'dependency input digest mismatch: {name}')

    files = _object(metadata.get('payload_files'), 'payload_files')
    expected_files = set(files) | {CONTEXT}
    if CONTEXT in files:
        raise ValueError(f'{CONTEXT} must not list its own digest in payload_files')
    for name, digest in files.items():
        _member_path(name)
        _hash_value(digest, f'payload file {name}')

    with archive.open('rb') as stream:
        if _digest(stream) != artifact_digest:
            raise ValueError('ZIP SHA-256 does not match the receipt')
        stream.seek(0)
        with zipfile.ZipFile(stream) as payload:
            actual: dict[str, zipfile.ZipInfo] = {}
            seen: set[str] = set()
            for member in payload.infolist():
                name = member.orig_filename
                directory = member.is_dir()
                _member_path(name, directory=directory)
                key = name.removesuffix('/').casefold()
                if key in seen:
                    raise ValueError(f'duplicate or case-colliding ZIP member: {name!r}')
                seen.add(key)
                kind = stat.S_IFMT(member.external_attr >> 16)
                if kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
                    raise ValueError(f'ZIP member is not a regular file or directory: {name!r}')
                if not directory:
                    actual[name] = member
            if set(actual) != expected_files:
                _inventory_failure(expected_files, set(actual), 'ZIP member inventory')
            for name, expected in sorted(files.items()):
                with payload.open(actual[name]) as member:
                    if _digest(member) != expected:
                        raise ValueError(f'ZIP member digest mismatch: {name!r}')
            with payload.open(actual[CONTEXT]) as member:
                context = _object(json.load(member, object_pairs_hook=_unique_object), CONTEXT)
                if context.get('files') != files:
                    raise ValueError(f'{CONTEXT} file digests do not match the receipt')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    try:
        verify(args.receipt, args.archive, args.revision, args.root)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        parser.exit(1, f'Setup provenance verification failed: {error}\n')
    print(f'Verified setup provenance: {args.archive.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
