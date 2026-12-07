import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/material.dart';
import 'package:odessy_desktop/features/conversation/presentation/interaction_card.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/controllers/voice_controller.dart';
import 'conversation_presentation_test.dart'
    show ConversationFixtureApi, interactionFixture;

class ApprovalAudioApi extends ConversationFixtureApi
    implements DesktopVoiceApi {
  final actions = <String>[];
  bool modern = true;
  bool wake = false;
  @override
  Future<VoiceSnapshot> voiceState(String sid) async => VoiceSnapshot.fromJson({
        'supported': true,
        'state': wake ? 'listening' : 'idle',
        'mode': wake ? 'wake' : 'push_to_talk',
        'approval_voice_supported': modern,
        'output_active': true
      });
  @override
  Future<VoiceSnapshot> voiceCommand(String sid, String action,
      {String? captureId, String? interactionId}) async {
    actions.add(action);
    expect(interactionId, 'request-1');
    return voiceState(sid);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
      'new approval speaks once; refresh, ordinary dictation and reopening cannot answer',
      () async {
    final api = ApprovalAudioApi();
    final c = DesktopSession(api);
    await c.start();
    final v = VoiceController(c);
    await v.refresh();
    api.pending = [
      interactionFixture(channels: ['voice', 'authenticated_ui'])
    ];
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(api.actions, ['speak_approval']);
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    await v.command('start_capture');
    expect(api.actions, ['speak_approval']);
    expect(api.approvals, 0);
    v.dispose();
    final reopened = VoiceController(c);
    await reopened.refresh();
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(api.actions, ['speak_approval']);
    reopened.dispose();
    await c.shutdown();
    c.dispose();
  });
  test('older service leaves approval voice disabled', () async {
    final api = ApprovalAudioApi()..modern = false;
    final c = DesktopSession(api);
    await c.start();
    final v = VoiceController(c);
    await v.refresh();
    api.pending = [
      interactionFixture(channels: ['voice', 'authenticated_ui'])
    ];
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(v.approvalVoiceAvailable, isFalse);
    expect(api.actions, isEmpty);
    v.dispose();
    await c.shutdown();
    c.dispose();
  });
  test(
      'wake approval listens automatically without a second prompt or microphone command',
      () async {
    final api = ApprovalAudioApi()..wake = true;
    final c = DesktopSession(api);
    await c.start();
    final v = VoiceController(c);
    await v.refresh();
    api.pending = [
      interactionFixture(channels: ['voice', 'authenticated_ui'])
    ];
    api.activity = [
      SessionEvent(1, 'voice_approval', {'interaction_id': 'request-1'})
    ];
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(v.approvalVoiceAvailable, isTrue);
    expect(v.approvalId, 'request-1');
    expect(api.actions, isEmpty);
    api.activity = [
      ...api.activity,
      SessionEvent(2, 'voice_transcript',
          {'interaction_id': 'other', 'text': 'Allow once'}),
      SessionEvent(
          3, 'voice_transcript', {'interaction_id': 'request-1', 'text': 'yes'})
    ];
    await c.refresh();
    expect(v.approvalHeard, 'yes');
    expect(v.transcript, isNull);
    expect(api.approvals, 0);
    await v.approvalCommand(api.pending.single, 'start_capture');
    expect(api.actions, isEmpty);
    v.dispose();
    await c.shutdown();
    c.dispose();
  });
  testWidgets(
      'wake approval shows automatic listening instead of a microphone button',
      (tester) async {
    final api = ApprovalAudioApi()..wake = true;
    final c = DesktopSession(api);
    await tester.runAsync(c.start);
    final v = VoiceController(c);
    await tester.runAsync(v.refresh);
    api.pending = [
      interactionFixture(channels: ['voice', 'authenticated_ui'])
    ];
    api.activity = [
      SessionEvent(1, 'voice_state', {
        'supported': true,
        'approval_voice_supported': true,
        'mode': 'wake',
        'state': 'recording'
      }),
      SessionEvent(2, 'voice_approval', {'interaction_id': 'request-1'})
    ];
    await tester.runAsync(c.refresh);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: InteractionCard(
                entry: c.session!.pending.single, controller: c, voice: v))));
    expect(
        find.text('Listening. Say “Allow once” or “Reject”.'), findsOneWidget);
    expect(find.text('Answer by voice'), findsNothing);
    expect(find.text('Allow once'), findsOneWidget);
    expect(find.text('Reject'), findsOneWidget);
    expect(api.actions, isEmpty);
    await tester.pumpWidget(const SizedBox());
    v.dispose();
    await tester.runAsync(c.shutdown);
    c.dispose();
  });
  test('manual approval transcripts stay out of ordinary dictation', () async {
    final api = ApprovalAudioApi();
    final c = DesktopSession(api);
    await c.start();
    final v = VoiceController(c);
    await v.refresh();
    api.pending = [
      interactionFixture(channels: ['voice', 'authenticated_ui'])
    ];
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    api.activity = [
      SessionEvent(1, 'voice_transcript', {
        'text': 'Allow once',
        'capture_id': 'old',
        'interaction_id': 'request-1'
      })
    ];
    await c.refresh();
    expect(v.transcript, isNull);
    expect(api.approvals, 0);
    v.dispose();
    await c.shutdown();
    c.dispose();
  });
  test('stronger-channel approval never schedules speech', () async {
    final api = ApprovalAudioApi();
    final c = DesktopSession(api);
    await c.start();
    final v = VoiceController(c);
    await v.refresh();
    api.pending = [interactionFixture()];
    await c.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(api.actions, isEmpty);
    v.dispose();
    await c.shutdown();
    c.dispose();
  });
}
