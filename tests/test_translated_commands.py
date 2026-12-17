from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest


namespace = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'check_translated_commands.py'))
command_blocks = namespace['command_blocks']
compare = namespace['compare']


class TestTranslatedCommands(unittest.TestCase):
    def test_localized_static_prompt_is_not_treated_as_command_drift(self):
        first = list(command_blocks("```powershell\n$port = [int](Read-Host 'Port')\n```\n"))[0]
        translated = list(command_blocks("```powershell\n$port = [int](Read-Host 'Puerto')\n```\n"))[0]
        self.assertEqual(first.content, translated.content)

    def test_flags_quotes_and_later_argument_whitespace_are_compared(self):
        with TemporaryDirectory() as temp:
            original, translated = (Path(temp) / name for name in ('en.md','es.md'))
            original.write_text('```bash\nexample --count "1 2"\n```\n', encoding='utf-8')
            translated.write_text('Heading\n\n```bash\nexample --count "1  2"\n```\n', encoding='utf-8')
            self.assertIn('es.md:3:', compare(original, translated)[0])
            translated.write_text('```text\nexample --count "1 2"\n```\n', encoding='utf-8')
            self.assertIn('found 0 shell blocks', compare(original, translated)[0])

    def test_non_shell_fences_are_skipped(self):
        self.assertEqual(list(command_blocks('````markdown\n```bash\nno\n```\n````\n')), [])

    def test_unclosed_shell_fence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unclosed bash fence at line 1'):
            list(command_blocks('```bash\necho no\n'))


if __name__ == '__main__':
    unittest.main()
