library;

export 'src/agent_basics.dart';
export 'src/basics_client.dart';
import 'src/basics_client.dart';

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'src/device_jobs.dart';
export 'src/device_jobs.dart';

import 'src/models.dart';
import 'src/session_directory.dart';
export 'src/session_directory.dart';
import 'src/workspace_inspector.dart';
export 'src/workspace_inspector.dart';
import 'src/monitoring/client.dart';
export 'src/models.dart';
export 'src/credentials.dart';
export 'src/model_credentials.dart';
export 'src/setup.dart';
export 'src/monitoring/client.dart';
export 'src/capabilities.dart';
import 'src/capabilities.dart';
export 'src/voice.dart';
import 'src/voice.dart';
export 'src/handoff.dart';
import 'src/handoff.dart';

/// Bounded SSE parsing. UTF-8 decoding belongs to the transport, before this parser.
Stream<SessionEvent> decodeEvents(Stream<String> chunks) async* {
  var buffer = '', lastId = -1;
  await for (final chunk in chunks) {
    buffer += chunk;
    if (buffer.length > 2 * 1024 * 1024)
      throw const FormatException('Event frame exceeds 2 MiB');
    while (true) {
      final boundary = RegExp(r'\r?\n\r?\n').firstMatch(buffer);
      if (boundary == null) break;
      final block = buffer.substring(0, boundary.start);
      buffer = buffer.substring(boundary.end);
      final data = block
          .split(RegExp(r'\r?\n'))
          .where((l) => l.startsWith('data:'))
          .map((l) => l.substring(5).trimLeft())
          .join('\n');
      if (data.isEmpty) continue;
      final event = SessionEvent.fromJson(jsonDecode(data) as Json);
      if (event.id <= lastId) continue;
      lastId = event.id;
      yield event;
    }
  }
}

/// Native DSH catalog and explicit profile mutations; never retries writes.
abstract interface class PluginsApi {
  Future<Json> pluginCatalog(String query);
  Future<Json> pluginDetails(String name, String version);
  Future<Json> pluginInventory();
  Future<Json> mutatePlugin(String name, String version, String action);
}

abstract class OdessyApi {
  bool get isDemo;
  String get identity;
  Future<List<String>> profiles();
  Future<Session> createSession();
  Future<Session> snapshot(String sid);
  Stream<SessionEvent> events(String sid, int after);
  Future<void> send(String sid, String text);
  Future<void> select(String sid, String profile);
  Future<void> stop(String sid);
  Future<void> approve(String sid, String id, bool approved);
  Future<void> answer(String sid, String id, String answer);
  Future<Json> settings();
  Future<Json> saveSettings(Json value);
  Future<void> deleteSession(String sid);
  void close();
}

/// Session-scoped jobs; submission is authorized by the service approval broker.
abstract interface class JobsApi {
  Future<Json> listJobs(String sid, {String? after, int limit = 50});
  Future<Json> readJob(String sid, String jobId);
  Future<Json> submitJob(String sid, Json request);
  Future<Json> cancelJob(String sid, String jobId);
}

/// Session-scoped two-step handoff runs between coding agents.
///
/// Starting and continuing wait for the service approval broker; the client
/// never sends an approval. Continuing names the hash of the output the user
/// saw, so a different output cannot be handed over in its place.
abstract interface class HandoffRunsApi {
  Future<Json> startRun(String sid, Json request);
  Future<Json> readRun(String sid, String runId);
  Future<Json> readRunArtifact(String sid, String runId);
  Future<Json> continueRun(String sid, String runId, String artifactSha256);
  Future<Json> cancelRun(String sid, String runId);
}

/// Read-only, service-owned local history of provider-reported API usage.
abstract interface class UsageHistoryApi {
  Future<Json> usageHistory({
    int days = 30,
    String? provider,
    String? model,
    int limit = 50,
    int offset = 0,
  });
}

/// Validate untrusted history before presentation or caching, including fakes.
Json validateUsageHistory(Json value) {
  Never invalid() => throw const FormatException('Invalid usage history');
  bool count(Object? v) => v is int && v >= 0;
  bool optionalCount(Object? v) => v == null || count(v);
  bool optionalText(Object? v) => v == null || v is String;
  bool optionalCost(Object? v) =>
      v == null || (v is num && v.isFinite && v >= 0);
  bool aggregate(Map row) =>
      const [
        'requests',
        'prompt',
        'cached',
        'completion',
        'cost',
        'currency',
      ].every(row.containsKey) &&
      count(row['requests']) &&
      optionalCount(row['prompt']) &&
      optionalCount(row['cached']) &&
      optionalCount(row['completion']) &&
      optionalCost(row['cost']) &&
      optionalText(row['currency']);
  if (value['schema_version'] != 1 ||
      value['summary'] is! Map ||
      !aggregate(value['summary'] as Map) ||
      !count(value['total']) ||
      !count(value['offset']) ||
      !count(value['limit']) ||
      (value['limit'] as int) < 1 ||
      (value['limit'] as int) > 100 ||
      (value['offset'] as int) > 100000 ||
      (value['recording_error'] != null && value['recording_error'] is! bool))
    invalid();
  for (final key in ['daily', 'groups', 'providers', 'requests', 'options']) {
    if (value[key] is! List || (value[key] as List).any((v) => v is! Map))
      invalid();
  }
  if ((value['groups'] as List).length > 100 ||
      (value['providers'] as List).length > 100 ||
      (value['options'] as List).length > 500 ||
      (value['requests'] as List).length > (value['limit'] as int) ||
      (value['requests'] as List).length > (value['total'] as int)) invalid();
  for (final row in value['daily'] as List) {
    final day = row['day'];
    if (!aggregate(row) ||
        day is! String ||
        !RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(day) ||
        DateTime.tryParse(day) == null) invalid();
  }
  for (final row in [
    ...(value['groups'] as List),
    ...(value['providers'] as List),
  ]) {
    if (!aggregate(row) ||
        !optionalText(row['provider']) ||
        !optionalText(row['model'])) invalid();
  }
  for (final row in value['requests'] as List) {
    if (!const [
          'id',
          'recorded_at',
          'provider',
          'model',
          'participant',
          'prompt',
          'cached',
          'completion',
          'cost',
          'currency',
        ].every(row.containsKey) ||
        !count(row['id']) ||
        row['recorded_at'] is! String ||
        DateTime.tryParse(row['recorded_at'] as String) == null ||
        !optionalText(row['provider']) ||
        !optionalText(row['model']) ||
        !optionalText(row['participant']) ||
        !optionalCount(row['prompt']) ||
        !optionalCount(row['cached']) ||
        !optionalCount(row['completion']) ||
        !optionalCost(row['cost']) ||
        !optionalText(row['currency'])) invalid();
  }
  for (final row in value['options'] as List) {
    if (!row.containsKey('provider') ||
        !row.containsKey('model') ||
        !optionalText(row['provider']) ||
        !optionalText(row['model'])) invalid();
  }
  return freezeJson(value);
}

/// Redacted runtime inventory; it does not expose values or mutate settings.
abstract interface class RuntimeSettingsApi {
  Future<Json> runtimeSettings();
}

/// Optional: choose the runtime engine for a **new** session (prompt 12).
///
/// A service that predates runtime selection does not implement this; callers keep using
/// [OdessyApi.createSession] in that case. Naming an engine is an explicit choice and
/// applies to the session being created — an existing session keeps its backend.
abstract interface class RuntimeSelectionApi {
  /// `{"default": "legacy", "engines": [...], "known": [...]}` as the service reports it.
  Future<Json> runtimeEngines();

