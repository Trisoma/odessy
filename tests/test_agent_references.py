from importlib.util import find_spec
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_agent_references.py'
check = runpy.run_path(str(SCRIPT))['check']


@unittest.skipUnless(find_spec('markdown_it'), 'install the docs extra')
class AgentReferencesTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tracked = set()

    def write(self, name, text='', *, tracked=True):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        if tracked:
            self.tracked.add(name)

    def test_relative_reference_space_fragment_and_tracked_directory(self):
        self.write('docs/source file.md', '## Details\n')
        self.write('.agents/skills/odessy/SKILL.md', """[File][ref] and [Directory](../../../docs/).

[ref]: ../../../docs/source%20file.md#details
""")
        self.assertEqual(check(self.root, self.tracked), [])

    def test_ignores_external_links_code_and_unscoped_documents(self):
        self.write('AGENTS.md', """[Remote](https://example.test/missing#heading).

    [Code](not-a-link)

`[also code](not-a-link)`
""")
        self.write('docs/page.md', '[Outside agent scope](missing.md)')
        self.assertEqual(check(self.root, self.tracked), [])

    def test_refuses_stale_headings_even_when_the_file_exists(self):
        self.write('docs/authority.mdx', '## Authority **checks**\n\n## Authority **checks**\n')
        self.write('SKILL.md', '''## Current heading

[Local](#current-heading) and [missing](#deleted-heading).

[Repeated](docs/authority.mdx#authority-checks-1) and [renamed](docs/authority.mdx#authority-check).
''')
        self.assertEqual(check(self.root, self.tracked), [
            "SKILL.md:3: no Markdown heading: '#deleted-heading'",
            "SKILL.md:5: no Markdown heading: 'docs/authority.mdx#authority-check'",
        ])

    def test_refuses_wrong_case_untracked_target_and_parent_escape(self):
        self.write('docs/example.md')
        self.write('generated/output.md', tracked=False)
        self.write('AGENTS.md', """[Wrong case](docs/Example.md)

![Generated](generated/output.md)

[Outside](../AGENTS.md)
""")
        self.assertEqual(check(self.root, self.tracked), [
            "AGENTS.md:1: no tracked target: 'docs/Example.md'",
            "AGENTS.md:3: no tracked target: 'generated/output.md'",
            "AGENTS.md:5: target leaves the repository: '../AGENTS.md'",
        ])

    def test_cursor_rules_use_the_same_tracked_navigation(self):
        self.write('.cursorrules', '[Guide](docs/guide.md)')
        self.write('.cursor/rules/review.mdc', '[Missing](../../absent.md)')
        self.write('docs/guide.md')
        self.assertEqual(check(self.root, self.tracked), [
            ".cursor/rules/review.mdc:1: no tracked target: '../../absent.md'",
        ])

    def test_review_context_requires_a_tracked_file_not_a_directory(self):
        self.write('docs/known.md')
        self.write('.greptile/files.json', json.dumps({'files': [
            {'path': 'docs/known.md'}, {'path': 'docs'}, {'path': 'docs/missing.md'},
        ]}))
        self.assertEqual(check(self.root, self.tracked), [
            ".greptile/files.json: entry 2: no tracked file: 'docs'",
            ".greptile/files.json: entry 3: no tracked file: 'docs/missing.md'",
        ])


if __name__ == '__main__':
    unittest.main()
