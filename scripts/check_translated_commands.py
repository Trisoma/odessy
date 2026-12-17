"""Check executable command parity in maintained English/Chinese/Spanish guides."""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Iterator, NamedTuple


ROOT = Path(__file__).resolve().parents[1]
GUIDES = ('getting-started.md', 'GOLDEN_PATH.md', 'devices/servo-move.md', 'devices/voice-control.md')
LANGUAGES = ('es', 'zh-CN')
SHELLS = frozenset({'bash', 'sh', 'shell', 'powershell', 'pwsh', 'bat', 'cmd'})
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})[ \t]*(\S*)[ \t]*$')
PROMPT = re.compile(r"^(\$[A-Za-z_]\w* = (?:\[int\]\()?Read-Host )'[^']*'(\)?)$")


class Block(NamedTuple):
    language: str
    line: int
    content: str


def command_blocks(text: str) -> Iterator[Block]:
    fence = ''
    start = 0
    language = ''
    body: list[str] = []
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        match = FENCE.fullmatch(line.rstrip('\n'))
        if not fence:
            if match:
                fence, language = match.groups()
                start = number
            continue
        if match and not match[2] and match[1].startswith(fence):
            if language in SHELLS:
                yield Block(language, start, ''.join(body))
            body.clear()
            fence = ''
        elif language in SHELLS:
            if language in {'powershell', 'pwsh'}:
                # Only replace a literal interactive prompt, not its cast, assignment
                # or an argument passed to an executable.
                line = PROMPT.sub(r"\1'<localized prompt>'\2", line)
            body.append(line)
    if language in SHELLS and fence:
        raise ValueError(f'unclosed {language} fence at line {start}')


def compare(canonical: Path, translated: Path) -> list[str]:
    expected = list(command_blocks(canonical.read_text(encoding='utf-8')))
    actual = list(command_blocks(translated.read_text(encoding='utf-8')))
    if len(expected) != len(actual):
        return [f'{translated}: found {len(actual)} shell blocks; {canonical} has {len(expected)}']
    return [f'{translated}:{right.line}: shell block differs from {canonical}:{left.line}'
            for left, right in zip(expected, actual)
            if (left.language, left.content) != (right.language, right.content)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    root = parser.parse_args().root
    errors = []
    for guide in (*GUIDES, 'CONTRIBUTING.md'):
        original = root / 'CONTRIBUTING.md' if guide == 'CONTRIBUTING.md' else root / 'docs' / guide
        for language in LANGUAGES:
            try:
                errors.extend(compare(original, root / 'docs' / language / guide))
            except (OSError, ValueError) as error:
                errors.append(f'{language}/{guide}: {error}')
    if errors:
        parser.exit(1, '\n'.join(errors) + '\n')
    print(f'Checked shell blocks across {len(GUIDES) + 1} sets of guides.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