  /// Create a session on [runtime]; `null` keeps the service's default.
  Future<Session> createSessionOn({String? runtime});
}

/// Compare-and-save for the connected service's collaboration limit.
abstract interface class ConsultationLimitApi {
  Future<Json> readConsultationLimit();
  Future<Json> saveConsultationLimit(Json update);
}

abstract interface class ContextLimitApi {
  Future<Json> readContextLimit();
  Future<Json> saveContextLimit(Json update);
}

abstract interface class RoundLimitApi {
  Future<Json> readRoundLimit();
  Future<Json> saveRoundLimit(Json update);
}

abstract interface class CollaborationEnabledApi {
  Future<Json> readCollaborationEnabled();
  Future<Json> saveCollaborationEnabled(Json update);
}

abstract interface class ContextCompactionApi {
  Future<String> compactContext(String sid);
}

abstract interface class ModelProfilesApi {
  Future<Json> modelProfiles();
  Future<Json> updateModelProfile(String name, Json update);
}

abstract interface class ModelProfileManagementApi {
  Future<List<Json>> modelProfileProviders();
  Future<Json> createModelProfile(Json value);
  Future<Json> deleteModelProfile(String name, Json version);
}

abstract interface class ModelProviderSwitchApi {
  Future<Json> switchModelProvider(String name, Json update);
}

abstract interface class ModelProfilePricingApi {
  Future<Json> modelProfilePricing(String name);
  Future<Json> saveModelProfilePricing(String name, Json update);
}

abstract interface class ModelCredentialReferenceApi {
  Future<Json> modelCredentialReference(String name);
  Future<Json> saveModelCredentialReference(String name, Json update);
}

abstract interface class ModelProfileLimitsApi {
  Future<Json> modelProfileLimits(String name);
  Future<Json> saveModelProfileLimits(String name, Json update);
}

/// Local coordinator commands. Remote credentials stay entirely inside Python.
abstract interface class ExecutionHostsApi {
  Future<Json> scanExecutionHosts();
  Future<Json> executionHostStatus();
  Future<Json> connectExecutionHost(String id);
  Future<void> disconnectExecutionHost();
}

/// SSH setup and device inventory using the user's OpenSSH configuration.
abstract interface class SshConnectionApi {
  Future<Json> sshAliases();
  Future<Json> sshTarget();
  Future<Json> inspectSshAlias(String alias);
  Future<Json> testSshAlias(String alias);
  Future<Json> saveSshTarget(String alias, {String displayName = ''});
  Future<Json> removeSshTarget();
  Future<Json> sshComputer();
}

/// Disconnect the specific monitored SSH device shown to the user.
abstract interface class SshDeviceTargetApi {
  Future<Json> removeSshDeviceTarget(String hostId);
}

/// Actions bound to a specific SSH host in Devices.
abstract interface class SshManagedDeviceApi {
  Future<Json> renameSshDeviceTarget(String hostId, String displayName);
  Future<Json> enableSshExecutionForHost(String hostId);
}

/// Optional password actions. Credentials are sent only to the authenticated local service.
abstract interface class SshPasswordConnectionApi {
  Future<Json> testSshPassword(String target, String password);
  Future<Json> saveSshPassword(String target, String password);
}

/// SSH login; passwords and command grants never become preferences.
abstract interface class TemporarySshConnectionApi {
  Future<Json> connectSsh(String target, {int? port, String password = ''});
}

abstract interface class SshHardwareApi {
  Future<Json> connectNamedSsh(
    String target, {
    int? port,
    String password = '',
    required String displayName,
  });
  Future<Json> sshHardwareStatus();
  Future<Json> enableSshHardware(String hostId);
  Future<Json> renameSshHardware(String deviceId, String alias);
  Future<Json> disableSshHardware(String deviceId);
}

abstract interface class MultiHostSshApi {
  Future<Json> disconnectSshDevice(String connectionId);
}

abstract interface class SshExecutionApi {
  Future<Json> sshExecutionStatus();
  Future<Json> enableSshExecution();
  Future<Json> disableSshExecution();
}

class SshConnectionFailure implements Exception {
  const SshConnectionFailure(this.status, [this.message = '']);
  final int status;
  final String message;
  @override
  String toString() => 'SSH connection request failed ($status)';
}

class ExecutionConnectionFailure implements Exception {
  const ExecutionConnectionFailure(this.message);
  final String message;
  @override
  String toString() => message;
}

class ApiFailure implements Exception {
  const ApiFailure(this.status);
  final int status;
  @override
  String toString() => switch (status) {
        401 => 'Authentication failed. Check the bearer token.',
        404 ||
        409 ||
        410 =>
          'Request is stale, already resolved, or unavailable. Refresh the session.',
        503 =>
          'The coordinator could not start the model. Check your API key and model settings.',
        _ => 'Odessy service returned HTTP $status.',
      };
}

