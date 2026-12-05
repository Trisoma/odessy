import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';
import 'package:integration_test/integration_test.dart';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/preferences/shell_layout_store.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';
import 'package:odessy_desktop/features/plugins/presentation/plugins_page.dart';

import '../test/component_settings_test.dart' show SavedComponents;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  const endpoint = String.fromEnvironment('ODESSY_MARKETPLACE_ACCEPTANCE_URL');
  testWidgets('real bundle install, normal chat tool call, disable, fresh chat',
      (tester) async {
    final uri = Uri.parse(endpoint);
    expect(uri.host, '127.0.0.1');
    expect(uri.port, 18776,
        reason: 'Use only the isolated acceptance profile.');
    binding.testTextInput.register();
    final captureKey = GlobalKey();
    Future<void> capture(String name) async {
      await tester.pump(const Duration(milliseconds: 300));
      final boundary = captureKey.currentContext!.findRenderObject()!
          as RenderRepaintBoundary;
      final image = await boundary.toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      final directory = Directory(
          const String.fromEnvironment('ODESSY_MARKETPLACE_CAPTURE_DIR'));
      await directory.create(recursive: true);
      await File('${directory.path}/$name.png')
          .writeAsBytes(bytes!.buffer.asUint8List());
      image.dispose();
      debugPrint('MARKETPLACE_ACCEPTANCE: $name');
    }

    final previous = HttpOverrides.current;
    HttpOverrides.global = null;
    final api = LocalApi(uri, 'marketplace-local-validation');
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    Future<void> until(bool Function() predicate, String reason,
        {int seconds = 20}) async {
      final watch = Stopwatch()..start();
      while (!predicate() && watch.elapsed.inSeconds < seconds) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 60)));
        await tester.pump(const Duration(milliseconds: 75));
      }
      expect(predicate(), isTrue,
          reason:
              '$reason; visible text (on timeout): ${predicate() ? '' : find.byType(Text).evaluate().map((e) => (e.widget as Text).data).whereType<String>().take(90).join(' | ')}');
    }

    Future<void> tap(Finder finder) async {
      await until(() => finder.hitTestable().evaluate().isNotEmpty, '$finder');
      await tester.tap(finder.hitTestable().first);
      await tester.pump(const Duration(milliseconds: 400));
    }

    Finder getPluginText(String label) => find.descendant(
        of: find.byType(PluginsPage), matching: find.text(label));

    Future<void> browse() async {
      await tap(find.byTooltip('Plugins'));
      final search = find.byType(TextField).last;
      await tester.enterText(search, '@qqiqiq/dsh-calculator');
      await tester.testTextInput.receiveAction(TextInputAction.done);
      await tester.pump(const Duration(milliseconds: 400));
      await tap(getPluginText('Calculator'));
    }

    Future<void> chat(String input, String output) async {
      final composer = find.byKey(const Key('composer'));
      await until(() => composer.hitTestable().evaluate().isNotEmpty,
          'normal chat composer');
      await until(
          () => !tester
              .widget<ConversationPage>(find.byType(ConversationPage))
              .controller
              .busy,
          'session creation settled');
      await tester.enterText(composer, input);
      await tester.pump();
      final send = find.byKey(const Key('send-or-stop'));
      await until(
          () =>
              send.evaluate().isNotEmpty &&
              tester.widget<IconButton>(send).onPressed != null,
          'chat Send button enabled; draft: ${tester.widget<TextField>(composer).controller?.text}; busy: ${tester.widget<ConversationPage>(find.byType(ConversationPage)).controller.busy}; blocked: ${tester.widget<ConversationPage>(find.byType(ConversationPage)).controller.promptBlocked}');
      await tap(send);
      await until(() {
        return find
            .textContaining(output, findRichText: true)
            .evaluate()
            .isNotEmpty;
      }, 'chat result: $output', seconds: 45);
      await until(
          () =>
              tester
                  .widget<ConversationPage>(find.byType(ConversationPage))
                  .controller
                  .session
                  ?.running ==
              false,
          'turn settled');
    }

    try {
      final before = await tester.runAsync(api.pluginInventory);
      expect(before?['items'], isEmpty, reason: 'Start a clean fixture.');
      await tester.pumpWidget(RepaintBoundary(
          key: captureKey,
          child: OdessyApp(
              api: api,
              setupBackend: SavedComponents(),
              shellLayoutStore: MemoryShellLayoutStore())));
      await tap(find.byTooltip('Plugins'));
      await until(
          () => getPluginText('Open Plugin Market').evaluate().isNotEmpty,
          'real catalog rendered');
      await capture('01-catalog');
      await tap(find.byKey(const ValueKey('nav-Assistant')));
      await browse();
      final install = find.widgetWithText(FilledButton, 'Install plugin');
      await until(
          () =>
              install.evaluate().isNotEmpty &&
              tester.widget<FilledButton>(install).onPressed != null,
          'compatibility check completed');
      await capture('02-plugin-details');
      await tap(install);
      await tap(find.text('Confirm'));
      await until(
          () =>
              find.text('Enabled for new Harness chats').evaluate().isNotEmpty,
          'real plugin installed',
          seconds: 60);
      await tap(find.byTooltip('Close details'));
      await tap(find.text('New chat'));
      await tap(find.text('Start new session'));
      await tap(find.byKey(const ValueKey('nav-Assistant')));
      await chat('Use the native calculator to evaluate 137 times 29.', '3973');
      expect(find.byKey(const Key('message-timestamp')), findsNWidgets(2));
      expect(find.byKey(const Key('conversation-date-marker')), findsOneWidget);
      await capture('03-calculator-result');
      final previousSession = tester
          .widget<ConversationPage>(find.byType(ConversationPage))
          .controller
          .session!
          .id;
      await tap(find.byTooltip('Plugins'));
      await tap(getPluginText('Installed'));
      await tap(getPluginText('Calculator'));
      final disable = find.widgetWithText(FilledButton, 'Disable');
      await until(
          () =>
              disable.evaluate().isNotEmpty &&
              tester.widget<FilledButton>(disable).onPressed != null,
          'disable details ready');
      await tap(disable);
      await tap(find.text('Confirm'));
      await until(
          () =>
              find.text('Disabled for new Harness chats').evaluate().isNotEmpty,
          'real plugin disabled');
      await tap(find.byTooltip('Close details'));
      await tap(find.text('New chat'));
      await tap(find.text('Start new session'));
      await tap(find.byKey(const ValueKey('nav-Assistant')));
      await chat('Is the native calculator still available?',
          'The native calculate plugin is unavailable in this fresh session.');
      final freshSession = tester
          .widget<ConversationPage>(find.byType(ConversationPage))
          .controller
          .session!
          .id;
      expect(freshSession, isNot(previousSession));
      await capture('04-disabled-fresh-chat');
    } finally {
      await tester.pumpWidget(const SizedBox.shrink());
      api.close();
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 150)));
      await tester.pump(const Duration(seconds: 15));
      HttpOverrides.global = previous;
    }
  }, skip: endpoint.isEmpty);
}
