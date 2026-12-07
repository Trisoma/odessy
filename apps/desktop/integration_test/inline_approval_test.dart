import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/features/conversation/controllers/voice_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('native inline buttons and synthetic speech in both themes',
      (tester) async {
    binding.testTextInput.register();
    final previous = HttpOverrides.current;
    HttpOverrides.global = null;
    addTearDown(() => HttpOverrides.global = previous);
    final c = DesktopSession(LocalApi(
        Uri.parse('http://127.0.0.1:18879'), 'inline-preview-local-only'));
    await c.start();
    addTearDown(c.dispose);
    expect(c.connected, isTrue, reason: c.error);
    tester.view.physicalSize = const Size(1280, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final key = GlobalKey();
    Future<void> until(bool Function() ready) async {
      for (var i = 0; i < 220; i++) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 50)));
        await tester.pump(const Duration(milliseconds: 50));
        if (ready()) return;
      }
      fail(
          'Timed out: ${c.error}; pending=${c.session?.pending}; text=${find.byType(Text).evaluate().map((e) => (e.widget as Text).data).toList()}');
    }

    Future<void> tap(String text) async {
      final f = find.text(text).last;
      await Scrollable.ensureVisible(tester.element(f), alignment: .4);
      await tester.pump(const Duration(milliseconds: 400));
      await Scrollable.ensureVisible(tester.element(f), alignment: .4);
      await tester.tap(f.hitTestable());
      await tester.pump();
    }

    Future<void> ask(String text) async {
      await tester.enterText(find.byType(TextField).first, text);
      await tester.pump(const Duration(milliseconds: 120));
      await tester.tap(find.byTooltip('Send message'));
      await until(() => c.session!.pending.any((e) => e['kind'] == 'approval'));
    }

    void verifyDecision(String id, bool approved, String channel) {
      final events = c.session!.events
          .where((e) => e.type == 'approval_answered' && e.data['id'] == id)
          .toList();
      expect(events, hasLength(1));
      expect(events.single.data['approved'], approved);
      expect(events.single.data['channel'], channel);
    }

    final http = HttpClient();
    addTearDown(() => http.close(force: true));
    Future<Json> request({String? speech, Json? controls}) async {
      return await tester.runAsync(() async {
            final req = await http.openUrl(
                speech == null && controls == null ? 'GET' : 'POST',
                Uri.parse('http://127.0.0.1:18879/v1/preview/audio'));
            req.headers
                .set('Authorization', 'Bearer inline-preview-local-only');
            if (speech != null || controls != null) {
              req.headers.contentType = ContentType.json;
              req.write(jsonEncode(
                  {...?controls, if (speech != null) 'text': speech}));
            }
            final res = await req.close();
            expect(res.statusCode, 200);
            return jsonDecode(await utf8.decoder.bind(res).join()) as Json;
          }) ??
          <String, dynamic>{};
    }

    for (final brightness in [Brightness.light, Brightness.dark]) {
      await tester.pumpWidget(MaterialApp(
          theme: odessyTheme(brightness),
          home: RepaintBoundary(
              key: key,
              child: Scaffold(body: ConversationPage(controller: c)))));
      await tester.pump();
      await ask('atlas image');
      await until(
          () => find.text('Waiting for approval').evaluate().isNotEmpty);
      await tester.ensureVisible(find.text('Allow once'));
      await tester.pump(const Duration(milliseconds: 400));
      await tester.runAsync(() async {
        final boundary =
            key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
        final image = await boundary.toImage();
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        final dir = Directory('../../docs/view/inline-approval');
        await dir.create(recursive: true);
        await File('${dir.path}/approval-${brightness.name}.png')
            .writeAsBytes(bytes!.buffer.asUint8List());
        image.dispose();
      });
      final buttonId = c.session!.pending.single['id'] as String;
      await tap(brightness == Brightness.light ? 'Allow once' : 'Reject');
      await until(() => !c.session!.running && c.session!.pending.isEmpty);
      verifyDecision(
          buttonId, brightness == Brightness.light, 'authenticated_ui');
      await ask('nova status');
      final manualId = c.session!.pending.single['id'] as String;
      await until(() => find.text('Answer by voice').evaluate().isNotEmpty);
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 250)));
      await tester.pump();
      await request(speech: 'yes');
      await tap('Answer by voice');
      await until(
          () => find.text('Finish voice response').evaluate().isNotEmpty);
      await tap('Finish voice response');
      await until(() => find.textContaining('Heard:').evaluate().isNotEmpty);
      expect(c.session!.pending, isNotEmpty);
      await request(
          speech: brightness == Brightness.light ? 'Allow once' : 'Reject');
      await tap('Answer by voice');
      await until(
          () => find.text('Finish voice response').evaluate().isNotEmpty);
      await tap('Finish voice response');
      await until(() => !c.session!.running && c.session!.pending.isEmpty);
      verifyDecision(manualId, brightness == Brightness.light, 'voice');
      final audio = await request();
      expect(audio['simulated'], isTrue);
      expect((audio['prompts'] as List).isNotEmpty, isTrue);
    }

    final voice = VoiceController(c);
    await voice.refresh();
    Future<void> mountWake(Brightness brightness) async {
      await tester.pumpWidget(MaterialApp(
          theme: odessyTheme(brightness),
          home: RepaintBoundary(
              key: key,
              child: Scaffold(
                  body: ConversationPage(controller: c, voice: voice)))));
      await tester.pump();
    }

    for (final brightness in [Brightness.light, Brightness.dark]) {
      await mountWake(brightness);
      await voice.command('enable_wake');
      await until(() => voice.wakeMode);
      if (brightness == Brightness.light) {
        await request(controls: {'hold_playback': true});
      }
      await ask('atlas image');
      final wakeId = c.session!.pending.single['id'] as String;
      if (brightness == Brightness.light) {
        await until(() => voice.speaking);
        final before = await request();
        await request(speech: 'Allow once', controls: {'feed': true});
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 2300)));
        await tester.pump();
        final after = await request();
        expect(after['stt_calls'], before['stt_calls'],
            reason: 'Playback frames must not enter STT');
        expect(c.session!.pending, isNotEmpty);
        await request(controls: {'release_playback': true});
      }
      await until(() => voice.recording);
      expect(find.text('Answer by voice'), findsNothing);
      await request(speech: 'yes', controls: {'feed': true});
      await until(() => voice.approvalHeard == 'yes' && voice.recording);
      expect(c.session!.pending, isNotEmpty);
      await tester.ensureVisible(find.text('Allow once'));
      await tester.pump(const Duration(milliseconds: 400));
      await tester.runAsync(() async {
        final boundary =
            key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
        final image = await boundary.toImage();
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        await File(
                '../../docs/view/inline-approval/wake-approval-${brightness.name}.png')
            .writeAsBytes(bytes!.buffer.asUint8List());
        image.dispose();
      });
      await request(
          speech: brightness == Brightness.light ? 'Allow once' : 'Reject',
          controls: {'feed': true});
      await until(() => !c.session!.running && c.session!.pending.isEmpty);
      verifyDecision(wakeId, brightness == Brightness.light, 'voice');
      expect(voice.transcript, isNull,
          reason: 'Approval decisions never enter the composer');
      await voice.command('disable_wake');
      await until(() => !voice.wakeMode);
    }
    final other = DesktopSession(LocalApi(
        Uri.parse('http://127.0.0.1:18879'), 'inline-preview-local-only'));
    await other.start();
    addTearDown(other.dispose);
    await mountWake(Brightness.dark);
    await voice.command('enable_wake');
    await until(() => voice.wakeMode);
    await ask('nova status');
    await until(() => voice.recording);
    await request(
        speech: 'Allow once', controls: {'hold_stt': true, 'feed': true});
    await until(() => voice.transcribing);
    final pendingId = c.session!.pending.single['id'];
    await tester.pumpWidget(MaterialApp(
        theme: odessyTheme(Brightness.dark),
        home: Scaffold(body: ConversationPage(controller: other))));
    voice.dispose();
    await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 700)));
    await tester.pump();
    await request(controls: {'release_stt': true});
    await c.refresh();
    expect(c.session!.pending.single['id'], pendingId,
        reason: 'Late approval must remain pending after leaving the chat');
    expect(other.session!.pending, isEmpty);
    expect(other.session!.messages, isEmpty);
    final oldVoice = await (c.api as DesktopVoiceApi).voiceState(c.session!.id);
    expect(oldVoice.mode, isNot('wake'));
    await c.resolve(c.session!.pending.single, approved: false);
    await until(() => !c.session!.running && c.session!.pending.isEmpty);
    await other.shutdown();
    await tester.pumpWidget(const SizedBox.shrink());
    await c.shutdown();
  });
}