class LocalApi
    implements
        OdessyApi,
        AgentBasicsConnection,
        PluginsApi,
        SessionDirectoryApi,
        WorkspaceInspectorApi,
        DeviceJobsApi,
        ConversationDeviceJobsApi,
        WorkspaceAttachmentApi,
        UsageHistoryApi,
        ProfileMetadataApi,
        JobsApi,
        HandoffRunsApi,
        RuntimeSettingsApi,
        RuntimeSelectionApi,
        ConsultationLimitApi,
        ContextLimitApi,
        RoundLimitApi,
        CollaborationEnabledApi,
        ModelProfilesApi,
        ContextCompactionApi,
        ModelProfileManagementApi,
        ModelProviderSwitchApi,
        ModelProfilePricingApi,
        ModelCredentialReferenceApi,
        ModelProfileLimitsApi,
        RuntimeConfigurationApi,
        DesktopVoiceApi,
        LiveVoiceConfigurationApi,
        ExecutionHostsApi,
        SshConnectionApi,
        SshDeviceTargetApi,
        SshManagedDeviceApi,
        SshPasswordConnectionApi,
        TemporarySshConnectionApi,
        SshHardwareApi,
        SshExecutionApi,
        MultiHostSshApi {
  LocalApi(this.base, String token) : _token = token {
    if (!['http', 'https'].contains(base.scheme) ||
        !['localhost', '127.0.0.1', '::1'].contains(base.host) ||
        base.userInfo.isNotEmpty ||
        base.hasQuery ||
        base.hasFragment ||
        (base.path.isNotEmpty && base.path != '/') ||
        base.port < 1 ||
        base.port > 65535 ||
        token.trim().isEmpty) {
      throw ArgumentError(
        'Use a loopback HTTP address and a nonempty bearer token.',
      );
    }
    _http.connectionTimeout = const Duration(seconds: 5);
  }

  @override
  Future<Json> pluginCatalog(String query) =>
      _json('/v1/plugins/catalog?q=${Uri.encodeQueryComponent(query)}');
  @override
  Future<Json> pluginDetails(String name, String version) => _json(
        '/v1/plugins/details?name=${Uri.encodeQueryComponent(name)}&version=${Uri.encodeQueryComponent(version)}',
      );
  @override
  Future<Json> pluginInventory() => _json('/v1/plugins');
  @override
  Future<Json> mutatePlugin(String name, String version, String action) =>
      _json(
          '/v1/plugins',
          'POST',
          {
            'name': name,
            'version': version,
            'action': action,
          },
          const Duration(seconds: 90));

  final Uri base;
  final String _token;
  final HttpClient _http = HttpClient()..autoUncompress = true;
  final Set<HttpClient> _streams = {};
  final Set<MonitoringClient> _monitoring = {};
  bool _closed = false;

  @override
  late final AgentBasicsClient agentBasics = AgentBasicsClient(
    (path, method, body) => _json(
      path,
      method,
      body,
      method != 'GET' &&
              RegExp(r'/(terminals|checkpoints|restore)$').hasMatch(path)
          ? const Duration(minutes: 5)
          : const Duration(seconds: 12),
    ),
  );

  /// Read-only monitoring bound to this immutable origin and in-memory bearer.
  MonitoringClient createMonitoringClient() {
    if (_closed) throw StateError('Local client is closed.');
    late final MonitoringClient client;
    client = _OwnedMonitoringClient(
      base,
      _token,
      () => _monitoring.remove(client),
      sshTarget,
    );
    _monitoring.add(client);
    return client;
  }

  @override
  bool get isDemo => false;
  @override
  String get identity => base.origin;
  @override
  Future<SessionDirectoryPage> listSessions({
    int limit = 50,
    int offset = 0,
  }) async {
    if (limit < 1 || limit > 100 || offset < 0 || offset > 100000) {
      throw ArgumentError('Invalid session page');
    }
    return SessionDirectoryPage.fromJson(
      await _json('/v1/sessions?limit=$limit&offset=$offset'),
    );
  }

  late final WorkspaceInspectorClient _workspaceInspector =
      WorkspaceInspectorClient((path) => _json(path));
  @override
  Future<WorkspaceDescriptor> workspace(String sid) =>
      _workspaceInspector.workspace(sid);
  @override
  Future<WorkspaceTree> listWorkspace(String sid, {String path = '.'}) =>
      _workspaceInspector.listWorkspace(sid, path: path);
  @override
  Future<WorkspaceTextFile> readWorkspaceFile(String sid, String path) =>
      _workspaceInspector.readWorkspaceFile(sid, path);

  @override
  Future<List<DeviceJob>> deviceJobs(String sessionId) async {
    final response = await _json(
      '/v1/sessions/${devicePathId(sessionId)}/device-jobs',
    );
    final rows = response['jobs'];
    if (rows is! List || rows.length > 1000)
      throw const FormatException('Invalid device job list');
    final jobs = rows
        .map((row) => DeviceJob.fromJson(Map<String, dynamic>.from(row as Map)))
        .toList();
    if (jobs.any((job) => job.sessionId != sessionId))
      throw const FormatException('Device job owner mismatch');
    return List.unmodifiable(jobs);
  }

  @override
  Future<List<DeviceJob>> conversationDeviceJobs(String conversationId) async {
    final response = await _json(
      '/v1/conversations/${devicePathId(conversationId)}/device-jobs',
    );
    final rows = response['jobs'];
    if (rows is! List || rows.length > 1000)
      throw const FormatException('Invalid device job list');
    final jobs = rows
        .map((row) => DeviceJob.fromJson(Map<String, dynamic>.from(row as Map)))
        .toList();
    if (jobs.any((job) => job.conversationId != conversationId))
      throw const FormatException('Device conversation mismatch');
    return List.unmodifiable(jobs);
  }

  @override
  Future<Uint8List> conversationDeviceArtifact(
    String conversationId,
    DeviceJob job,
  ) {
    if (job.conversationId != conversationId)
      throw const FormatException('Device conversation mismatch');
    return _deviceArtifact(
      job,
      '/v1/conversations/${devicePathId(conversationId)}/device-jobs/${devicePathId(job.id)}',
    );
  }

  @override
  Future<DeviceJob> deviceJob(String sessionId, String jobId) async {
    final job = DeviceJob.fromJson(
      await _json(
        '/v1/sessions/${devicePathId(sessionId)}/device-jobs/${devicePathId(jobId)}',
      ),
    );
    if (job.sessionId != sessionId || job.id != jobId) {
      throw const FormatException('Device job identity mismatch');
    }
    return job;
  }

  @override
  Future<Uint8List> deviceArtifact(DeviceJob job) => _deviceArtifact(
        job,
        '/v1/sessions/${devicePathId(job.sessionId)}/device-jobs/${devicePathId(job.id)}',
      );

  Future<Uint8List> _deviceArtifact(DeviceJob job, String jobPath) async {
    final artifact = job.artifact;
    if (artifact == null ||
        artifact.jobId != job.id ||
        artifact.byteSize < 8 ||
        artifact.byteSize > 256 * 1024 ||
        job.state != 'completed') {
      throw const FormatException('No image reference for this job');
    }
    final response = await _open(
      '$jobPath/artifacts/${devicePathId(artifact.id)}',
      'GET',
    );
    if (response.statusCode != 200 ||
        response.headers.contentType?.mimeType != 'image/png' ||
        (response.contentLength != -1 &&
            response.contentLength != artifact.byteSize)) {
      await response.drain<void>().timeout(const Duration(seconds: 12));
      throw const FormatException('Invalid image response');
    }
    final bytes = BytesBuilder(copy: false);
    await for (final chunk in response.timeout(const Duration(seconds: 12))) {
      if (bytes.length + chunk.length > artifact.byteSize) {
        throw const FormatException('Image exceeds its bounded reference');
      }
      bytes.add(chunk);
    }
    final value = bytes.takeBytes();
    const signature = [137, 80, 78, 71, 13, 10, 26, 10];
    if (value.length != artifact.byteSize ||
        !List.generate(8, (i) => value[i] == signature[i]).every((v) => v)) {
      throw const FormatException('Invalid PNG bytes');
    }
    return value;
  }

  Future<HttpClientResponse> _open(
    String path,
    String method, [
    Json? data,
    HttpClient? client,
    Duration responseTimeout = const Duration(seconds: 12),
  ]) async {
    if (_closed) throw StateError('Local client is closed.');
    final request = await (client ?? _http)
        .openUrl(method, base.resolve(path))
        .timeout(const Duration(seconds: 8));
    request.followRedirects =
        false; // Never forward the token to another origin.
    request.headers.set(HttpHeaders.authorizationHeader, 'Bearer $_token');
    if (data != null) {
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode(data));
    }
    final HttpClientResponse response;
    try {
      response = await request.close().timeout(responseTimeout);
    } on TimeoutException {
      request.abort();
      rethrow;
    }
    if (response.statusCode >= 300) {
      if (path.startsWith('/v1/ssh/')) {
        final bytes = <int>[];
        await for (final chunk in response.timeout(
          const Duration(seconds: 12),
        )) {
          if (bytes.length + chunk.length > 8192) {
            throw SshConnectionFailure(response.statusCode);
          }
          bytes.addAll(chunk);
        }
        String detail = '';
        try {
          final decoded = jsonDecode(utf8.decode(bytes));
          if (decoded is Map &&
              decoded['detail'] is String &&
              (decoded['detail'] as String).length <= 1024)
            detail = decoded['detail'] as String;
        } catch (_) {}
        throw SshConnectionFailure(response.statusCode, detail);
      }
      if (path.endsWith('/voice') || path == '/v1/voice/configuration') {
        final bytes = <int>[];
        await for (final chunk in response.timeout(
          const Duration(seconds: 12),
        )) {
          if (bytes.length + chunk.length > 8192) {
            throw VoiceActionFailure(
              response.statusCode,
              'Audio request failed (HTTP ${response.statusCode}).',
            );
          }
          bytes.addAll(chunk);
        }
        String? detail;
        try {
          final decoded = jsonDecode(utf8.decode(bytes));
          if (decoded is Map && decoded['detail'] is String) {
            detail = decoded['detail'] as String;
          }
        } catch (_) {}
        throw VoiceActionFailure(
          response.statusCode,
          detail != null && detail.isNotEmpty && detail.length <= 512
              ? detail
              : 'Audio request failed (HTTP ${response.statusCode}).',
        );
      }
      await response.drain<void>().timeout(const Duration(seconds: 12));
      throw ApiFailure(response.statusCode);
    }
    return response;
  }

  Future<Json> _json(
    String path, [
    String method = 'GET',
    Json? data,
    Duration responseTimeout = const Duration(seconds: 12),
  ]) async {
    final response = await _open(path, method, data, null, responseTimeout);
    if (response.statusCode == 204) return {};
    final bytes = <int>[];
    await for (final chunk in response.timeout(const Duration(seconds: 12))) {
      if (bytes.length + chunk.length > 4 * 1024 * 1024)
        throw const FormatException('Response exceeds 4 MiB');
      bytes.addAll(chunk);
    }
    return jsonDecode(utf8.decode(bytes)) as Json;
  }

  @override
  Future<Json> usageHistory({
    int days = 30,
    String? provider,
    String? model,
    int limit = 50,
    int offset = 0,
  }) async {
    if (![0, 7, 30, 90].contains(days) ||
        limit < 1 ||
        limit > 100 ||
        offset < 0 ||
        offset > 100000 ||
        (provider != null && (provider.isEmpty || provider.length > 200)) ||
        (model != null && (model.isEmpty || model.length > 200))) {
      throw ArgumentError('Invalid usage history filters');
    }
    return validateUsageHistory(
      await _json(
        Uri(
          path: '/v1/usage/history',
          queryParameters: {
            'days': '$days',
            'limit': '$limit',
            'offset': '$offset',
            if (provider != null) 'provider': provider,
            if (model != null) 'model': model,
          },
        ).toString(),
      ),
    );
  }

  @override
  Future<Json> scanExecutionHosts() => _json('/v1/execution-hosts');
  @override
  Future<Json> executionHostStatus() => _json('/v1/execution-hosts/status');

  Future<Json> _sshJson(
    String path, [
    String method = 'GET',
    Json? data,
    Duration timeout = const Duration(seconds: 12),
  ]) async {
    try {
      return await _json(path, method, data, timeout);
    } on ApiFailure catch (error) {
      throw SshConnectionFailure(error.status);
    }
  }

  @override
  Future<Json> sshAliases() => _sshJson('/v1/ssh/aliases');
  @override
  Future<Json> sshTarget() => _sshJson('/v1/ssh/target');
  @override
  Future<Json> sshExecutionStatus() => _sshJson('/v1/ssh/execution');
  @override
  Future<Json> enableSshExecution() =>
      _sshJson('/v1/ssh/execution', 'POST', {'confirmed': true});
  @override
  Future<Json> disableSshExecution() => _sshJson('/v1/ssh/execution', 'DELETE');
  @override
  Future<Json> disconnectSshDevice(String connectionId) => _sshJson(
        '/v1/ssh/execution?connection_id=${Uri.encodeQueryComponent(connectionId)}',
        'DELETE',
      );
  @override
  Future<Json> inspectSshAlias(String alias) => _sshJson(
        '/v1/ssh/inspect',
        'POST',
        {'alias': alias},
        const Duration(seconds: 25),
      );
  @override
  Future<Json> testSshAlias(String alias) => _sshJson(
      '/v1/ssh/test',
      'POST',
      {
        'alias': alias,
      },
      const Duration(seconds: 25));
  @override
  Future<Json> saveSshTarget(String alias, {String displayName = ''}) =>
      _sshJson(
          '/v1/ssh/target',
          'POST',
          {
            'alias': alias,
            'display_name': displayName,
          },
          const Duration(seconds: 25));
  @override
  Future<Json> removeSshTarget() => _sshJson('/v1/ssh/target', 'DELETE');

  @override
  Future<Json> removeSshDeviceTarget(String hostId) =>
      _sshJson('/v1/ssh/target/${Uri.encodeComponent(hostId)}', 'DELETE');
  @override
  Future<Json> renameSshDeviceTarget(String hostId, String displayName) =>
      _sshJson('/v1/ssh/target/${Uri.encodeComponent(hostId)}', 'PATCH',
          {'display_name': displayName});
  @override
  Future<Json> enableSshExecutionForHost(String hostId) => _sshJson(
      '/v1/ssh/execution', 'POST', {'confirmed': true, 'host_id': hostId});
  @override
  Future<Json> sshComputer() => _sshJson('/v1/ssh/computer');
  @override
  Future<Json> connectSsh(String target, {int? port, String password = ''}) =>
      connectNamedSsh(target, port: port, password: password, displayName: '');
  @override
  Future<Json> sshHardwareStatus() => _sshJson('/v1/ssh/hardware');
  @override
  Future<Json> enableSshHardware(String hostId) => _sshJson(
        '/v1/ssh/hardware',
        'POST',
        {'host_id': hostId, 'confirmed': true},
        const Duration(seconds: 45),
      );
  @override
  Future<Json> renameSshHardware(String deviceId, String alias) => _sshJson(
        '/v1/ssh/hardware/${Uri.encodeComponent(deviceId)}',
        'PATCH',
        {'alias': alias},
      );
  @override
  Future<Json> disableSshHardware(String deviceId) =>
      _sshJson('/v1/ssh/hardware/${Uri.encodeComponent(deviceId)}', 'DELETE');
  @override
  Future<Json> connectNamedSsh(
    String target, {
    int? port,
    String password = '',
    required String displayName,
  }) =>
      _sshJson(
          '/v1/ssh/connect',
          'POST',
          {
            'target': target,
            if (port != null) 'port': port,
            if (password.isNotEmpty) 'password': password,
            if (displayName.trim().isNotEmpty)
              'display_name': displayName.trim(),
          },
          const Duration(seconds: 60));
  @override
  Future<Json> testSshPassword(String target, String password) => _sshJson(
        '/v1/ssh/test',
        'POST',
        {'alias': target, 'password': password},
        const Duration(seconds: 25),
      );
  @override
  Future<Json> saveSshPassword(String target, String password) => _sshJson(
        '/v1/ssh/target',
        'POST',
        {'alias': target, 'password': password},
        const Duration(seconds: 25),
      );
  @override
  Future<void> disconnectExecutionHost() async {
    await _json('/v1/execution-hosts/disconnect', 'POST');
  }

  @override
  Future<Json> connectExecutionHost(String id) async {
    try {
      final response = await _open(
        '/v1/execution-hosts/connect',
        'POST',
        {'id': id},
        null,
        const Duration(seconds: 90),
      );
      final bytes = <int>[];
      await for (final chunk in response.timeout(const Duration(seconds: 12))) {
        bytes.addAll(chunk);
        if (bytes.length > 65536)
          throw const FormatException('Connection response exceeds 64 KiB');
      }
      return jsonDecode(utf8.decode(bytes)) as Json;
    } on ApiFailure catch (error) {
      throw ExecutionConnectionFailure(switch (error.status) {
        403 =>
          'The execution host declined or did not answer. Press Connect to ask again.',
        409 =>
          'Stop any active turn, disconnect the current host, or refresh nearby hosts before retrying.',
        503 =>
          'The execution host could not connect its tools. Restart sharing there and retry. Chat remains available.',
        _ =>
          'Connection request failed. Check the local coordinator and execution host.',
      });
    }
  }

  String _session(String sid) => '/v1/sessions/${Uri.encodeComponent(sid)}';

  @override
  Future<Json> runtimeSettings() async {
    final result = await _json('/v1/runtime-settings');
    if (result.keys.any(
          (key) => !const {
            'schema_version',
            'instance_id',
            'settings',
          }.contains(key),
        ) ||
        result['schema_version'] != 1 ||
        result['instance_id'] is! String ||
        (result['instance_id'] as String).isEmpty ||
        result['settings'] is! List ||
        (result['settings'] as List).length > 512) {
      throw const FormatException('Invalid runtime settings');
    }
    final names = <String>{};
    for (final item in result['settings'] as List) {
      if (item is! Map ||
          item['name'] is! String ||
          !RegExp(r'^ODESSY_[A-Z0-9_]{1,128}$')
              .hasMatch(item['name'] as String) ||
          !names.add(item['name'] as String) ||
          item['kind'] is! String ||
          item['summary'] is! String ||
          item['configured'] is! bool ||
          item['sensitive'] is! bool ||
          item['internal'] is! bool ||
          item['editable'] != false ||
          item.keys.any(
            (key) => !const {
              'name',
              'kind',
              'summary',
              'configured',
              'sensitive',
              'internal',
              'editable',
            }.contains(key),
          )) {
        throw const FormatException('Invalid runtime setting');
      }
    }
    return freezeJson(result);
  }

  String _job(String sid, String id) {
    if (!RegExp(r'^[a-f0-9]{32}$').hasMatch(id)) {
      throw const FormatException('Invalid job ID');
    }
    return '${_session(sid)}/jobs/$id';
  }

  @override
  Future<Json> listJobs(String sid, {String? after, int limit = 50}) async {
    if (limit < 1 ||
        limit > 50 ||
        (after != null && !RegExp(r'^[a-f0-9]{32}$').hasMatch(after))) {
      throw const FormatException('Invalid job page');
    }
    final query = Uri(
      queryParameters: {'limit': '$limit', if (after != null) 'after': after},
    ).query;
    final result = await _json('${_session(sid)}/jobs?$query');
    if (result['jobs'] is! List ||
        (result['jobs'] as List).length > limit ||
        (result['next_cursor'] != null &&
            (result['next_cursor'] is! String ||
                !RegExp(r'^[a-f0-9]{32}$')
                    .hasMatch(result['next_cursor'] as String)))) {
      throw const FormatException('Invalid job listing');
    }
    for (final item in result['jobs'] as List) {
      if (item is! Map ||
          item['job_id'] is! String ||
          !RegExp(r'^[a-f0-9]{32}$').hasMatch(item['job_id'] as String) ||
          item['state'] is! String ||
          item['participant'] is! String ||
          item['mode'] is! String ||
          item['remote_state_unknown'] is! bool) {
        throw const FormatException('Invalid job summary');
      }
    }
    return freezeJson(result);
  }

  @override
  Future<Json> readJob(String sid, String jobId) => _json(_job(sid, jobId));
  @override
  Future<Json> submitJob(String sid, Json request) => _json(
        '${_session(sid)}/jobs',
        'POST',
        request,
        const Duration(minutes: 5),
      );
  @override
  Future<Json> cancelJob(String sid, String jobId) =>
      _json('${_job(sid, jobId)}/cancel', 'POST');

  String _run(String sid, String id) {
    if (!isRunId(id)) throw const FormatException('Invalid run ID');
    return '${_session(sid)}/runs/$id';
  }

  static const _runFields = {
    'flow',
    'from_participant',
    'from_task',
    'to_participant',
    'to_task',
  };

  @override
  Future<Json> startRun(String sid, Json request) async {
    if (request.keys.toSet().difference(_runFields).isNotEmpty ||
        _runFields.any((key) => request[key] is! String) ||
        !handoffFlows.contains(request['flow'])) {
      throw const FormatException('Invalid handoff request');
    }
    // Waits for the approval the service asks for before anything starts.
    return parseRunSnapshot(
      await _json(
        '${_session(sid)}/runs',
        'POST',
        request,
        const Duration(minutes: 5),
      ),
    );
  }

  @override
  Future<Json> readRun(String sid, String runId) async =>
      parseRunSnapshot(await _json(_run(sid, runId)));
  @override
  Future<Json> readRunArtifact(String sid, String runId) async =>
      parseRunArtifact(await _json('${_run(sid, runId)}/artifact'));
  @override
  Future<Json> continueRun(
    String sid,
    String runId,
    String artifactSha256,
  ) async {
    if (!isArtifactSha256(artifactSha256)) {
      throw const FormatException('Invalid artifact hash');
    }
    return parseRunSnapshot(
      await _json(
          '${_run(sid, runId)}/continue',
          'POST',
          {
            'artifact_sha256': artifactSha256,
          },
          const Duration(minutes: 5)),
    );
  }

  @override
  Future<Json> cancelRun(String sid, String runId) async => parseRunSnapshot(
        await _json(
          '${_run(sid, runId)}/cancel',
          'POST',
          null,
          const Duration(minutes: 2),
        ),
      );

  @override
  Future<VoiceSnapshot> voiceState(String sid) async =>
      VoiceSnapshot.fromJson(await _json('${_session(sid)}/voice'));
  @override
  Future<Json> applyVoiceConfiguration(String fingerprint) =>
      _json('/v1/voice/configuration', 'POST', {'fingerprint': fingerprint});
  @override
  Future<VoiceSnapshot> voiceCommand(
    String sid,
    String action, {
    String? captureId,
    String? interactionId,
  }) async =>
      VoiceSnapshot.fromJson(
        await _json('${_session(sid)}/voice', 'POST', {
          'action': action,
          if (captureId != null) 'capture_id': captureId,
          if (interactionId != null) 'expected_interaction_id': interactionId,
        }),
      );
  @override
  Future<RuntimeCapabilities> runtimeCapabilities() async =>
      RuntimeCapabilities.fromJson(await _json('/v1/capabilities'));
  @override
  Future<String> prepareRestart(String serviceInstance) async =>
      (await _json('/v1/lifecycle/prepare-restart', 'POST', {
        'service_instance_id': serviceInstance,
      }))['ticket'] as String;
  @override
  Future<void> resumeAdmission(String ticket) async {
    await _json('/v1/lifecycle/resume', 'POST', {'ticket': ticket});
  }

  @override
  Future<List<String>> profiles() async =>
      ((await _json('/v1/profiles'))['profiles'] as Map)
          .keys
          .cast<String>()
          .toList();
  @override
  Future<List<Profile>> profileMetadata() async {
    final values = (await _json('/v1/profiles'))['profiles'] as Map;
    return List.unmodifiable(
      values.entries.map(
        (e) => Profile(
          e.key as String,
          e.value is Map ? Map<String, dynamic>.from(e.value) : {},
        ),
      ),
    );
  }

  @override
  Future<Session> createSession() async => Session.fromJson(
        await _json('/v1/sessions', 'POST', null, const Duration(seconds: 90)),
      );
  @override
  Future<Json> runtimeEngines() async {
    final data = await _json('/v1/capabilities');
    final runtime = data['runtime'];
    return runtime is Map
        ? Map<String, dynamic>.from(runtime)
        : <String, dynamic>{};
  }

  @override
  Future<Session> createSessionOn({String? runtime}) async => Session.fromJson(
        await _json(
          '/v1/sessions',
          'POST',
          runtime == null ? null : <String, dynamic>{'runtime': runtime},
          const Duration(seconds: 90),
        ),
      );
  @override
  Future<Session> snapshot(String sid) async =>
      Session.fromJson(await _json(_session(sid)));

  @override
  Future<String> compactContext(String sid) async {
    final result = await _json(
      '${_session(sid)}/compact',
      'POST',
      null,
      const Duration(seconds: 20),
    );
    final method = result['method'];
    if (method is! String)
      throw const FormatException('Missing compaction result');
    return method;
  }

  @override
  Stream<SessionEvent> events(String sid, int after) {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 5);
    _streams.add(client);
    var cancelled = false;
    StreamSubscription<SessionEvent>? subscription;
    late final StreamController<SessionEvent> output;
    output = StreamController<SessionEvent>(
      onListen: () {
        unawaited(() async {
          try {
            final response = await _open(
              '${_session(sid)}/events?after_id=$after',
              'GET',
              null,
              client,
            );
            if (cancelled) return;
            subscription = decodeEvents(
              utf8.decoder.bind(
                response.timeout(const Duration(seconds: 35)),
              ),
            ).listen(
              (event) {
                if (!cancelled) output.add(event);
              },
              onError: (Object error, StackTrace stack) {
                if (!cancelled) output.addError(error, stack);
              },
              onDone: () {
                _streams.remove(client);
                client.close(force: true);
                unawaited(output.close());
              },
            );
          } catch (error, stack) {
            if (!cancelled) {
              output.addError(error, stack);
              unawaited(output.close());
            }
          }
        }());
      },
      onCancel: () {
        cancelled = true;
        _streams.remove(client);
        // Close this stream's socket before cancelling the async parser, whose
        // pending read otherwise waits for the next heartbeat indefinitely.
        client.close(force: true);
        unawaited(subscription?.cancel().catchError((Object _) {}));
      },
    );
    return output.stream;
  }

  @override
  Future<void> send(String sid, String text) async {
    await _json('${_session(sid)}/turns', 'POST', {'text': text});
  }

  @override
  Future<void> sendWithAttachments(
    String sid,
    String text,
    List<WorkspaceTextFile> attachments,
  ) async {
    if (attachments.isEmpty || attachments.length > 16) {
      throw ArgumentError('Select 1 to 16 reviewed workspace files');
    }
    if (attachments.any((file) => file.sessionId != sid)) {
      throw StateError('Attachment session changed');
    }
    await _json('${_session(sid)}/turns', 'POST', {
      'text': text,
      'attachments': [
        for (final file in attachments)
          {
            'path': file.path,
            'sha256': file.sha256,
            'service_instance_id': file.serviceInstanceId,
            'workspace_id': file.workspaceId,
          },
      ],
    });
  }

  @override
  Future<void> select(String sid, String profile) async {
    await _json('${_session(sid)}/model', 'PUT', {'profile': profile});
  }

  @override
  Future<void> stop(String sid) async {
    await _json('${_session(sid)}/stop', 'POST');
  }

  @override
  Future<void> approve(String sid, String id, bool approved) async {
    await _json(
      '${_session(sid)}/approvals/${Uri.encodeComponent(id)}',
      'POST',
      {'approved': approved},
    );
  }

  @override
  Future<void> answer(String sid, String id, String answer) async {
    await _json(
      '${_session(sid)}/questions/${Uri.encodeComponent(id)}',
      'POST',
      {'answer': answer},
    );
  }

  @override
  Future<Json> settings() => _json('/v1/settings');
  @override
  Future<Json> saveSettings(Json value) => _json('/v1/settings', 'PUT', value);

  Json _validConsultationLimit(Json value) {
    if (value.keys.toSet().difference({
          'instance_id',
          'revision',
          'max_consultations',
        }).isNotEmpty ||
        value.length != 3 ||
        value['instance_id'] is! String ||
        (value['instance_id'] as String).isEmpty ||
        value['revision'] is! int ||
        (value['revision'] as int) < 0 ||
        value['max_consultations'] is! int ||
        (value['max_consultations'] as int) < 0 ||
        (value['max_consultations'] as int) > 32) {
      throw const FormatException('Invalid collaboration limit');
    }
    return value;
  }

  @override
  Future<Json> readConsultationLimit() async =>
      _validConsultationLimit(await _json('/v1/settings/consultation-limit'));

  @override
  Future<Json> saveConsultationLimit(Json update) async =>
      _validConsultationLimit(
        await _json('/v1/settings/consultation-limit', 'PUT', update),
      );

  Json _validContextLimit(Json value) {
    if (value.length != 3 ||
        value['instance_id'] is! String ||
        (value['instance_id'] as String).isEmpty ||
        value['revision'] is! int ||
        (value['revision'] as int) < 0 ||
        value['max_context_chars'] is! int ||
        (value['max_context_chars'] as int) < 1 ||
        (value['max_context_chars'] as int) > 100000) {
      throw const FormatException('Invalid context limit');
    }
    return freezeJson(value);
  }

  @override
  Future<Json> readContextLimit() async =>
      _validContextLimit(await _json('/v1/settings/context-limit'));
  @override
  Future<Json> saveContextLimit(Json update) async => _validContextLimit(
        await _json('/v1/settings/context-limit', 'PUT', update),
      );

  Json _validRoundLimit(Json value) {
    if (value.length != 3 ||
        value['instance_id'] is! String ||
        (value['instance_id'] as String).isEmpty ||
        value['revision'] is! int ||
        (value['revision'] as int) < 0 ||
        value['max_rounds'] is! int ||
        (value['max_rounds'] as int) < 0 ||
        (value['max_rounds'] as int) > 32) {
      throw const FormatException('Invalid round limit');
    }
    return freezeJson(value);
  }

  @override
  Future<Json> readRoundLimit() async =>
      _validRoundLimit(await _json('/v1/settings/round-limit'));
  @override
  Future<Json> saveRoundLimit(Json update) async =>
      _validRoundLimit(await _json('/v1/settings/round-limit', 'PUT', update));

  Json _validCollaborationEnabled(Json value) {
    if (value.length != 3 ||
        value['instance_id'] is! String ||
        (value['instance_id'] as String).isEmpty ||
        value['revision'] is! int ||
        (value['revision'] as int) < 0 ||
        value['enabled'] is! bool) {
      throw const FormatException('Invalid collaboration setting');
    }
    return freezeJson(value);
  }

  @override
  Future<Json> readCollaborationEnabled() async => _validCollaborationEnabled(
        await _json('/v1/settings/collaboration-enabled'),
      );
  @override
  Future<Json> saveCollaborationEnabled(Json update) async =>
      _validCollaborationEnabled(
        await _json('/v1/settings/collaboration-enabled', 'PUT', update),
      );

  Json _validModelProfiles(Json data) {
    if (data.length != 3 ||
        data['instance_id'] is! String ||
        (data['instance_id'] as String).isEmpty ||
        data['revision'] is! int ||
        (data['revision'] as int) < 0 ||
        data['profiles'] is! List ||
        (data['profiles'] as List).length > 128) {
      throw const FormatException('Invalid model profiles');
    }
    final names = <String>{};
    for (final item in data['profiles'] as List) {
      if (item is! Map ||
          item.length != 5 ||
          item['name'] is! String ||
          !RegExp(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
              .hasMatch(item['name'] as String) ||
          !names.add(item['name'] as String) ||
          !const {'cloud', 'ollama'}.contains(item['adapter']) ||
          item['provider'] is! String ||
          item['model'] is! String ||
          item['endpoint'] is! String ||
          (item['provider'] as String).length > 4096 ||
          (item['model'] as String).length > 4096 ||
          (item['endpoint'] as String).length > 4096) {
        throw const FormatException('Invalid model profile');
      }
    }
    return freezeJson(data);
  }

  @override
  Future<Json> modelProfiles() async =>
      _validModelProfiles(await _json('/v1/settings/model-profiles'));

  @override
  Future<Json> updateModelProfile(String name, Json update) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}',
          'PUT',
          update,
        ),
      );

  @override
  Future<Json> modelProfileLimits(String name) async {
    final result = await _json(
      '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/limits',
    );
    if (result.length != 4 ||
        result['instance_id'] is! String ||
        (result['instance_id'] as String).isEmpty ||
        result['revision'] is! int ||
        (result['revision'] as int) < 0 ||
        result['timeout'] is! int ||
        (result['timeout'] as int) < 1 ||
        (result['timeout'] as int) > 3600 ||
        result['max_tokens'] is! int ||
        (result['max_tokens'] as int) < 1 ||
        (result['max_tokens'] as int) > 1000000) {
      throw const FormatException('Invalid model limits');
    }
    return freezeJson(result);
  }

  @override
  Future<Json> saveModelProfileLimits(String name, Json update) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/limits',
          'PUT',
          update,
        ),
      );

  @override
  Future<List<Json>> modelProfileProviders() async {
    final data = await _json('/v1/settings/model-profile-providers');
    if (data.length != 1 ||
        data['providers'] is! List ||
        (data['providers'] as List).length > 128) {
      throw const FormatException('Invalid provider catalog');
    }
    final names = <String>{};
    final result = <Json>[];
    for (final item in data['providers'] as List) {
      if (item is! Map ||
          item.length != 2 ||
          item['name'] is! String ||
          !RegExp(r'^[a-z][a-z0-9_]{0,63}$').hasMatch(item['name'] as String) ||
          !names.add(item['name'] as String) ||
          item['credential_env'] is! String ||
          !RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,127}$')
              .hasMatch(item['credential_env'] as String)) {
        throw const FormatException('Invalid provider catalog');
      }
      result.add(freezeJson(Map<String, dynamic>.from(item)));
    }
    return List.unmodifiable(result);
  }

  @override
  Future<Json> createModelProfile(Json value) async => _validModelProfiles(
        await _json('/v1/settings/model-profiles', 'POST', value),
      );

  @override
  Future<Json> deleteModelProfile(String name, Json version) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}',
          'DELETE',
          version,
        ),
      );

  @override
  Future<Json> switchModelProvider(String name, Json update) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/provider',
          'PUT',
          update,
        ),
      );

  @override
  Future<Json> modelProfilePricing(String name) async {
    final data = await _json(
      '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/pricing',
    );
    if (data.length != 3 ||
        data['instance_id'] is! String ||
        (data['instance_id'] as String).isEmpty ||
        data['revision'] is! int ||
        (data['revision'] as int) < 0 ||
        !data.containsKey('pricing')) {
      throw const FormatException('Invalid pricing');
    }
    final pricing = data['pricing'];
    if (pricing != null &&
        (pricing is! Map ||
            pricing.length != 4 ||
            pricing['currency'] is! String ||
            (pricing['currency'] as String).length > 32 ||
            ['input', 'cached_input', 'output'].any(
              (key) =>
                  pricing[key] is! num ||
                  !(pricing[key] as num).isFinite ||
                  (pricing[key] as num) < 0,
            ))) {
      throw const FormatException('Invalid pricing');
    }
    return freezeJson(data);
  }

  @override
  Future<Json> saveModelProfilePricing(String name, Json update) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/pricing',
          'PUT',
          update,
        ),
      );

  @override
  Future<Json> modelCredentialReference(String name) async {
    final data = await _json(
      '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/credential-reference',
    );
    if (data.length != 4 ||
        data['instance_id'] is! String ||
        (data['instance_id'] as String).isEmpty ||
        data['revision'] is! int ||
        (data['revision'] as int) < 0 ||
        data['credential_env'] is! String ||
        (data['credential_env'] as String).length > 4096 ||
        data['default_credential_env'] is! String ||
        (data['default_credential_env'] as String).length > 128) {
      throw const FormatException('Invalid credential reference');
    }
    return freezeJson(data);
  }

  @override
  Future<Json> saveModelCredentialReference(
    String name,
    Json update,
  ) async =>
      _validModelProfiles(
        await _json(
          '/v1/settings/model-profiles/${Uri.encodeComponent(name)}/credential-reference',
          'PUT',
          update,
        ),
      );
  @override
  Future<void> deleteSession(String sid) async {
    await _json(_session(sid), 'DELETE');
  }

  @override
  void close() {
    if (_closed) return;
    _closed = true;
    for (final client in _monitoring.toList()) {
      client.close();
    }
    _monitoring.clear();
    for (final client in _streams.toList()) {
      client.close(force: true);
    }
    _streams.clear();
    _http.close(force: true);
  }
}

