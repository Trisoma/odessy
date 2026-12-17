"""Check that a contribution branch uses a change-type prefix."""
from __future__ import annotations

import argparse
import os
import re

# Include established repository prefixes and common contribution types.
CHANGE_TYPES = frozenset({
    'benchmark', 'build', 'chore', 'ci', 'design', 'docs', 'enhancement',
    'feat', 'feature', 'fix', 'hotfix', 'perf', 'refactor', 'release',
    'revert', 'style', 'test',
})
DESCRIPTION = re.compile(r'[a-zA-Z0-9]+(?:[-_.][a-zA-Z0-9]+)*\Z')


def valid_branch_name(name: str) -> bool:
    change_type, separator, description = name.partition('/')
    return bool(separator and change_type in CHANGE_TYPES and DESCRIPTION.fullmatch(description)
                and not description.endswith('.lock'))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--branch', help='the unqualified branch name')
    source.add_argument('--pull-request', action='store_true', help='read GITHUB_HEAD_REF')
    args = parser.parse_args(argv)
    name = os.environ.get('GITHUB_HEAD_REF', '') if args.pull_request else args.branch
    if not valid_branch_name(name):
        types = ', '.join(sorted(CHANGE_TYPES))
        parser.exit(1, f'Use [type-of-modification]/[what-you-modified], such as fix/ssh-lab-connection.\n'
                       f'Accepted change types: {types}.\n')
    print('Contribution branch name is valid.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
