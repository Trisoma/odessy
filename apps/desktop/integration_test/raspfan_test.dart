import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/preferences/desktop_preferences.dart';
import 'package:odessy_desktop/app/preferences/shell_layout_store.dart';
import 'package:odessy_desktop/app/workspaces/local_project_store.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';
import 'package:odessy_desktop/features/history/controllers/basics_controller.dart';
import '../test/component_settings_test.dart' show SavedComponents;
import 'chat_device_controls_test.dart' show PreviewPreferences;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized()
    ..framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;
  const endpoint = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_URL');
  const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
  const output = String.fromEnvironment('ODESSY_DEVICE_CAPTURE_DIR');
  const servoSimulation = bool.fromEnvironment('ODESSY_SERVO_SIMULATION');
  const captureApproved =
      bool.fromEnvironment('ODESSY_RASPFAN_CAPTURE_APPROVED');

  testWidgets('RaspFan approval, inline evidence and saved chat',
      (tester) async {
    expect(endpoint, isNotEmpty);
    expect(token, isNotEmpty);
    expect(output, isNotEmpty);
    binding.testTextInput.register();
    HttpOverrides.global = null;
    tester.view.physicalSize = const Size(1520, 1040);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final api = LocalApi(Uri.parse(endpoint), token);
    addTearDown(api.close);
    await Directory(output).create(recursive: true);
    final boundary = GlobalKey();
    await tester.pumpWidget(RepaintBoundary(
      key: boundary,
      child: OdessyApp(
        api: api,
        setupBackend: SavedComponents(),
        preferencesStore: PreviewPreferences(const DesktopPreferences()),
        projectStore: LocalProjectStore(Directory('$output/projects')),
        shellLayoutStore: MemoryShellLayoutStore(),
      ),
    ));
    Future<void> until(bool Function() ready, String reason) async {
      final clock = Stopwatch()..start();
      while (!ready() && clock.elapsed.inSeconds < 40) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 100)));
        await tester.pump(const Duration(milliseconds: 80));
      }
      expect(ready(), isTrue, reason: reason);
    }

    Future<void> tap(Finder finder) async {
      await tester.ensureVisible(finder);
      await tester.tap(finder);
      await tester.pump(const Duration(milliseconds: 200));
    }

    Future<void> screenshot(String name) async {
      ui.Image? image;
      final render =
          boundary.currentContext!.findRenderObject() as RenderRepaintBoundary;
      render.toImage().then((value) => image = value);
      await until(() => image != null, 'native screenshot readback');
      ByteData? bytes;
      image!
          .toByteData(format: ui.ImageByteFormat.png)
          .then((value) => bytes = value);
      await until(() => bytes != null, 'PNG encoding');
      await tester.runAsync(() =>
          File('$output/$name.png').writeAsBytes(bytes!.buffer.asUint8List()));
      image!.dispose();
    }

    await until(() => find.byType(ConversationPage).evaluate().isNotEmpty,
        'chat mounted');
    final controller = tester
        .widget<ConversationPage>(find.byType(ConversationPage))
        .controller;
    await until(
        () =>
            controller.connected &&
            !controller.busy &&
            controller.session != null,
        'service connected');
    final session = controller.session!.id;
    final conversation = controller.session!.conversationId!;
    expect(
        controller.session!.chatDevices
            .singleWhere((d) => d.id == 'raspfan')
            .simulated,
        servoSimulation);
    final completed = <String>[];
    Future<DeviceJob> complete(String text, String operation) async {
      await until(() => !controller.busy && !controller.session!.running,
          'ready for next request');
      final composer = find.byKey(const Key('composer'));
      await tap(composer);
      await tester.enterText(composer, text);
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.text(text), findsWidgets);
      await tap(find.byKey(const Key('send-or-stop')));
      await until(
          () => controller.session!.pending.any((p) => p['kind'] == 'approval'),
          'exact-target approval');
      final plan = controller.session!.pending
          .singleWhere((p) => p['kind'] == 'approval');
      expect(plan['operation'], operation);
      expect(plan['arguments'], {
        'device_id': 'raspfan',
        if (operation == 'servo.gesture') ...{'gesture': 'nod', 'repeats': 2},
        if (operation == 'servo.move')
          'moves': [
            {'direction': 'left', 'steps': 3},
            {'direction': 'right', 'steps': 2},
          ],
      });
      if (operation == 'servo.move') {
        expect(find.textContaining('Left × 3, then right × 2 on RaspFan'),
            findsWidgets);
      }
      if (operation == 'servo.gesture') {
        expect(find.text('RaspFan · Nod × 2'), findsOneWidget);
      }
      final target = plan['target_identity'] as Map;
      expect(target['device_id'], 'raspfan');
      expect(target['session_id'], session);
      expect(target['simulated'], servoSimulation);
      expect(target['fingerprint'],
          startsWith(servoSimulation ? 'SIMULATED:' : 'SHA256:'));
      await screenshot('approval-$operation');
      await tap(find.text('Allow once'));
      await until(
          () =>
              !controller.session!.running &&
              controller.session!.pending.isEmpty,
          'confirmed RaspFan result');
      final jobs = await tester.runAsync(() => api.deviceJobs(session));
      final job = jobs!.last;
      expect(job.state, 'completed');
      expect(job.deviceId, 'raspfan');
      expect(job.result!['simulated'], servoSimulation);
      if (operation.startsWith('device.')) {
        expect(job.result!['hostname'], 'RaspFan');
      }
      completed.add(job.id);
      await until(
          () => find
              .byKey(ValueKey('device-details-${job.id}'))
              .evaluate()
              .isNotEmpty,
          'inline evidence');
      return job;
    }

    DeviceJob? status;
    DeviceJob? servo;
    DeviceJob? gesture;
    DeviceJob? photo;
    if (servoSimulation) {
      servo = await complete(
          'Turn RaspFan left three small steps, then right two.', 'servo.move');
      expect(servo.result!['completed_steps'], 5);
      expect(servo.result!['directions'],
          ['left', 'left', 'left', 'right', 'right']);
      expect(servo.result!['pwm_off_confirmed'], true);
      expect(find.textContaining('Simulated RaspFan: completed'), findsWidgets);
      await screenshot('servo-result');
      gesture = await complete('RaspFan, nod twice.', 'servo.gesture');
      expect(gesture.result!['completed_repeats'], 2);
      expect(gesture.result!['position'], {'pan': 1510, 'tilt': 1500});
      expect(gesture.result!['pwm_off_confirmed'], true);
      expect(gesture.artifact, isNull);
      expect(find.textContaining('Confirmed 2 of 2 repeats'), findsWidgets);
      await screenshot('gesture-result');
    } else {
      status = await complete("How's RaspFan?", 'device.status');
      expect(status.result!['camera_available'], isTrue);
      expect(status.artifact, isNull);
      await screenshot('real-status');
      if (captureApproved) {
        photo = await complete('Take a photo with RaspFan', 'device.image');
        expect(photo.artifact, isNotNull);
        await until(
            () => find
                .byKey(ValueKey('device-image-${photo!.id}'))
                .evaluate()
                .isNotEmpty,
            'actual camera image');
        expect(find.text('Simulated test image'), findsNothing);
        await screenshot('real-photo');
      }
    }
    final original =
        await tester.runAsync(() => api.conversationDeviceJobs(conversation));
    final basics = BasicsController(controller);
    await until(() => !basics.busy && basics.supports('conversations'),
        'history capabilities');
    await tester.runAsync(() => basics.open(conversation));
    final resumed = await tester.runAsync(basics.resumeSelected);
    expect(resumed, isNotNull, reason: basics.error);
    await tester.runAsync(() =>
        controller.resumeSession(resumed!.sessionId, takeOwnership: true));
    basics.dispose();
    await tester.pump();
    final restored =
        await tester.runAsync(() => api.conversationDeviceJobs(conversation));
    expect(restored!.map((j) => j.id).toList(),
        original!.map((j) => j.id).toList());
    if (status != null) {
      expect(
          restored.singleWhere((j) => j.id == status!.id).result!['hostname'],
          'RaspFan');
    }
    if (servo != null) {
      expect(
          restored.singleWhere((j) => j.id == servo!.id).result!['directions'],
          ['left', 'left', 'left', 'right', 'right']);
      await until(
          () => find
              .textContaining('Simulated RaspFan: completed')
              .evaluate()
              .isNotEmpty,
          'saved servo result');
    }
    if (gesture != null) {
      final saved = restored.singleWhere((job) => job.id == gesture!.id);
      expect(saved.result!['completed_repeats'], 2);
      await until(
          () => find
              .textContaining('Confirmed 2 of 2 repeats')
              .evaluate()
              .isNotEmpty,
          'saved gesture result');
    }
    if (photo != null) {
      final bytes = await tester
          .runAsync(() => api.conversationDeviceArtifact(conversation, photo!));
      expect(bytes, isNotEmpty);
      await until(
          () => find
              .byKey(ValueKey('device-image-${photo!.id}'))
              .evaluate()
              .isNotEmpty,
          'saved camera photo');
    }
    await screenshot('reopened-chat');
    await File('$output/receipt.json')
        .writeAsString(const JsonEncoder.withIndent('  ').convert({
      'session_id': session,
      'conversation_id': conversation,
      'jobs': completed,
      'real_status': !servoSimulation,
      'servo_simulation': servoSimulation,
      'simulated_nod_repeats': gesture?.result?['completed_repeats'],
      'real_photo': photo != null,
      'reopened_without_dispatch': true,
      'input': 'automated native Flutter chat controls; no live model',
      'photo_pending': !captureApproved,
    }));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.runAsync(controller.shutdown);
  }, skip: endpoint.isEmpty || token.isEmpty || output.isEmpty);
}
