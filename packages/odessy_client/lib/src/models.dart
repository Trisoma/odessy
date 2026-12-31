import 'device_jobs.dart';

typedef Json = Map<String, dynamic>;

class ChatMessage {
  const ChatMessage(this.role, this.text,
      {this.sentAt,
      this.turnId,
      this.eventId,
      this.backgroundJobId,
      this.backgroundJobState});
  final String role, text;
  final DateTime? sentAt;
  final String? turnId;
  final String? backgroundJobId, backgroundJobState;
  final int? eventId;
}

class Session {
  Session(
    this.id, {
    this.conversationId,
    this.sshCommandTarget,
    List<Json>? sshCommandTargets,
    List<ChatDevice> chatDevices = const [],
    this.reportsSshCommandTarget = false,
    this.selectedProfile = 'auto',
    this.activeProfile,
    this.running = false,
    this.contextCompactionEnabled = false,
    List<String>? availableProfiles,
    this.engine,
    List<ChatMessage> messages = const [],
    List<Json> pending = const [],
    List<SessionEvent> events = const [],
  })  : chatDevices = List.unmodifiable(chatDevices),
        sshCommandTargets = sshCommandTargets == null
            ? null
            : List.unmodifiable(sshCommandTargets.map(freezeJson)),
        availableProfiles = availableProfiles == null
            ? null
            : List.unmodifiable(availableProfiles),
        messages = List.unmodifiable(messages),
        pending = List.unmodifiable(pending.map(freezeJson)),
        events = List.unmodifiable(events);
  final String id, selectedProfile;
  final String? conversationId;
  final Json? sshCommandTarget;
  final List<Json>? sshCommandTargets;
  final List<ChatDevice> chatDevices;
  final bool reportsSshCommandTarget;
  final String? activeProfile;
  final bool running, contextCompactionEnabled;

  /// Null means an older service did not provide session-scoped profiles.
  final List<String>? availableProfiles;

  /// Which backend runs this session and what it can actually do. Null for an older
  /// service; diagnostics only — a conversation must render without it.
  final EngineInfo? engine;
  final List<ChatMessage> messages;
  final List<Json> pending;
  final List<SessionEvent> events;
  factory Session.fromJson(Json json) {
    final messages = <ChatMessage>[];
    final recorded = json['recorded_transcript'];
    if (recorded is List) {
      for (final row in recorded) {
        if (row is Map &&
            row['role'] is String &&
            row['text'] is String &&
            row['created_at'] is String &&
            row['turn_id'] is String) {
          messages.add(ChatMessage(row['role'], row['text'],
              sentAt: DateTime.tryParse(row['created_at']),
              turnId: row['turn_id'],
              backgroundJobId: row['job_id'] is String ? row['job_id'] : null,
              backgroundJobState:
                  row['state'] is String ? row['state'] : null));
        }
      }
    }
    for (final turn
        in (recorded is List ? const [] : json['history'] as List? ?? [])) {
      if (turn is Map) {
        if (turn['user'] is String)
          messages.add(ChatMessage('user', turn['user']));
        if (turn['assistant'] is String)
          messages.add(ChatMessage('assistant', turn['assistant']));
      }
    }
    final events = (json['events'] as List? ?? [])
        .map((e) => SessionEvent.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    // Events include the in-flight user message that isn't in bounded memory yet.
    final transcripts = events.where((e) => e.type == 'transcript').toList();
    ChatMessage fromEvent(SessionEvent event) =>
        ChatMessage(event.data['role'] as String, event.data['text'] as String,
            eventId: event.id,
            sentAt: event.occurredAt,
            turnId: event.data['turn_id'] as String?);
    if (recorded is! List && messages.isEmpty) {
      messages.addAll(transcripts.map(fromEvent));
    } else if (recorded is! List &&
        json['running'] == true &&
        transcripts.isNotEmpty &&
        transcripts.last.data['role'] == 'user') {
      messages.add(fromEvent(transcripts.last));
    }
    // Match backwards: history and event windows can have different bounds, and
    // repeated prompts must retain the most recent matching occurrence.
    var eventIndex = transcripts.length - 1;
    for (var i = messages.length - 1; i >= 0; i--) {
      final message = messages[i];

      for (var j = eventIndex; j >= 0; j--) {
        final event = transcripts[j];
        final eventTurn = event.data['turn_id'];
        if (event.data['role'] == message.role &&
            (eventTurn != null && message.turnId != null
                ? eventTurn == message.turnId
                : (event.data['text'] as String).trim() ==
                    message.text.trim())) {
          messages[i] = ChatMessage(message.role, message.text,
              sentAt: message.sentAt ?? event.occurredAt,
              turnId: message.turnId ?? eventTurn as String?,
              eventId: event.id);
          eventIndex = j - 1;
          break;
        }
      }
    }
    final targets = json['ssh_command_targets'];
    if (targets != null &&
        (targets is! List ||
            targets.any(
              (v) =>
                  v is! Map<String, dynamic> ||
                  v['target'] is! String ||
                  v['connection_id'] is! String ||
                  v['execution'] is! bool,
            ))) {
      throw const FormatException('Invalid SSH device list');
    }
    return Session(
      json['id'] as String,
      conversationId: json['conversation_id'] as String?,
      chatDevices: (json['chat_devices'] as List? ?? const [])
          .map((v) => ChatDevice.fromJson(Map<String, dynamic>.from(v as Map)))
          .toList(),
      reportsSshCommandTarget: json.containsKey('ssh_command_target'),
      sshCommandTargets: targets == null
          ? null
          : (targets as List)
              .map((v) => Map<String, dynamic>.from(v as Map))
              .toList(),
      sshCommandTarget: json['ssh_command_target'] is Map
          ? freezeJson(
              Map<String, dynamic>.from(json['ssh_command_target'] as Map),
            )
          : null,
      selectedProfile: json['selected_profile'] as String,
      activeProfile: json['active_profile'] as String?,
      running: json['running'] == true,
      contextCompactionEnabled: json['context_compaction_enabled'] == true,
      availableProfiles: json['available_profiles'] == null
          ? null
          : List<String>.from(json['available_profiles'] as List),
      messages: List.unmodifiable(messages),
      events: List.unmodifiable(events),
      engine: json['engine'] is Map
          ? EngineInfo.fromJson(
              Map<String, dynamic>.from(json['engine'] as Map),
            )
          : null,
      pending: List<Json>.unmodifiable([
        ...(json['pending_approvals'] as List? ?? []).map(
          (e) => Map<String, dynamic>.from(e),
        ),
        ...(json['pending_questions'] as List? ?? []).map(
          (e) => Map<String, dynamic>.from(e),
        ),
      ]),
    );
  }
}

class SessionEvent {
  SessionEvent(this.id, this.type, Json data, {this.occurredAt})
      : data = freezeJson(data);
  final DateTime? occurredAt;
  final int id;
  final String type;
  final Json data;
  factory SessionEvent.fromJson(Json value) => SessionEvent(
        value['id'] as int,
        value['type'] as String,
        Map<String, dynamic>.from(value['data'] as Map? ?? {}),
        occurredAt: _eventTime(value['time']),
      );
}

/// Which backend runs a session, and what it can actually do (prompt 12).
///
/// Diagnostics only: `source` says whether the engine was the installation's default or
/// an explicit choice, and `capabilities` is the engine's own report for this session —
/// not a promise. An older service sends no `engine` block at all.
class EngineInfo {
  EngineInfo({
    required this.name,
    this.source = '',
    Map<String, dynamic>? identity,
    Map<String, dynamic>? capabilities,
  })  : identity = Map.unmodifiable(identity ?? const {}),
        capabilities = Map.unmodifiable(capabilities ?? const {});
  final String name;
  final String source;
  final Map<String, dynamic> identity;
  final Map<String, dynamic> capabilities;

