import 'dart:convert';
import 'dart:io';
import 'local_json_document.dart';
import 'local_preferences_store.dart';
import 'shell_layout.dart';

export 'shell_layout.dart';

/// Independent file and writer lock: existing appearance preferences stay intact.
class LocalShellLayoutStore implements ShellLayoutStore {
  LocalShellLayoutStore(this.directory)
      : _document = LocalJsonDocument(
            directory: directory,
            fileName: 'shell-layout.json',
            guardKey: 'shell-layout',
            maxBytes: LocalShellLayoutStore.maxBytes,
            invalidFile: 'Invalid shell layout file',
            exceedsLimit: 'Shell layout file exceeds limit',
            unsupportedDocument: 'Unsupported shell layout document');
  final Directory directory;
  static const maxBytes = 4096;
  final LocalJsonDocument _document;
  static LocalShellLayoutStore forUser() =>
      LocalShellLayoutStore(LocalPreferencesStore.forUser().directory);

  @override
  Future<ShellLayoutSnapshot> load() async {
    final data = await _document.read();
    if (data == null) {
      return const ShellLayoutSnapshot(ShellLayout(), 0);
    }
    if (data.length != 3 ||
        data.keys.any((key) =>
            !const {'schema_version', 'revision', 'layout'}.contains(key)) ||
        data['schema_version'] != 1 ||
        data['revision'] is! int ||
        (data['revision'] as int) < 1 ||
        data['layout'] is! Map<String, dynamic>) {
      throw const FormatException('Unsupported shell layout document');
    }
    return ShellLayoutSnapshot(
        ShellLayout.fromJson(data['layout'] as Map<String, dynamic>),
        data['revision'] as int);
  }

  @override
  Future<ShellLayoutSnapshot> save(ShellLayout value,
      {required int revision}) async {
    ShellLayout.fromJson(value.toJson());
    final next = ShellLayoutSnapshot(value, revision + 1);
    await _document.replace(
        text: jsonEncode({
          'schema_version': 1,
          'revision': next.revision,
          'layout': value.toJson()
        }),
        expectedRevision: revision,
        currentRevision: () async => (await load()).revision,
        conflict: () => const ShellLayoutConflict());
    return next;
  }
}