abstract interface class RememberedSshInventory {
  Future<Json> sshTarget();
}

class _OwnedMonitoringClient extends MonitoringClient
    implements RememberedSshInventory {
  _OwnedMonitoringClient(super.base, super.token, this._onClose, this._targets);
  final void Function() _onClose;
  final Future<Json> Function() _targets;
  @override
  Future<Json> sshTarget() => _targets();
  bool _notified = false;
  @override
  void close() {
    if (_notified) return;
    _notified = true;
    try {
      super.close();
    } finally {
      _onClose();
    }
  }
}

/// Explicitly fictional data for the standalone dashboard preview.
class UsagePreviewApi extends DemoApi implements UsageHistoryApi {
  @override
  Future<Json> usageHistory({
    int days = 30,
    String? provider,
    String? model,
    int limit = 50,
    int offset = 0,
  }) async {
    final now = DateTime.now().toUtc();
    final all = List<Json>.generate(62, (index) {
      final deepseek = index % 3 != 0;
      final prompt = 840 + (index * 137) % 4200;
      final cached = (index * 73) % prompt;
      final completion = 120 + (index * 41) % 850;
      return {
        'id': index + 1,
        'recorded_at':
            now.subtract(Duration(hours: index * 11)).toIso8601String(),
        'provider': deepseek ? 'deepseek' : 'openai',
        'model': deepseek ? 'deepseek-chat' : 'gpt-example',
        'participant': 'example',
        'prompt': prompt,
        'cached': cached,
        'completion': completion,
        'cost': (prompt + completion) * 0.000001,
        'currency': 'USD',
      };
    });
    final options = <Json>[
      {'provider': 'deepseek', 'model': 'deepseek-chat'},
      {'provider': 'openai', 'model': 'gpt-example'},
    ];
    final records = all
        .where(
          (row) =>
              (days == 0 ||
                  DateTime.parse(row['recorded_at'] as String).isAfter(
                    DateTime.utc(
                      now.year,
                      now.month,
                      now.day,
                    ).subtract(Duration(days: days - 1, microseconds: 1)),
                  )) &&
              (provider == null || row['provider'] == provider) &&
              (model == null || row['model'] == model),
        )
        .toList();
    Json aggregate(List<Json> rows) => {
          'requests': rows.length,
          'prompt': rows.fold<int>(0, (n, e) => n + (e['prompt'] as int)),
          'cached': rows.fold<int>(0, (n, e) => n + (e['cached'] as int)),
          'completion':
              rows.fold<int>(0, (n, e) => n + (e['completion'] as int)),
          'cost': rows.fold<double>(0, (n, e) => n + (e['cost'] as double)),
          'currency': rows.isEmpty ? null : 'USD',
        };
    final byDay = <String, List<Json>>{};
    final byModel = <String, List<Json>>{};
    for (final row in records) {
      final day = (row['recorded_at'] as String).substring(0, 10);
      byDay.putIfAbsent(day, () => []).add(row);
      byModel
          .putIfAbsent('${row['provider']}\u0000${row['model']}', () => [])
          .add(row);
    }
    final daily = byDay.entries
        .map((entry) => {'day': entry.key, ...aggregate(entry.value)})
        .toList()
      ..sort((a, b) => (a['day'] as String).compareTo(b['day'] as String));
    final groups = byModel.values
        .map(
          (rows) => {
            'provider': rows.first['provider'],
            'model': rows.first['model'],
            ...aggregate(rows),
          },
        )
        .toList();
    final byProvider = <String, List<Json>>{};
    for (final row in records) {
      byProvider.putIfAbsent(row['provider'] as String, () => []).add(row);
    }
    final providers = byProvider.entries
        .map((entry) => {'provider': entry.key, ...aggregate(entry.value)})
        .toList();
    return {
      'schema_version': 1,
      'summary': aggregate(records),
      'daily': daily,
      'groups': groups,
      'providers': providers,
      'requests': records.skip(offset).take(limit).toList(),
      'total': records.length,
      'limit': limit,
      'offset': offset,
      'options': options,
    };
  }
}

