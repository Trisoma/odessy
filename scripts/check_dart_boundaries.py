"""Check the Dart feature/client dependency boundaries without a Flutter SDK."""
from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
import re


FEATURES = 'apps/desktop/lib/features'
CLIENT = 'packages/odessy_client/lib'
ROOT = Path(__file__).resolve().parents[1]
FEATURE_SCHEMES = {'dart:async', 'dart:collection', 'dart:convert', 'dart:core', 'dart:math', 'dart:typed_data'}
CLIENT_SCHEMES = FEATURE_SCHEMES | {'dart:io'}
FEATURE_PACKAGES = {'flutter', 'odessy_client', 'odessy_desktop', 'url_launcher'}
TOKEN = re.compile(r"\s+|//|/\*|\*/|r?(?:'''|\"\"\"|'|\")|[a-zA-Z_$][\w$]*|.", re.DOTALL)


def tokens(text: str) -> Iterator[tuple[int, str, bool]]:
    pos = 0
    line = 1
    while match := TOKEN.match(text, pos):
        token = match[0]
        start, pos = pos, match.end()
        if token == '//':
            end = text.find('\n', pos)
            pos = len(text) if end == -1 else end
        elif token == '/*':
            depth = 1
            while depth:
                marker = re.search(r'/\*|\*/', text[pos:])
                if marker is None:
                    return  # The Dart analyzer owns invalid syntax.
                depth += 1 if marker[0] == '/*' else -1
                pos += marker.end()
        elif token[-1] in "\"'":
            raw = token.startswith('r')
            quote = token[1:] if raw else token
            pattern = re.escape(quote) if raw else rf'\\.|{re.escape(quote)}'
            content_start = pos
            for closing in re.compile(pattern, re.DOTALL).finditer(text, pos):
                if closing[0] == quote:
                    pos = closing.end()
                    yield line, text[content_start:closing.start()], True
                    break
            else:
                return
        elif not token.isspace():
            yield line, token, False
        line += text.count('\n', start, pos)


def directives(text: str) -> Iterator[tuple[int, str]]:
    """Find library URIs, including all conditional import/export alternatives."""
    stream = iter(tokens(text))
    current = next(stream, None)
    while current is not None:
        _, keyword, literal = current
        if not literal and keyword == '@':
            # Metadata can prefix a directive or the first non-directive declaration.
            current = next(stream, None)
            while current is not None:
                current = next(stream, None)
                if current is None or current[1:] != ('.', False):
                    break
                current = next(stream, None)
            if current is not None and current[1:] == ('(', False):
                depth = 1
                for _, token, literal in stream:
                    if not literal and token in {'(', ')'}:
                        depth += 1 if token == '(' else -1
                    if not depth:
                        break
                current = next(stream, None)
            continue
        if literal or keyword not in {'library', 'import', 'export', 'part'}:
            return
        depth = 0
        for line, token, literal in stream:
            if literal and not depth and keyword != 'library':
                yield line, token
            elif not literal and token in {'(', ')'}:
                depth += 1 if token == '(' else -1
            elif not literal and token == ';' and not depth:
                break
        current = next(stream, None)


def allowed(path: Path, uri: str, boundary: Path, *, client: bool) -> bool:
    if uri.startswith('dart:'):
        return uri in (CLIENT_SCHEMES if client else FEATURE_SCHEMES)
    if uri.startswith('package:'):
        package, separator, relative = uri.removeprefix('package:').partition('/')
        packages = {'odessy_client'} if client else FEATURE_PACKAGES
        return bool(separator and relative and package in packages and
                    not ({'.', '..', ''} & set(relative.split('/'))) and
                    not ({'%', '\\', '$', '?', '#', ':'} & set(relative)))
    if any(char in uri for char in '\\:%$?#') or PurePosixPath(uri).is_absolute():
        return False
    return (path.parent / uri).resolve().is_relative_to(boundary)


def violations(root: Path) -> Iterator[str]:
    for scope, library, client in ((FEATURES, 'apps/desktop/lib', False), (CLIENT, CLIENT, True)):
        boundary = (root / library).resolve()
        source = root / scope
        if not source.is_dir():
            yield f'{scope}: source directory missing'
            continue
        for path in sorted(source.rglob('*.dart')):
            for line, uri in directives(path.read_text(encoding='utf-8')):
                if not allowed(path, uri, boundary, client=client):
                    yield f'{path.relative_to(root).as_posix()}:{line}: dependency not allowed: {uri!r}'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    errors = list(violations(parser.parse_args().root.resolve()))
    if errors:
        parser.exit(1, '\n'.join(errors) + '\n')
    print('Checked Dart feature and client import/export boundaries.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
