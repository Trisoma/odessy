import 'dart:convert';
import 'dart:io';

import '../setup/instance_guard.dart';

/// One bounded local JSON document with guarded atomic replacement.
///
/// Domain stores keep their own schema validation and serialization. This helper
/// owns the filesystem semantics shared by app-owned documents: missing-file
/// lookup, bounded reads, temporary-file writes, cleanup and the writer lock.
class LocalJsonDocument {
  LocalJsonDocument({
    required this.directory,
    required this.fileName,
    required this.guardKey,
    required this.maxBytes,
    required this.invalidFile,
    required this.exceedsLimit,
    required this.unsupportedDocument,
  });

  final Directory directory;
  final String fileName, guardKey;
  final int maxBytes;
  final String invalidFile, exceedsLimit, unsupportedDocument;

  File get file => File('${directory.path}${Platform.pathSeparator}$fileName');

  /// Returns the decoded document, or null when the file does not exist.
  Future<Map<String, dynamic>?> read() async {
    final type = await FileSystemEntity.type(file.path, followLinks: false);
    if (type == FileSystemEntityType.notFound) return null;
    if (type != FileSystemEntityType.file) {
      throw FormatException(invalidFile);
    }
    final handle = await file.open();
    late final List<int> bytes;
    try {
      bytes = await handle.read(maxBytes + 1);
    } finally {
      await handle.close();
    }
    if (bytes.length > maxBytes) throw FormatException(exceedsLimit);
    final data = jsonDecode(utf8.decode(bytes));
    if (data is! Map<String, dynamic>) {
      throw FormatException(unsupportedDocument);
    }
    return data;
  }

  /// Replaces the document only when the current revision still matches.
  Future<void> replace({
    required String text,
    required int expectedRevision,
    required Future<int> Function() currentRevision,
    required Object Function() conflict,
  }) async {
    final guard = await InstanceGuard.acquire(
      guardKey,
      directory: directory,
      mode: 'writer',
    );
    if (guard == null) throw conflict();
    File? temporary;
    try {
      if ((await currentRevision()) != expectedRevision) throw conflict();
      temporary = File(
          '${file.path}.$pid.${DateTime.now().microsecondsSinceEpoch}.tmp');
      await temporary.writeAsString(text, flush: true);
      await temporary.rename(file.path);
      temporary = null;
    } finally {
      try {
        if (temporary != null && await temporary.exists()) {
          await temporary.delete();
        }
      } finally {
        await guard.release();
      }
    }
  }
}
