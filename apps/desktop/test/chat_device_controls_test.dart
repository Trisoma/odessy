import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';
import 'package:odessy_desktop/features/conversation/controllers/device_results_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/chat_device_status.dart';
import 'package:odessy_desktop/features/conversation/presentation/composer_context_bar.dart';
import 'package:odessy_desktop/features/history/controllers/basics_controller.dart';
import 'package:odessy_desktop/features/history/presentation/saved_chat.dart';

DeviceJob recordedJob(String sid, {String? cid, String state = 'completed'}) =>
    DeviceJob.fromJson({
      'id': 'job-a',
      'session_id': sid,
      'conversation_id': cid,
      'device_id': 'sim-atlas-001',
      'alias': 'atlas',
      'operation': 'device.status',
      'generation': 1,
      'dispatched': true,
      'cancel_requested': false,
      'state': state,
    });

final photoBytes = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jL1sAAAAASUVORK5CYII=');

DeviceJob photoJob(String sid, {String? cid, String? turnId}) =>
    DeviceJob.fromJson({
      'id': 'job-a',
      'session_id': sid,
      'conversation_id': cid,
      'turn_id': turnId,
      'device_id': 'camera-id',
      'alias': 'camera',
      'operation': 'device.image',
      'generation': 1,
      'dispatched': true,
      'cancel_requested': false,
      'state': 'completed',
      'artifact': {
        'artifact_id': 'image-a',
        'job_id': 'job-a',
        'byte_size': photoBytes.length,
        'media_type': 'image/png',
      },
    });

class ResultsApi extends DemoApi implements DeviceJobsApi {
  final requests = <String>[];
  final pending = <Completer<List<DeviceJob>>>[];
  @override
  Future<List<DeviceJob>> deviceJobs(String sid) {
    requests.add(sid);
    final c = Completer<List<DeviceJob>>();
    pending.add(c);
    return c.future;
  }

  @override
  Future<DeviceJob> deviceJob(String sid, String id) async => recordedJob(sid);
  @override
  Future<Uint8List> deviceArtifact(DeviceJob job) async => photoBytes;
}

class SavedResultsApi extends ResultsApi implements ConversationDeviceJobsApi {
  final artifact = Completer<Uint8List>();
  @override
  Future<List<DeviceJob>> conversationDeviceJobs(String conversationId) =>
      deviceJobs(conversationId);
  @override
  Future<Uint8List> conversationDeviceArtifact(
          String conversationId, DeviceJob job) =>
      artifact.future;
}

