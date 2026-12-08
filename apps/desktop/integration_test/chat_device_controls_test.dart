import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/app/preferences/desktop_preferences.dart';
import 'package:odessy_desktop/app/preferences/shell_layout_store.dart';
import 'package:odessy_desktop/app/workspaces/local_project_store.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';
import 'package:odessy_desktop/features/history/presentation/saved_chat.dart';
import 'package:odessy_desktop/features/history/controllers/basics_controller.dart';
import 'package:odessy_desktop/features/workspaces/presentation/workspace_inspector.dart';
import '../test/component_settings_test.dart' show SavedComponents;

class PreviewPreferences implements DesktopPreferencesStore {
  PreviewPreferences(this.value);
  DesktopPreferences value;
  @override
  Future<PreferencesSnapshot> load() async => PreferencesSnapshot(value, 0);
  @override
  Future<PreferencesSnapshot> save(DesktopPreferences next,
      {required int revision}) async {
    value = next;
    return PreferencesSnapshot(value, revision + 1);
  }
}

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized()
    ..framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;
  const endpoint = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_URL',
      defaultValue: 'http://127.0.0.1:8893');
  const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
  const output = String.fromEnvironment('ODESSY_DEVICE_CAPTURE_DIR');
  for (final theme in [DesktopTheme.light, DesktopTheme.dark]) {
    testWidgets(
        'native chat devices ${theme.name}: approval, inline image, reopen, follow-up',
        (tester) async {
      binding.testTextInput.register();
      HttpOverrides.global = null;
      tester.view.physicalSize = const Size(1520, 1040);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = LocalApi(Uri.parse(endpoint), token);
      final http = HttpClient()..idleTimeout = Duration.zero;
      addTearDown(() {
        http.close(force: true);
        api.close();
      });
      final capture = GlobalKey();
      await Directory(output).create(recursive: true);
      Future<dynamic> request(String path,
          {String method = 'GET',
          Json? body,
          int status = 200,
          String? bearer}) async {
        final req = await http.openUrl(method, Uri.parse('$endpoint$path'));
        req.persistentConnection = false;
        req.headers.set('Authorization', 'Bearer ${bearer ?? token}');
        if (body != null) {
          req.headers.contentType = ContentType.json;
          req.write(jsonEncode(body));
        }
        final res = await req.close();
        final bytes = await res.fold<List<int>>([], (a, b) => a..addAll(b));
        expect(res.statusCode, status,
            reason:
                '$method $path: ${utf8.decode(bytes, allowMalformed: true)}');
        if (res.headers.contentType?.mimeType == 'image/png') return bytes;
        return bytes.isEmpty ? null : jsonDecode(utf8.decode(bytes));
      }

      Future<void> until(bool Function() ready, String reason) async {
        debugPrint('WAIT: $reason');
        final watch = Stopwatch()..start();
        while (!ready() && watch.elapsed.inSeconds < 35) {
          await tester.runAsync(
              () => Future<void>.delayed(const Duration(milliseconds: 60)));
          await tester.pump(const Duration(milliseconds: 100));
        }
        expect(ready(), isTrue,
            reason:
                '$reason; ${find.byType(Text).evaluate().map((e) => (e.widget as Text).data).whereType<String>().take(70).join(' | ')}');
      }

      Future<void> tap(Finder f) async {
        expect(f, findsWidgets);
        await Scrollable.ensureVisible(tester.element(f.last), alignment: .5);
        await tester.pump(const Duration(milliseconds: 250));
        f.reset();
        await tester.tap(f.last);
        await tester.pump();
      }

      Future<void> screenshot(String name) async {
        debugPrint('CAPTURE: $name');
        await tester.pump(const Duration(milliseconds: 400));
        final boundary = capture.currentContext!.findRenderObject()!
            as RenderRepaintBoundary;
        ui.Image? frame;
        ByteData? bytes;
        Object? captureError;
        boundary.toImage().then<void>((value) {
          frame = value;
        }, onError: (Object error) {
          captureError = error;
        });
        await until(() => frame != null || captureError != null,
            'native image readback');
        if (captureError != null) throw captureError!;
        frame!.toByteData(format: ui.ImageByteFormat.png).then<void>((value) {
          bytes = value;
        }, onError: (Object error) {
          captureError = error;
        });
        await until(
            () => bytes != null || captureError != null, 'native PNG encoding');
        if (captureError != null) throw captureError!;
        await tester.runAsync(() => File('$output/$name.png')
            .writeAsBytes(bytes!.buffer.asUint8List()));
        frame!.dispose();
        debugPrint('CAPTURED: $name');
      }

      final overlay = ValueNotifier<Widget?>(null);
      addTearDown(overlay.dispose);
      final app = OdessyApp(
          api: api,
          setupBackend: SavedComponents(),
          preferencesStore: PreviewPreferences(
              DesktopPreferences(theme: theme, reduceTransparency: true)),
          projectStore:
              LocalProjectStore(Directory('$output/projects-${theme.name}')),
          shellLayoutStore: MemoryShellLayoutStore());
      await tester.pumpWidget(RepaintBoundary(
        key: capture,
        child: ValueListenableBuilder<Widget?>(
          valueListenable: overlay,
          child: app,
          builder: (_, value, child) =>
              Stack(alignment: Alignment.topLeft, children: [
            child!,
            if (value != null) Positioned.fill(child: value),
          ]),
        ),
      ));
      await until(() => find.byType(ConversationPage).evaluate().isNotEmpty,
          'chat mounted');
      final c = tester
          .widget<ConversationPage>(find.byType(ConversationPage))
          .controller;
      await until(() => c.connected && !c.busy && c.session != null,
          'service connected');
      final sid = c.session!.id, cid = c.session!.conversationId!;
      final receipt = <String, dynamic>{
        'theme': theme.name,
        'session_id': sid,
        'conversation_id': cid,
        'input': 'Flutter test text input, not microphone',
        'targeting': 'deterministic fixture, not live model',
        'remote_devices': 'two simulated devices; no hardware',
        'laptop': 'read-only platform status'
      };
      expect(find.byKey(const Key('composer-branch')), findsNothing);
      expect(find.byType(WorkspaceInspector), findsNothing);
      await until(() => find.text('3 devices connected').evaluate().isNotEmpty,
          'service connection count');
      await tester.tap(find.byKey(const Key('chat-device-status')));
      await tester.pump();
      expect(find.text('Manage devices…'), findsNothing);
      await screenshot('devices-${theme.name}');
      receipt['status_is_read_only'] = true;
      Future<void> ask(String text) async {
        await until(
            () => !c.busy && c.session?.running == false, 'ready for $text');
        final composer = find.byKey(const Key('composer'));
        await tester.tap(composer);
        await tester.enterText(composer, text);
        await tester.pump();
        await tap(find.byKey(const Key('send-or-stop')));
      }

      Future<Json> approval(String device, String operation) async {
        await until(
            () => c.session!.pending.any((p) => p['kind'] == 'approval'),
            'exact-target approval');
        final plan =
            c.session!.pending.singleWhere((p) => p['kind'] == 'approval');
        expect(plan['operation'], operation);
        expect(plan['arguments'], {'device_id': device});
        expect((plan['target_identity'] as Map)['device_id'], device);
        expect((plan['target_identity'] as Map)['session_id'], c.session!.id);
        expect(find.textContaining(device), findsWidgets);
        return plan;
      }

      Future<String> complete(
          String text, String device, String operation) async {
        await ask(text);
        await approval(device, operation);
        await screenshot('approval-$device-${theme.name}');
        await tap(find.text('Approve once'));
        await until(
            () => c.session!.running == false && c.session!.pending.isEmpty,
            'turn settled');
        final jobs = await tester.runAsync(() => api.deviceJobs(c.session!.id));
        final job = jobs!.last;
        expect(job.deviceId, device);
        expect(job.state, 'completed');
        expect(job.operation, operation);
        await until(
            () => find
                .byKey(ValueKey('device-details-${job.id}'))
                .evaluate()
                .isNotEmpty,
            'inline result');
        expect(find.byType(WorkspaceInspector), findsNothing,
            reason: 'Device results never open the right panel');
        return job.id;
      }

      receipt['atlas_job'] =
          await complete('Check the Pi', 'sim-atlas-001', 'device.status');
      receipt['laptop_job'] =
          await complete('check this laptop', 'local-laptop', 'device.status');
      final nova = await complete('nova image', 'sim-nova-002', 'device.image');
      receipt['nova_job'] = nova;
      await until(
          () =>
              find.byKey(ValueKey('device-image-$nova')).evaluate().isNotEmpty,
          'inline PNG');
      expect(find.text('Simulated test image'), findsOneWidget);
      await screenshot('inline-${theme.name}');
      final recorded = await tester.runAsync(() => api.deviceJob(sid, nova));
      receipt['artifact_id'] = recorded!.artifact!.id;
      await tester.runAsync(() => api.deviceArtifact(recorded));
      await tester.runAsync(() => request('/v1/sessions/$sid/device-jobs/$nova',
          status: 401, bearer: 'wrong'));
      await ask('check device status');
      await until(() => c.session!.pending.any((p) => p['kind'] == 'question'),
          'ambiguity asks a question');
      expect(c.session!.pending.single['question'],
          'Which device should I check?');
      await screenshot('ambiguous-${theme.name}');
      final question = c.session!.pending.single;
      await tester.runAsync(() => c.resolve(question, answer: 'nova'));
      await approval('sim-nova-002', 'device.status');
      await tap(find.text('Deny'));
      await until(
          () => c.session!.running == false && c.session!.pending.isEmpty,
          'denied turn settled');
      final before =
          await tester.runAsync(() => request('/v1/preview/devices')) as Map;
      final count = (before['jobs'] as List).length;
      receipt['ambiguity_then_denied_without_dispatch'] = true;
      await tester.runAsync(() => c.newSession());
      await until(() => c.connected && !c.busy && c.session!.id != sid,
          'original chat closed');
      final other = c.session!.id;
      await tester.runAsync(
          () => request('/v1/sessions/$other/device-jobs/$nova', status: 404));
      final historyJobs =
          await tester.runAsync(() => api.conversationDeviceJobs(cid));
      expect(historyJobs!.singleWhere((j) => j.id == nova).sessionId, sid);
      final historyImage = await tester
          .runAsync(() => api.conversationDeviceArtifact(cid, recorded));
      expect(historyImage!.length, 70);
      // Read-only saved history remains useful even if a runtime cannot resume.
      final basics = BasicsController(c);
      await until(() => !basics.busy && basics.supports('conversations'),
          'history capabilities');
      await tester.runAsync(() => basics.open(cid));
      overlay.value = MaterialApp(
        theme: odessyTheme(
            theme == DesktopTheme.light ? Brightness.light : Brightness.dark),
        home:
            Scaffold(body: SavedChatView(controller: basics, onManage: () {})),
      );
      await tester.pump();
      await until(
          () =>
              find.byKey(ValueKey('device-image-$nova')).evaluate().isNotEmpty,
          'saved history inline PNG');
      expect(find.text('Simulated test image'), findsOneWidget);
      await screenshot('saved-${theme.name}');
      overlay.value = null;
      await tester.pump();
      final resumed = await tester.runAsync(basics.resumeSelected);
      expect(resumed, isNotNull, reason: basics.error);
      expect(resumed!.sessionId, isNot(sid));
      await tester.runAsync(
          () => c.resumeSession(resumed.sessionId, takeOwnership: true));
      basics.dispose();
      receipt['resumed_session_id'] = resumed.sessionId;
      await tester.pump();
      await until(
          () =>
              find.byKey(ValueKey('device-image-$nova')).evaluate().isNotEmpty,
          'restored inline PNG');
      expect(find.text('Simulated test image'), findsOneWidget);
      final after =
          await tester.runAsync(() => request('/v1/preview/devices')) as Map;
      expect((after['jobs'] as List).length, count,
          reason: 'Reopening and reading never dispatch');
      await ask('thanks');
      await until(
          () =>
              !c.session!.running &&
              c.session!.messages.last.role == 'assistant' &&
              c.session!.messages.last.text.contains('saved device results'),
          'follow-up after reopening settled');
      final afterFollow =
          await tester.runAsync(() => request('/v1/preview/devices')) as Map;
      expect((afterFollow['jobs'] as List).length, count);
      receipt['restored_same_artifact'] = true;
      receipt['no_redispatch'] = true;
      receipt['followup_settled'] = true;
      // Separate session remains original job owner even after conversation continuation.
      if (theme == DesktopTheme.dark) {
        await ask('atlas status');
        await approval('sim-atlas-001', 'device.status');
        await tap(find.text('Approve once'));
        await until(
            () => c.session!.events.any((e) =>
                e.data['device_job_state'] == 'running' &&
                e.id >
                    c.session!.events
                        .lastWhere((e) =>
                            e.type == 'transcript' && e.data['role'] == 'user')
                        .id),
            'dispatched before disconnect');
        await tester.runAsync(() => request(
            '/v1/preview/devices/sim-atlas-001/disconnect',
            method: 'POST'));
        await until(
            () =>
                !c.session!.running &&
                c.session!.messages.last.text.contains('outcome is unknown'),
            'unknown outcome');
        final jobs = await tester.runAsync(() => api.deviceJobs(c.session!.id));
        expect(jobs!.last.state, 'unconfirmed');
        expect(jobs.last.deviceId, 'sim-atlas-001');
        receipt['disconnect_job'] = jobs.last.id;
        receipt['disconnect_state'] = jobs.last.state;
        final dispatched =
            await tester.runAsync(() => request('/v1/preview/devices')) as Map;
        expect((dispatched['jobs'] as List).length, count + 1,
            reason: 'No retry or fallback device after dispatch');
        await until(
            () => c.session!.chatDevices
                .any((d) => d.id == 'sim-atlas-001' && !d.connected),
            'strip receives disconnect state');
        await screenshot('disconnect-${theme.name}');
        expect(find.text('2 devices connected'), findsOneWidget);
        await screenshot('disconnected-devices-${theme.name}');
      }
      await File('$output/receipt-${theme.name}.json')
          .writeAsString(const JsonEncoder.withIndent('  ').convert(receipt));
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.runAsync(c.shutdown);
    });
  }
}
