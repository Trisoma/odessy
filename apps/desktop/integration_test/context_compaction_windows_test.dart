import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/preferences/shell_layout_store.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';

import '../test/component_settings_test.dart' show SavedComponents;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  const enabled = bool.fromEnvironment('ODESSY_COMPACTION_ACCEPTANCE');
  testWidgets(
      'selected model compacts from the Windows chat menu and after long turns',
      (tester) async {
    binding.testTextInput.register();
    final previous = HttpOverrides.current;
    HttpOverrides.global = null;
    final api = LocalApi(
        Uri.parse('http://127.0.0.1:18781'), 'compaction-local-validation');
    addTearDown(() => HttpOverrides.global = previous);
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(OdessyApp(
        api: api,
        setupBackend: SavedComponents(),
        shellLayoutStore: MemoryShellLayoutStore()));

    Future<void> until(bool Function() condition, String label) async {
      final watch = Stopwatch()..start();
      while (!condition() && watch.elapsed.inSeconds < 30) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 60)));
        await tester.pump(const Duration(milliseconds: 75));
      }
      expect(condition(), isTrue, reason: label);
    }

    final page = find.byType(ConversationPage);
    await until(
        () =>
            page.evaluate().isNotEmpty &&
            tester.widget<ConversationPage>(page).controller.connected,
        'connected to real coordinator');
    final session = tester.widget<ConversationPage>(page).controller;
    await tester.runAsync(() => session.select('compaction-fixture'));
    await until(() => session.session?.contextCompactionEnabled == true,
        'saved profile enables compaction');

    Future<void> chat(String prompt, int count) async {
      final sent = await tester.runAsync(() => session.send(prompt));
      expect(sent, isTrue, reason: session.error);
      await until(
          () =>
              session.session!.messages
                  .any((message) => message.text == prompt) &&
              session.session!.running == false,
          'chat turn $count completed: ${session.error}');
    }

    for (var turn = 1; turn <= 4; turn++) {
      await chat('Short prompt $turn.', turn);
    }
    await tester.tap(find.byTooltip('Chat options'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Compact now'));
    await until(() => find.text('Older turns compacted.').evaluate().isNotEmpty,
        'manual compaction succeeded');
    debugPrint('COMPACTION_ACCEPTANCE: manual');

    for (var turn = 5; turn <= 6; turn++) {
      await chat(
          'Long prompt $turn. ${List.filled(turn == 6 ? 150 : 5, 'context').join(' ')}',
          turn);
    }
    await tester
        .runAsync(() => Future<void>.delayed(const Duration(seconds: 2)));
    await chat('Read the older-turn summary.', 7);
    final status = await tester.runAsync(() async {
      final response = await (await HttpClient()
              .getUrl(Uri.parse('http://127.0.0.1:18780/status')))
          .close();
      return response.transform(const SystemEncoding().decoder).join();
    });
    expect(status, '2,3',
        reason:
            'two tool-free calls issued, and the automatic checkpoint reached turn 3');
    debugPrint('COMPACTION_ACCEPTANCE: automatic');
  }, skip: !enabled);
}