void main() {
  for (final readOnly in [false, true]) {
    testWidgets(
        'a saved photo stays with its capture after reopening ($readOnly)',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1000));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final api = SavedResultsApi();
      const cid = 'cccccccccccccccccccccccccccccccc',
          capture = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
      const followup = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
      const time = '2026-12-10T00:00:00Z';
      final transcript = [
        ('user', 'Take a photo.', capture),
        ('assistant', 'Saved.', capture),
        ('user', 'What is in it?', followup),
        ('assistant', 'A desk.', followup),
      ];
      final controller = DesktopSession(api)
        ..connected = true
        ..session = Session.fromJson({
          'id': 'resumed-a',
          'conversation_id': cid,
          'selected_profile': 'auto',
          'recorded_transcript': [
            for (final (role, text, turn) in transcript)
              {'role': role, 'text': text, 'turn_id': turn, 'created_at': time},
          ],
        });
      final basics = BasicsController(controller)
        ..selected = SavedConversation.fromJson({
          'version': 1,
          'id': cid,
          'project_id': 'dddddddddddddddddddddddddddddddd',
          'engine': 'legacy',
          'profile': 'auto',
          'title': 'Camera chat',
          'pinned': false,
          'archived': false,
          'revision': 4,
          'created_at': time,
          'updated_at': time,
          'continuation': 'continuable',
        })
        ..events = [
          for (final (index, (role, text, turn)) in transcript.indexed)
            SavedEvent.fromJson({
              'sequence': index + 1,
              'event_id': '$turn:$role',
              'kind': role,
              'created_at': time,
              'payload': {'text': text},
            }),
        ];
      addTearDown(controller.dispose);
      addTearDown(basics.dispose);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: readOnly
                  ? SavedChatView(controller: basics, onManage: () {})
                  : ConversationPage(controller: controller))));
      api.pending.single
          .complete([photoJob('old-a', cid: cid, turnId: capture)]);
      await tester.pumpAndSettle();
      final image = find.byKey(const ValueKey('device-image-job-a'));
      expect(image, findsNothing);
      api.artifact.complete(photoBytes);
      await tester.pumpAndSettle();
      expect(image, findsOneWidget);
      expect(tester.getTopLeft(find.text('Take a photo.')).dy,
          lessThan(tester.getTopLeft(image).dy));
      expect(tester.getTopLeft(image).dy,
          lessThan(tester.getTopLeft(find.text('What is in it?')).dy));
      expect(api.requests, [cid]);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('a photo stays by its original prompt as later turns arrive',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final api = ResultsApi();
    final controller = DesktopSession(api)..connected = true;
    addTearDown(controller.dispose);
    const photoPrompt = 'Take a photo with camera.';
    const laterPrompt = 'Can camera nod?';
    Session snapshot({bool later = false}) => Session.fromJson({
          'id': 'a',
          'selected_profile': 'auto',
          'running': !later,
          'history': [
            if (later) ...[
              {'user': photoPrompt, 'assistant': 'Photo saved.'},
              {'user': laterPrompt, 'assistant': 'Yes.'},
            ],
          ],
          'events': [
            {
              'id': 1,
              'type': 'transcript',
              'time': 1,
              'data': {'role': 'user', 'text': photoPrompt},
            },
            {
              'id': 2,
              'type': 'progress',
              'data': {'device_job_id': 'job-a'},
            },
            if (later) ...[
              {
                'id': 3,
                'type': 'transcript',
                'time': 2,
                'data': {'role': 'assistant', 'text': 'Photo saved.\n'},
              },
              {
                'id': 4,
                'type': 'transcript',
                'time': 3,
                'data': {'role': 'user', 'text': laterPrompt},
              },
              {
                'id': 5,
                'type': 'transcript',
                'time': 4,
                'data': {'role': 'assistant', 'text': 'Yes.'},
              },
            ]
          ],
        });
    Widget page() => MaterialApp(
        home: Scaffold(body: ConversationPage(controller: controller)));
    controller.session = snapshot();
    await tester.pumpWidget(page());
    api.pending.single.complete([photoJob('a')]);
    await tester.pump();
    await tester.pump();
    final image = find.byKey(const ValueKey('device-image-job-a'));
    expect(image, findsOneWidget);
    expect(tester.getTopLeft(find.text(photoPrompt)).dy,
        lessThan(tester.getTopLeft(image).dy));

    controller.session = snapshot(later: true);
    await tester.pumpWidget(page());
    await tester.pumpAndSettle();
    expect(image, findsOneWidget);
    expect(tester.getTopLeft(image).dy,
        lessThan(tester.getTopLeft(find.text(laterPrompt)).dy));
    await tester.pumpWidget(const SizedBox.shrink());
  });
  for (final brightness in Brightness.values) {
    testWidgets(
        'device count is read-only and workspace stays keyboard accessible in $brightness',
        (tester) async {
      var workspaceOpens = 0;
      await tester.pumpWidget(MaterialApp(
        theme: odessyTheme(brightness),
        home: Scaffold(
            body: ComposerContextBar(
          workspacePath: r'C:\work\Odessy',
          onOpenWorkspace: () => workspaceOpens++,
          deviceControl: const ChatDeviceStatus(connected: true, devices: [
            ChatDevice(
                id: 'local',
                name: 'This laptop',
                connected: true,
                kind: 'local',
                simulated: false),
            ChatDevice(
                id: 'atlas',
                name: 'Atlas',
                connected: true,
                kind: 'device',
                simulated: true),
            ChatDevice(
                id: 'nova',
                name: 'Nova',
                connected: false,
                kind: 'device',
                simulated: true),
          ]),
        )),
      ));
      expect(find.text('2 devices connected'), findsOneWidget);
      expect(find.byType(PopupMenuButton<String>), findsNothing);
      expect(find.byIcon(Icons.expand_more), findsOneWidget,
          reason: 'Only workspace has a disclosure');
      expect(
          tester.getSize(find.byKey(const Key('composer-context-bar'))).height,
          lessThan(50));
      await tester.tap(find.byKey(const Key('chat-device-status')));
      await tester.pumpAndSettle();
      expect(find.text('Manage devices…'), findsNothing);
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(workspaceOpens, 1, reason: 'Status adds no keyboard stop');
      expect(tester.takeException(), isNull);
    });
  }
  for (final width in [140.0, 220.0, 320.0]) {
    testWidgets('device status fits width $width at enlarged text scale',
        (tester) async {
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: Center(
                  child: SizedBox(
        width: width,
        child: const MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(1.6)),
            child: ChatDeviceStatus(connected: true, devices: [
              ChatDevice(
                  id: 'local',
                  name: 'This laptop',
                  connected: true,
                  kind: 'local',
                  simulated: false),
            ])),
      )))));
      expect(find.text('1 device connected'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
  testWidgets(
      'count updates from inventory and does not claim disconnected service is connected',
      (tester) async {
    Future<void> show(List<ChatDevice> devices, {bool connected = true}) =>
        tester.pumpWidget(MaterialApp(
            home: Scaffold(
                body:
                    ChatDeviceStatus(devices: devices, connected: connected))));
    const offline = ChatDevice(
        id: 'nova',
        name: 'Nova',
        connected: false,
        kind: 'device',
        simulated: true);
    const online = ChatDevice(
        id: 'nova',
        name: 'Nova',
        connected: true,
        kind: 'device',
        simulated: true);
    await show([offline]);
    expect(find.text('0 devices connected'), findsOneWidget);
    await show([online]);
    expect(find.text('1 device connected'), findsOneWidget);
    await show([online], connected: false);
    expect(find.text('Device status unavailable'), findsOneWidget);
    expect(find.text('1 device connected'), findsNothing);
    await show([]);
    expect(find.text('Device status unavailable'), findsOneWidget);
  });
  testWidgets(
      'replacing the controller clears prior session evidence immediately',
      (tester) async {
    final firstApi = ResultsApi(), secondApi = ResultsApi();
    final first = DesktopSession(firstApi)
      ..session = Session('a')
      ..connected = true;
    final second = DesktopSession(secondApi)
      ..session = Session('b')
      ..connected = true;
    addTearDown(first.dispose);
    addTearDown(second.dispose);
    Widget page(DesktopSession c) =>
        MaterialApp(home: Scaffold(body: ConversationPage(controller: c)));
    await tester.pumpWidget(page(first));
    firstApi.pending.single.complete([recordedJob('a', state: 'unconfirmed')]);
    await tester.pumpAndSettle();
    expect(find.text('Outcome unknown · atlas'), findsOneWidget);
    await tester.pumpWidget(page(second));
    expect(find.text('Outcome unknown · atlas'), findsNothing);
    expect(secondApi.requests, ['b']);
    secondApi.pending.single.complete([]);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
  test('stale reads cannot leak jobs after a session switch', () async {
    final api = ResultsApi(), c = DeviceResultsController();
    c.observe(api, Session('a'), true);
    c.observe(api, Session('b'), true);
    api.pending[0].complete([recordedJob('a')]);
    await Future<void>.delayed(Duration.zero);
    expect(c.jobs, isEmpty);
    api.pending[1].complete([recordedJob('b')]);
    await Future<void>.delayed(Duration.zero);
    expect(c.jobs.single.sessionId, 'b');
    c.observe(api, Session('b'), false);
    expect(c.jobs, isEmpty);
    c.dispose();
  });
  test('foreign owner is rejected and disposed reads cannot publish', () async {
    final api = ResultsApi(), c = DeviceResultsController();
    c.observe(
        api,
        Session('a', events: [
          SessionEvent(1, 'progress', {'device_job_id': 'job-a'})
        ]),
        true);
    api.pending[0].complete([recordedJob('foreign')]);
    await Future<void>.delayed(Duration.zero);
    expect(c.jobs, isEmpty);
    expect(c.error, isNotNull);
    c.observe(api, Session('b'), true);
    c.dispose();
    api.pending[1].complete([recordedJob('b')]);
    await Future<void>.delayed(Duration.zero);
    expect(c.jobs, isEmpty);
  });
}
