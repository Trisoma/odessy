import 'dart:convert';
import 'dart:io';
import 'desktop_preferences.dart';
import 'local_json_document.dart';

/// App-owned preferences, independent of installed payloads and setup exports.
/// Callers may inject a temporary directory; constructors perform no I/O.
class LocalPreferencesStore implements DesktopPreferencesStore {
  LocalPreferencesStore(this.directory)
      : _document = LocalJsonDocument(
            directory: directory,
            fileName: 'preferences.json',
            guardKey: 'preferences',
            maxBytes: LocalPreferencesStore.maxBytes,
            invalidFile: 'Invalid preferences file',
            exceedsLimit: 'Preferences file exceeds limit',
            unsupportedDocument: 'Unsupported preferences document');
  final Directory directory;
  static const maxBytes = 16384;
  final LocalJsonDocument _document;

  static LocalPreferencesStore forUser() {
    final env = Platform.environment;
    final home = env['HOME'] ?? env['USERPROFILE'];
    final String? root = Platform.isWindows
        ? env['LOCALAPPDATA']
        : Platform.isMacOS
            ? (home == null ? null : '$home/Library/Application Support')
            : (env['XDG_CONFIG_HOME'] ??
                (home == null ? null : '$home/.config'));
    if (root == null || root.isEmpty) {
      throw StateError('User preference directory unavailable.');
    }
    return LocalPreferencesStore(Directory(
        '$root${Platform.pathSeparator}Odessy${Platform.pathSeparator}desktop'));
  }

  @override
  Future<PreferencesSnapshot> load() async {
    final data = await _document.read();
    if (data == null) {
      return const PreferencesSnapshot(DesktopPreferences(), 0);
    }
    if (data['schema_version'] != 1 ||
        data['revision'] is! int ||
        (data['revision'] as int) < 1 ||
        data['preferences'] is! Map<String, dynamic> ||
        data.keys.any((key) => !const {
              'schema_version',
              'revision',
              'preferences'
            }.contains(key))) {
      throw const FormatException('Unsupported preferences document');
    }
    return PreferencesSnapshot(
        DesktopPreferences.fromJson(
            data['preferences'] as Map<String, dynamic>),
        data['revision'] as int);
  }

  @override
  Future<PreferencesSnapshot> save(DesktopPreferences value,
      {required int revision}) async {
    // Validate even values constructed directly, before creating any files.
    DesktopPreferences.fromJson(value.toJson());
    final next = PreferencesSnapshot(value, revision + 1);
    await _document.replace(
        text: jsonEncode({
          'schema_version': 1,
          'revision': next.revision,
          'preferences': value.toJson()
        }),
        expectedRevision: revision,
        currentRevision: () async => (await load()).revision,
        conflict: () => const PreferencesConflict());
    return next;
  }
}
