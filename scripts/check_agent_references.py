"""Check checkout-relative navigation in repository agent instructions."""
from __future__ import annotations

import argparse
from functools import cache
import json
import re
from pathlib import Path, PurePosixPath
import subprocess
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REVIEW_CONFIG = '.greptile/files.json'


def instruction_file(name: str) -> bool:
    path = PurePosixPath(name)
    return (path.name in {'AGENTS.md', 'SKILL.md', '.cursorrules'}
            or (path.parts[0] in {'.agents', '.greptile'}
                and path.suffix in {'.md', '.mdx'})
            or (path.parts[:2] == ('.cursor', 'rules') and path.suffix in {'.md', '.mdc'}))


def check(root: Path, tracked: set[str]) -> list[str]:
    from markdown_it import MarkdownIt

    parser = MarkdownIt('commonmark')
    problems = []
    # Git tracks files, not directories. Local build output must not satisfy a link.
    directories = {parent.as_posix() for name in tracked for parent in PurePosixPath(name).parents}

    @cache
    def heading_ids(target: str) -> set[str]:
        ids = set()
        tokens = parser.parse((root / target).read_text(encoding='utf-8'))
        for heading, inline in zip(tokens, tokens[1:]):
            if heading.type != 'heading_open' or inline.type != 'inline':
                continue
            title = ''.join(child.content for child in inline.children or ()
                            if child.type in {'text', 'code_inline', 'image'})
            slug = re.sub(r'[^\w -]', '', title.strip().lower()).replace(' ', '-')
            if not slug:
                continue
            candidate, duplicate = slug, 0
            while candidate in ids:
                duplicate += 1
                candidate = f'{slug}-{duplicate}'
            ids.add(candidate)
        return ids

    def target_error(source: PurePosixPath, reference: str, *, check_heading: bool) -> str | None:
        try:
            href = urlsplit(reference)
        except ValueError:
            return f'invalid link: {reference!r}'
        if href.scheme or href.netloc:
            return None
        decoded = unquote(href.path)
        if decoded.startswith('/') or '\\' in decoded:
            return f'not a checkout-relative path: {reference!r}'
        parts = list(source.parent.parts)
        for part in PurePosixPath(decoded).parts:
            if part == '..':
                if not parts:
                    return f'target leaves the repository: {reference!r}'
                parts.pop()
            else:
                parts.append(part)
        resolved = PurePosixPath(*parts).as_posix() if decoded else source.as_posix()
        if resolved not in tracked and resolved not in directories:
            return f'no tracked target: {reference!r}'
        if (check_heading and href.fragment and resolved in tracked
                and PurePosixPath(resolved).suffix in {'.md', '.mdx'}):
            fragment = unquote(href.fragment)
            # This check covers Markdown headings. Renderer-specific labels and
            # custom fragment schemes are checked separately by the docs build.
            if re.fullmatch(r'[\w-]+', fragment) and fragment not in heading_ids(resolved):
                return f'no Markdown heading: {reference!r}'
        return None

    for name in sorted(tracked):
        if not instruction_file(name):
            continue
        path = PurePosixPath(name)
        for token in parser.parse((root / path).read_text(encoding='utf-8')):
            for child in token.children or ():
                attr = {'link_open': 'href', 'image': 'src'}.get(child.type)
                reference = child.attrGet(attr) if attr else None
                if reference and (error := target_error(path, reference, check_heading=child.type == 'link_open')):
                    line = token.map[0] + 1 if token.map else '?'
                    problems.append(f'{name}:{line}: {error}')

    if REVIEW_CONFIG in tracked:
        config = json.loads((root / REVIEW_CONFIG).read_text(encoding='utf-8'))
        for index, entry in enumerate(config['files'], 1):
            path = entry['path']
            if path not in tracked:
                problems.append(f'{REVIEW_CONFIG}: entry {index}: no tracked file: {path!r}')
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    root = parser.parse_args().root
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode('utf-8')
    try:
        problems = check(root, set(names.rstrip('\0').split('\0')) - {''})
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f'Cannot read agent references: {exc}\n')
    if problems:
        parser.exit(1, '\n'.join(problems) + '\n')
    print('Checked tracked links and Markdown headings in agent instructions, and review context paths.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
