from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest


module = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'check_dart_boundaries.py'))
violations = module['violations']


class TestDartBoundaries(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.view = self.root / 'apps/desktop/lib/features/view.dart'
        self.client = self.root / 'packages/odessy_client/lib/client.dart'
        for path in (self.view, self.client):
            path.parent.mkdir(parents=True)
            path.write_text('', encoding='utf-8')

    def test_conditional_and_multiline_uris_are_checked(self):
        self.view.write_text("@meta(['notes']) export /* nested /* comment */ */ './local.dart'\n"
                             "  if (dart.library.io == 'true') 'dart:io';\n"
                             "import\n  'package:unknown_sdk/client.dart';\n", encoding='utf-8')
        errors = list(violations(self.root))
        self.assertEqual(len(errors), 2)
        self.assertIn("view.dart:2: dependency not allowed: 'dart:io'", errors[0])
        self.assertIn("view.dart:4: dependency not allowed: 'package:unknown_sdk/client.dart'", errors[1])

    def test_client_may_use_dart_io_but_not_flutter(self):
        self.client.write_text("import 'dart:io'; import 'package:flutter/services.dart';", encoding='utf-8')
        self.assertEqual(len(list(violations(self.root))), 1)
        self.assertIn('package:flutter', next(violations(self.root)))

    def test_view_allows_typed_client_and_ignores_doc_examples(self):
        self.view.write_text("import 'package:odessy_client/odessy_client.dart';\n"
                             "// import 'dart:io';\n"
                             'const example = "import \'dart:io\';";\n', encoding='utf-8')
        self.assertEqual(list(violations(self.root)), [])

    def test_cross_package_relative_import_and_escaped_uri_are_refused(self):
        self.client.write_text("import '../tool/agent.dart';\nimport 'dart:\\x69o';", encoding='utf-8')
        self.assertEqual(len(list(violations(self.root))), 2)

    def test_missing_source_directory_is_not_a_pass(self):
        self.client.unlink()
        self.client.parent.rmdir()
        self.assertIn('source directory missing', next(violations(self.root)))


if __name__ == '__main__':
    unittest.main()
