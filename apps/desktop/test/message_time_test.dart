import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/message_time.dart';
import 'conversation_presentation_test.dart'
    show ConversationFixtureApi, mountConversation;

void main() {
  for (final brightness in Brightness.values) {
    for (final width in [390.0, 1100.0]) {
      testWidgets('footers sit below messages in $brightness at $width',
          (tester) async {
        final now = DateTime.now();
        final api = ConversationFixtureApi()
          ..messages = [
            ChatMessage('user', 'A user message',
                sentAt: DateTime(now.year, now.month, now.day, 9, 5)),
            ChatMessage('assistant', 'An assistant reply',
                sentAt: DateTime(now.year, now.month, now.day, 9, 6)),
          ];
        final c = DesktopSession(api);
        addTearDown(c.dispose);
        await c.start();
        await mountConversation(tester, c,
            size: Size(width, 1000), scale: 1.5, brightness: brightness);
        await tester.pumpAndSettle();
        expect(
            find.byKey(const Key('conversation-date-marker')), findsOneWidget);
        expect(find.byKey(const Key('message-timestamp')), findsNWidgets(2));
        final footers = find.byType(MessageFooter);
        expect(
            tester.getTopLeft(footers.at(0)).dy,
            greaterThanOrEqualTo(
                tester.getBottomLeft(find.text('A user message')).dy));
        expect(
            tester.getTopLeft(footers.at(1)).dy,
            greaterThanOrEqualTo(
                tester.getBottomLeft(find.text('An assistant reply')).dy));
        expect(tester.getCenter(footers.at(0)).dx,
            greaterThan(tester.getCenter(footers.at(1)).dx));
        final userTime = find.descendant(
            of: footers.at(0),
            matching: find.byKey(const Key('message-timestamp')));
        final userCopy = find.descendant(
            of: footers.at(0), matching: find.byTooltip('Copy message'));
        expect(tester.getCenter(userTime).dx,
            lessThan(tester.getCenter(userCopy).dx));
        final assistantTime = find.descendant(
            of: footers.at(1),
            matching: find.byKey(const Key('message-timestamp')));
        final assistantCopy = find.descendant(
            of: footers.at(1), matching: find.byTooltip('Copy message'));
        expect(tester.getCenter(assistantCopy).dx,
            lessThan(tester.getCenter(assistantTime).dx));
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }
  testWidgets('unknown legacy times stay hidden; day changes add a separator',
      (tester) async {
    final now = DateTime.now();
    final api = ConversationFixtureApi()
      ..messages = [
        const ChatMessage('user', 'Legacy'),
        ChatMessage('user', 'Yesterday',
            sentAt: DateTime(now.year, now.month, now.day - 1, 23, 59)),
        ChatMessage('assistant', 'Today',
            sentAt: DateTime(now.year, now.month, now.day, 0, 1))
      ];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('conversation-date-marker')), findsNWidgets(2));
    expect(find.byKey(const Key('message-timestamp')), findsNWidgets(2));
    expect(find.byTooltip('Copy message'), findsNWidgets(3));
    await tester.pumpWidget(const SizedBox.shrink());
  });
  testWidgets('clock respects 24-hour setting and converts UTC to local time',
      (tester) async {
    final stamp = DateTime.utc(2026, 12, 5, 16, 7);
    await tester.pumpWidget(MaterialApp(
        home: MediaQuery(
            data: const MediaQueryData(alwaysUse24HourFormat: true),
            child: Scaffold(
                body: MessageFooter(
                    time: stamp,
                    user: true,
                    copyAction: const Icon(Icons.copy))))));
    final local = stamp.toLocal();
    expect(find.text('${local.hour.toString().padLeft(2, '0')}:07'),
        findsOneWidget);
  });
}