/// Presentation fixtures only: no models, tools or processes execute here.
class DemoApi implements OdessyApi, RuntimeSelectionApi {
  DemoApi({this.delay = const Duration(milliseconds: 1000)});
  final Duration delay;
  final _stream = StreamController<SessionEvent>.broadcast();
  final List<SessionEvent> _events = [];
  final List<ChatMessage> _messages = [];
  final List<Json> _pending = [];
  String _selected = 'auto';
  String? _active;
  bool _running = false, _closed = false;
  int _generation = 0;
  Json _settings = {
    'settings': {
      'enabled': false,
      'automatic': false,
      'max_consultations': 1,
      'max_context_chars': 8000,
      'max_rounds': 1,
      'default_participant': '',
      'rules': [],
    },
    'participants': <String, dynamic>{},
  };
  @override
  bool get isDemo => true;
  @override
  String get identity => 'Demo workstation';
  void _emit(String type, Json data) {
    if (_closed) return;
    final event = SessionEvent(_events.length + 1, type, data);
    _events.add(event);
    _stream.add(event);
  }

  @override
  Future<List<String>> profiles() async => ['auto', 'local', 'cloud-example'];
  @override
  Future<Session> createSession() => snapshot('demo');
  @override
  Future<Json> runtimeEngines() async => <String, dynamic>{
        'default': 'legacy',
        'engines': <String>['legacy'],
        'known': <String>['legacy', 'harness'],
      };
  @override
  Future<Session> createSessionOn({String? runtime}) => snapshot('demo');
  @override
  Future<Session> snapshot(String sid) async => Session(
        'demo',
        selectedProfile: _selected,
        activeProfile: _active,
        running: _running,
        messages: List.unmodifiable(_messages),
        pending: List.unmodifiable(_pending),
        events: List.unmodifiable(_events),
      );
  @override
  Stream<SessionEvent> events(String sid, int after) => _stream.stream;
  @override
  Future<void> send(String sid, String text) async {
    if (_running) throw const ApiFailure(409);
    _running = true;
    _active = _selected;
    final generation = ++_generation;
    _messages.add(ChatMessage('user', text, sentAt: DateTime.now().toUtc()));
    _emit('transcript', {'role': 'user', 'text': text});
    _emit('selection', {
      'profile': _active,
      'reason': 'Demo: pinned for this turn',
    });
    unawaited(
      Future<void>.delayed(delay, () {
        if (_closed || generation != _generation) return;
        if (text == '/approval' || text == '/question') {
          final approval = text == '/approval';
          final entry = <String, dynamic>{
            'id': 'demo-$generation',
            'kind': approval ? 'approval' : 'question',
            'prompt':
                'Odessy requests permission to run the exact command below.',
            'question': 'Which repository should I inspect?',
            'tool': 'terminal.run',
            'arguments': {'command': 'git status --short'},
            'host': 'Demo workstation',
            'risk': 'medium',
            'allowed_channels': ['authenticated_ui'],
            'choices': ['Odessy', 'Other'],
            'allow_free_text': true,
            'expires_at': DateTime.now().millisecondsSinceEpoch / 1000 + 120,
          };
          _pending.add(entry);
          _emit(approval ? 'approval_required' : 'question_required', entry);
        } else {
          _finish(
            'This is a demonstration response. No model or tool ran. Connect a local Odessy service for a real conversation.',
          );
        }
      }),
    );
  }

