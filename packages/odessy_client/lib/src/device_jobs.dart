import 'dart:convert';
import 'dart:typed_data';

/// Read-only access to jobs admitted by the service's exact-target approval.
abstract interface class DeviceJobsApi {
  Future<List<DeviceJob>> deviceJobs(String sessionId);
  Future<DeviceJob> deviceJob(String sessionId, String jobId);
  Future<Uint8List> deviceArtifact(DeviceJob job);
}

abstract interface class ConversationDeviceJobsApi {
  Future<List<DeviceJob>> conversationDeviceJobs(String conversationId);
  Future<Uint8List> conversationDeviceArtifact(
      String conversationId, DeviceJob job);
}

String devicePathId(String value) {
  if (value.isEmpty ||
      value.length > 200 ||
      !RegExp(r'^[a-zA-Z0-9_-]+$').hasMatch(value)) {
    throw const FormatException('Invalid device resource identity');
  }
  return Uri.encodeComponent(value);
}

class DeviceArtifact {
  const DeviceArtifact(this.id, this.jobId, this.byteSize);
  final String id, jobId;
  final int byteSize;
  factory DeviceArtifact.fromJson(Map<String, dynamic> json) {
    final id = json['artifact_id'],
        job = json['job_id'],
        size = json['byte_size'];
    if (id is! String ||
        job is! String ||
        size is! int ||
        size < 8 ||
        size > 256 * 1024 ||
        json['media_type'] != 'image/png') {
      throw const FormatException('Invalid PNG reference');
    }
    devicePathId(id);
    devicePathId(job);
    return DeviceArtifact(id, job, size);
  }
}

class DeviceJob {
  const DeviceJob({
    required this.id,
    required this.sessionId,
    required this.deviceId,
    required this.alias,
    required this.operation,
    required this.state,
    required this.generation,
    required this.dispatched,
    required this.cancelRequested,
    this.reason,
    this.conversationId,
    this.turnId,
    this.result,
    this.artifact,
  });
  final String id, sessionId, deviceId, alias, operation, state;
  final int generation;
  final bool dispatched, cancelRequested;
  final String? reason, conversationId, turnId;
  final Map<String, dynamic>? result;
  final DeviceArtifact? artifact;
  factory DeviceJob.fromJson(Map<String, dynamic> json) {
    String text(String key) {
      final value = json[key];
      if (value is! String || value.isEmpty || value.length > 1024) {
        throw const FormatException('Invalid device job metadata');
      }
      return value;
    }

    final id = text('id'), sid = text('session_id');
    devicePathId(id);
    devicePathId(sid);
    final state = text('state');
    final generation = json['generation'];
    final result = json['result'], reason = json['reason'];
    final conversationId = json['conversation_id'];
    if (conversationId != null) {
      if (conversationId is! String) {
        throw const FormatException('Invalid conversation identity');
      }
      devicePathId(conversationId);
    }
    final turnId = json['turn_id'];
    if (turnId != null &&
        (conversationId == null ||
            turnId is! String ||
            !RegExp(r'^[0-9a-f]{32}$').hasMatch(turnId))) {
      throw const FormatException('Invalid device job turn identity');
    }
    if (!const [
          'queued',
          'running',
          'completed',
          'failed',
          'cancelled',
          'unconfirmed',
        ].contains(state) ||
        generation is! int ||
        generation < 0 ||
        json['dispatched'] is! bool ||
        json['cancel_requested'] is! bool ||
        (reason != null && (reason is! String || reason.length > 8192)) ||
        (result != null &&
            (result is! Map<String, dynamic> ||
                utf8.encode(jsonEncode(result)).length > 32 * 1024))) {
      throw const FormatException('Invalid device job state');
    }
    final reference = json['artifact'];
    if (reference != null && reference is! Map<String, dynamic>) {
      throw const FormatException('Invalid image reference');
    }
    final artifact = reference == null
        ? null
        : DeviceArtifact.fromJson(reference as Map<String, dynamic>);
    if (artifact != null && (artifact.jobId != id || state != 'completed')) {
      throw const FormatException('Artifact does not match a completed job');
    }
    return DeviceJob(
      id: id,
      sessionId: sid,
      deviceId: text('device_id'),
      alias: text('alias'),
      operation: text('operation'),
      state: state,
      generation: generation,
      dispatched: json['dispatched'] as bool,
      cancelRequested: json['cancel_requested'] as bool,
      reason: reason as String?,
      conversationId: conversationId as String?,
      turnId: turnId as String?,
      result: result == null
          ? null
          : Map.unmodifiable(result as Map<String, dynamic>),
      artifact: artifact,
    );
  }
  String get stateLabel => state[0].toUpperCase() + state.substring(1);
}

class ChatDevice {
  const ChatDevice(
      {required this.id,
      required this.name,
      required this.connected,
      required this.kind,
      required this.simulated});
  final String id, name, kind;
  final bool connected, simulated;
  factory ChatDevice.fromJson(Map<String, dynamic> value) {
    if (value['id'] is! String ||
        (value['id'] as String).isEmpty ||
        (value['id'] as String).length > 200 ||
        value['name'] is! String ||
        (value['name'] as String).isEmpty ||
        (value['name'] as String).length > 200 ||
        value['connected'] is! bool ||
        value['simulated'] is! bool ||
        !const ['local', 'device', 'ssh'].contains(value['kind'])) {
      throw const FormatException('Invalid chat device');
    }
    return ChatDevice(
        id: value['id'] as String,
        name: value['name'] as String,
        connected: value['connected'] as bool,
        kind: value['kind'] as String,
        simulated: value['simulated'] as bool);
  }
}
