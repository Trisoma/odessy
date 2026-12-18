import 'dart:convert';
import 'dart:io';
import '../../features/workspaces/controllers/project_catalog_controller.dart';
import '../preferences/local_json_document.dart';
import '../preferences/local_preferences_store.dart';

/// Per-user grouping references only. No engine history, bearer or grants.
class LocalProjectStore implements ProjectCatalogStore {
  LocalProjectStore(this.directory)
      : _document = LocalJsonDocument(
            directory: directory,
            fileName: 'projects.json',
            guardKey: 'projects',
            maxBytes: LocalProjectStore.maxBytes,
            invalidFile: 'Invalid project catalog file',
            exceedsLimit: 'Project catalog exceeds limit',
            unsupportedDocument: 'Unsupported project catalog');
  factory LocalProjectStore.forUser() =>
      LocalProjectStore(LocalPreferencesStore.forUser().directory);
  final Directory directory;
  static const maxBytes = 512 * 1024;
  final LocalJsonDocument _document;

  @override
  Future<ProjectCatalogSnapshot> load() async {
    final data = await _document.read();
    if (data == null) {
      return ProjectCatalogSnapshot([], 0);
    }
    if (data['schema_version'] != 1 ||
        data['revision'] is! int ||
        (data['revision'] as int) < 1 ||
        data['projects'] is! List ||
        (data['projects'] as List).any((r) => r is! Map<String, dynamic>) ||
        data.keys.any(
            (k) => !{'schema_version', 'revision', 'projects'}.contains(k))) {
      throw const FormatException('Unsupported project catalog');
    }
    return ProjectCatalogSnapshot(
        (data['projects'] as List)
            .map((r) => ProjectRecord.fromJson(r as Map<String, dynamic>))
            .toList(),
        data['revision'] as int);
  }

  @override
  Future<ProjectCatalogSnapshot> save(List<ProjectRecord> records,
      {required int revision}) async {
    // Validate before any disk mutation, including direct typed construction.
    final next = ProjectCatalogSnapshot(
        records.map((r) => ProjectRecord.fromJson(r.toJson())).toList(),
        revision + 1);
    final text = jsonEncode({
      'schema_version': 1,
      'revision': next.revision,
      'projects': next.records.map((r) => r.toJson()).toList()
    });
    if (utf8.encode(text).length > maxBytes) {
      throw const FormatException('Project catalog exceeds limit');
    }
    await _document.replace(
        text: text,
        expectedRevision: revision,
        currentRevision: () async => (await load()).revision,
        conflict: () => const ProjectCatalogConflict());
    return next;
  }
}
