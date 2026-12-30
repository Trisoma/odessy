import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/controllers/voice_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';

import 'conversation_presentation_test.dart' show mountConversation;

const jobId = '11111111111111111111111111111111';
const mutedJob = '22222222222222222222222222222222';
const leftJob = '33333333333333333333333333333333';
const foreignJob = '44444444444444444444444444444444';

class _Api extends DemoApi
    implements DesktopVoiceApi, BackgroundResultVoiceApi {
  final streams = <String, StreamController<SessionEvent>>{};
  final cursors = <String, List<SessionEvent>>{};
  final requests = <(String, String)>[];
  final rows = <String, Map<String, Json>>{};
  bool output = true;
  String audio = 'idle';

  VoiceSnapshot get voice => VoiceSnapshot.fromJson({
        'supported': true,
        'state': audio,
        'output_active': output,
      });

  @override
  Future<Session> createSession() => snapshot('alpha');

  @override
  Future<Session> snapshot(String sid) async => Session.fromJson({
        'id': sid,
        'conversation_id': 'chat-$sid',
        'selected_profile': 'auto',
        'recorded_transcript': rows[sid]?.values.toList() ?? [],
        'events': (cursors[sid] ?? [])
            .map((e) => {'id': e.id, 'type': e.type, 'data': e.data})
            .toList(),
      });

  @override
  Stream<SessionEvent> events(String sid, int after) =>
      streams.putIfAbsent(sid, StreamController<SessionEvent>.broadcast).stream;

  @override
  Future<VoiceSnapshot> voiceState(String sid) async => voice;

  @override
  Future<VoiceSnapshot> voiceCommand(String sid, String action,
          {String? captureId, String? interactionId}) async =>
      voice;

  @override
  Future<BackgroundSpeechDisposition> announceBackgroundResult(
      String session, String job) async {
    requests.add((session, job));
    return BackgroundSpeechDisposition.attempted;
  }

  void update(String sid, String id, String state,
      {String? origin, String result = '', bool publish = true}) {
    if (origin == null) {
      (rows[sid] ??= {})[id] = {
        'role': 'background_result',
        'job_id': id,
        'state': state,
        'text': result,
        'turn_id': 'turn',
        'created_at': '2026-12-13T10:00:00Z',
      };
    }
    emit(
        sid,
        'job',
        {
          'type': 'collaboration.job',
          'background': true,
          'job_id': id,
          'state': state,
          'origin': {
            'session_id': origin ?? sid,
            'conversation_id': 'chat-${origin ?? sid}',
          },
        },
        publish: publish);
  }

  void emit(String sid, String type, Json data, {bool publish = true}) {
    final history = cursors.putIfAbsent(sid, () => []);
    final event = SessionEvent(history.length + 1, type, data);
    history.add(event);
    if (publish) streams[sid]?.add(event);
  }

  void idle(String sid, {required bool enabled}) {
    audio = 'idle';
    output = enabled;
    emit(sid, 'voice_state', voiceData);
  }

  Json get voiceData => {
        'supported': true,
        'state': audio,
        'output_active': output,
      };

  @override
  Future<void> deleteSession(String sid) async {}

  @override
  void close() {
    for (final stream in streams.values) {
      unawaited(stream.close());
    }
    super.close();
  }
}

void main() {
  testWidgets('progress updates one card and result waits for idle speech',
      (tester) async {
    final api = _Api()..audio = 'speaking';
    final session = DesktopSession(api);
    await session.start();
    final voice = VoiceController(session);
    await mountConversation(tester, session,
        body: ConversationPage(controller: session, voice: voice));
    await voice.refresh();
    api.update('alpha', jobId, 'running');
    await session.refresh();
    await tester.pump();
    expect(find.text('Background task · Running'), findsOneWidget);
    api.update('alpha', jobId, 'completed', result: 'Parser test failed.');
    await session.refresh();
    await tester.pump();
    expect(find.text('Background task · Running'), findsNothing);
    expect(find.text('Background task · Completed'), findsOneWidget);
    expect(find.text('Parser test failed.'), findsOneWidget);
    expect(api.requests, isEmpty);
    api.idle('alpha', enabled: true);
    await session.refresh();
    await tester.pump();
    expect(api.requests, [('alpha', jobId)]);
    api.update('alpha', jobId, 'completed', result: 'Parser test failed.');
    await session.refresh();
    await tester.pump();
    expect(api.requests, [('alpha', jobId)]);
    await tester.pumpWidget(const SizedBox.shrink());
    voice.dispose();
    session.dispose();
  });

  testWidgets('muted, inactive, historical and foreign results do not speak',
      (tester) async {
    final api = _Api()..output = false;
    api.update('beta', jobId, 'completed', publish: false, result: 'Earlier');
    final session = DesktopSession(api);
    await session.start();
    final voice = VoiceController(session)..setChatVisible(true);
    await voice.refresh();
    api.update('alpha', mutedJob, 'completed');
    await tester.pump();
    api.idle('alpha', enabled: true);
    await session.refresh();
    await tester.pump();
    api.update('alpha', mutedJob, 'completed');
    await tester.pump();
    expect(api.requests, isEmpty);
    api.audio = 'speaking';
    api.emit('alpha', 'voice_state', api.voiceData);
    api.update('alpha', leftJob, 'completed');
    await tester.pump();
    expect(await tester.runAsync(() => session.resumeSession('beta')), isTrue);
    await voice.refresh();
    expect(session.session!.messages.single.text, 'Earlier');
    api.idle('beta', enabled: true);
    api.update('beta', foreignJob, 'completed', origin: 'alpha');
    await tester.pump();
    expect(api.requests, isEmpty);
    expect(await tester.runAsync(() => session.resumeSession('alpha')), isTrue);
    await voice.refresh();
    api.idle('alpha', enabled: true);
    await session.refresh();
    await tester.pump();
    expect(session.session!.messages.map((m) => m.backgroundJobId),
        containsAll([leftJob, mutedJob]));
    expect(api.requests, isEmpty);
    voice.dispose();
    session.dispose();
  });
}