  void _finish(String text) {
    _messages.add(
      ChatMessage('assistant', text, sentAt: DateTime.now().toUtc()),
    );
    _emit('transcript', {'role': 'assistant', 'text': text});
    _running = false;
    _active = null;
    _emit('result', {});
  }

  @override
  Future<void> select(String sid, String profile) async {
    _selected = profile;
    _emit('selection', {'profile': profile, 'reason': 'Applies to next turn'});
  }

  @override
  Future<void> stop(String sid) async {
    _generation++;
    _pending.clear();
    _running = false;
    _active = null;
    _emit('stopped', {});
  }

  void _resolve(String id) {
    if (!_pending.any((e) => e['id'] == id)) throw const ApiFailure(409);
    _pending.removeWhere((e) => e['id'] == id);
  }

  @override
  Future<void> approve(String sid, String id, bool approved) async {
    _resolve(id);
    _emit('approval_answered', {'id': id});
    _finish(
      'Demo action ${approved ? 'approved' : 'denied'}. Nothing was executed.',
    );
  }

  @override
  Future<void> answer(String sid, String id, String answer) async {
    _resolve(id);
    _emit('question_answered', {'id': id});
    _finish('Demo answer received: $answer');
  }

  @override
  Future<Json> settings() async => jsonDecode(jsonEncode(_settings)) as Json;
  @override
  Future<Json> saveSettings(Json value) async {
    final count = (value['settings'] as Map)['max_consultations'];
    if (count is! int || count < 0 || count > 32) throw const ApiFailure(400);
    _settings = jsonDecode(jsonEncode(value)) as Json;
    return settings();
  }

  @override
  Future<void> deleteSession(String sid) => stop(sid);
  @override
  void close() {
    _closed = true;
    _generation++;
    unawaited(_stream.close());
  }
}