  factory EngineInfo.fromJson(Json json) => EngineInfo(
        name: json['name'] as String? ?? '',
        source: json['source'] as String? ?? '',
        identity: json['identity'] is Map
            ? Map<String, dynamic>.from(json['identity'] as Map)
            : null,
        capabilities: json['capabilities'] is Map
            ? Map<String, dynamic>.from(json['capabilities'] as Map)
            : null,
      );

  /// Capability names this engine reports as unavailable, in stable order.
  List<String> get unsupported => capabilities.entries
      .where((entry) => entry.value is bool && entry.value == false)
      .map((entry) => entry.key)
      .toList(growable: false);

  bool supports(String capability) => capabilities[capability] == true;
}

Json freezeJson(Json value) => Map<String, dynamic>.unmodifiable(
      value.map((key, value) => MapEntry(key, _freeze(value))),
    );
dynamic _freeze(dynamic value) => value is Map
    ? freezeJson(Map<String, dynamic>.from(value))
    : value is List
        ? List<dynamic>.unmodifiable(value.map(_freeze))
        : value;

class Profile {
  Profile(this.name, Json metadata) : metadata = freezeJson(metadata);
  final String name;
  final Json metadata;
  String? get model => metadata['model'] as String?;
  String? get provider => metadata['provider'] as String?;
}

/// Optional capability leaves existing OdessyApi implementations compatible.
abstract interface class ProfileMetadataApi {
  Future<List<Profile>> profileMetadata();
}

/// Full snapshots are authoritative; stale versions cannot replace newer state.
Session reduceSessionSnapshot(Session? current, Session incoming) {
  if (current != null && current.id != incoming.id) {
    throw StateError('Session identity changed');
  }
  int version(Session s) => s.events.fold(0, (n, e) => e.id > n ? e.id : n);
  if (current != null && version(incoming) < version(current)) return current;
  final seen = <int>{};
  final events = incoming.events.where((e) => seen.add(e.id)).toList()
    ..sort((a, b) => a.id.compareTo(b.id));
  return Session(
    incoming.id,
    conversationId: incoming.conversationId,
    chatDevices: incoming.chatDevices,
    reportsSshCommandTarget: incoming.reportsSshCommandTarget,
    sshCommandTarget: incoming.sshCommandTarget,
    sshCommandTargets: incoming.sshCommandTargets,
    selectedProfile: incoming.selectedProfile,
    activeProfile: incoming.activeProfile,
    running: incoming.running,
    contextCompactionEnabled: incoming.contextCompactionEnabled,
    availableProfiles: incoming.availableProfiles,
    messages: incoming.messages,
    pending: incoming.pending,
    engine: incoming.engine,
    events: events,
  );
}

// The service uses Unix seconds. Missing or malformed legacy metadata must not
// turn into a fabricated current time or prevent the message from rendering.
DateTime? _eventTime(Object? value) {
  if (value is! num || !value.isFinite || value <= 0 || value > 253402300799)
    return null;
  return DateTime.fromMillisecondsSinceEpoch(
    (value * 1000).round(),
    isUtc: true,
  );
}
