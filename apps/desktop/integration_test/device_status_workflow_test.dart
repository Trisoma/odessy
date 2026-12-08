import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('native simulated device approval, disconnect and reopen',
      (tester) async {
    const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
    final api = LocalApi(Uri.parse('http://127.0.0.1:8875'), token);
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    expect(c.connected, isTrue, reason: c.error);
    Widget page() => MaterialApp(
        home: Builder(
            builder: (context) => MediaQuery(
                data: MediaQuery.of(context).copyWith(disableAnimations: true),
                child: Scaffold(body: ConversationPage(controller: c)))));
    await tester.pumpWidget(page());
    Future<void> until(bool Function() ready) async {
      for (var i = 0; i < 200; i++) {
        await tester.pump(const Duration(milliseconds: 100));
        if (ready()) return;
      }
      fail(
          'State did not arrive: ${c.error}; running=${c.session?.running}; pending=${c.session?.pending}; messages=${c.session?.messages.map((m) => m.text).toList()}');
    }

    Future<void> tapText(String text) async {
      final button = find.text(text).last;
      await tester.pump(const Duration(milliseconds: 400));
      await Scrollable.ensureVisible(tester.element(button), alignment: 0.5);
      await tester.pump(const Duration(milliseconds: 200));
      await Scrollable.ensureVisible(tester.element(button), alignment: 0.5);
      await tester.pump();
      await tester.tap(button);
      await tester.pump();
    }

    Future<void> ask(String text) async {
      await until(() => !c.busy && !c.stopping && c.session?.running == false);
      await tester.pump(const Duration(milliseconds: 200));
      final composer = find.byKey(const Key('composer'));
      await tester.tap(composer);
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(composer, text);
      await tester.pump(const Duration(milliseconds: 200));
      await tester.pump();
      final send = find.byKey(const Key('send-or-stop'));
      expect(tester.widget<IconButton>(send).tooltip, 'Send message');
      expect(tester.widget<IconButton>(send).onPressed, isNotNull,
          reason:
              'Composer disabled for $text; busy=${c.busy}; connected=${c.connected}; blocked=${c.promptBlocked}; stopping=${c.stopping}; status=${c.status}; value=${tester.widget<TextField>(find.byKey(const Key('composer'))).controller!.value}');
      expect(
          tester
              .widget<TextField>(find.byKey(const Key('composer')))
              .controller!
              .text,
          text);
      await tester.ensureVisible(send);
      await tester.tap(send);
      await tester.pump();
    }

    for (final alias in ['atlas', 'nova']) {
      await ask('status on $alias');
      await until(() => c.session!.pending.isNotEmpty);
      expect(find.textContaining('device_id=sim-$alias-'), findsOneWidget);
      await tapText('Allow once');
      await until(() =>
          !c.session!.running &&
          c.session!.messages
              .any((m) => m.text.contains('completed on $alias')));
      expect(find.textContaining('device.status completed on $alias'),
          findsWidgets);
    }
    await ask('device status');
    await until(() => c.session!.pending.isNotEmpty);
    await tapText('nova');
    await until(() => c.session!.pending.any((p) => p['kind'] == 'approval'));
    await tapText('Reject');
    await until(() => !c.session!.running);
    final http = HttpClient();
    addTearDown(() => http.close(force: true));
    Future<Map<String, dynamic>> request(String path,
        {bool post = false}) async {
      final req = await http.openUrl(
          post ? 'POST' : 'GET', Uri.parse('http://127.0.0.1:8875$path'));
      req.headers.set('Authorization', 'Bearer $token');
      final response = await req.close();
      expect(response.statusCode, 200);
      return jsonDecode(await utf8.decoder.bind(response).join())
          as Map<String, dynamic>;
    }

    final before = await request('/v1/preview/devices');
    await request('/v1/preview/devices/sim-atlas-001/disconnect', post: true);
    await ask('atlas status');
    await until(() =>
        !c.session!.running &&
        c.session!.messages.any((m) => m.text.contains('is disconnected')));
    expect(find.textContaining('atlas (sim-atlas-001) is disconnected'),
        findsOneWidget);
    final after = await request('/v1/preview/devices');
    expect((after['jobs'] as List).length, (before['jobs'] as List).length);
    final sid = c.session!.id;
    await tester.pumpWidget(const SizedBox.shrink());
    await c.newSession(retainCurrent: true);
    expect(c.session!.id, isNot(sid));
    expect(await c.resumeSession(sid), isTrue);
    await tester.pumpWidget(page());
    await tester.pump();
    expect(
        find.textContaining('device.status completed on atlas'), findsWidgets);
    expect(
        find.textContaining('device.status completed on nova'), findsWidgets);
    expect(c.session!.id, sid);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
