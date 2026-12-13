import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/features/conversation/presentation/conversation.dart';
import 'package:odessy_desktop/features/conversation/presentation/interaction_card.dart';
import 'package:odessy_desktop/features/conversation/presentation/session_activity.dart';
import 'package:odessy_desktop/features/conversation/controllers/voice_controller.dart';
import 'package:odessy_desktop/features/shell/presentation/device_sidebar.dart';
import 'package:odessy_desktop/widgets/pixel_boat.dart';
import 'session_controller_test.dart' show MetadataApi;
import 'voice_controller_test.dart' show AudioApi;

Json interactionFixture(
        {String kind = 'approval',
        double? expiry,
        List<String> channels = const ['authenticated_ui']}) =>
    {
      'id': 'request-1',
      'kind': kind,
      'prompt': 'Untrusted summary',
      'authoritative_prompt': 'Allow this exact workspace inspection?',
      'question': 'Which workspace should I inspect?',
      'tool': 'terminal.run',
      'host': 'Demo workstation',
      'arguments': {'command': 'git diff --stat'},
      'permission_scopes': ['workspace.read'],
      'risk': 'medium',
      'allowed_channels': channels,
      'expires_at':
          expiry ?? DateTime.now().millisecondsSinceEpoch / 1000 + 600,
      'choices': ['Current workspace', 'Another workspace'],
      'allow_free_text': true,
    };

/// Test/screenshot fixture only. Never substituted into a failed live session.
class ConversationFixtureApi extends DemoApi {
  List<ChatMessage> messages = [];
  List<Json> pending = [];
  List<SessionEvent> activity = [];
  bool running = false, failSend = false;
  int sends = 0, approvals = 0, answers = 0;
  bool? approved;
  String? response, requestId, responseSession;
  Completer<void>? sendGate;
  @override
  Future<Session> snapshot(String sid) async => Session('demo',
      messages: messages,
      pending: pending,
      events: activity,
      running: running,
      selectedProfile: 'auto',
      activeProfile: running ? 'local' : null);
  @override
  Future<void> send(String sid, String text) async {
    sends++;
    await sendGate?.future;
    if (failSend) throw const ApiFailure(500);
    messages = [...messages, ChatMessage('user', text)];
  }

  @override
  Future<void> approve(String sid, String id, bool value) async {
    approvals++;
    approved = value;
    requestId = id;
    responseSession = sid;
    pending = [];
  }

  @override
  Future<void> answer(String sid, String id, String value) async {
    answers++;
    response = value;
    requestId = id;
    responseSession = sid;
    pending = [];
  }
}

Future<void> mountConversation(WidgetTester tester, DesktopSession c,
    {Size size = const Size(1100, 1000),
    double scale = 1,
    bool reduceMotion = false,
    Brightness brightness = Brightness.dark,
    bool trojan = false,
    Widget? body}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(MaterialApp(
    debugShowCheckedModeBanner: false,
    theme: odessyTheme(brightness, trojan: trojan),
    home: MediaQuery(
        data: MediaQueryData(
            size: size,
            textScaler: TextScaler.linear(scale),
            disableAnimations: reduceMotion),
        child: Scaffold(body: body ?? ConversationPage(controller: c))),
  ));
  await tester.pump();
}

void main() {
  for (final (width, scale) in [(1100.0, 1.0), (360.0, 1.6)]) {
    testWidgets('composer hint aligns left and centers vertically at $width',
        (tester) async {
      final c = DesktopSession(ConversationFixtureApi());
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c, size: Size(width, 900), scale: scale);
      await tester.pumpAndSettle();

      final field = find.byKey(const Key('composer'));
      final hint = find.text('What would you like Odessy to do?');
      final bounds = tester.getRect(field);
      expect(tester.getTopLeft(hint).dx, closeTo(bounds.left + 14, 1));
      expect(tester.getCenter(hint).dy, closeTo(bounds.center.dy, 1));

      final editable =
          find.descendant(of: field, matching: find.byType(EditableText));
      await tester.tapAt(tester.getCenter(hint));
      await tester.pump();
      expect(tester.widget<EditableText>(editable).focusNode.hasFocus, isTrue);
      final renderEditable =
          tester.state<EditableTextState>(editable).renderEditable;
      final caret =
          renderEditable.getLocalRectForCaret(const TextPosition(offset: 0));
      expect(renderEditable.localToGlobal(caret.center).dy,
          closeTo(tester.getCenter(hint).dy, 3));
      await tester.enterText(field, 'My draft');
      await tester.pumpAndSettle();
      expect(tester.widget<EditableText>(editable).textAlign, TextAlign.start);
      expect(find.text('My draft'), findsOneWidget);
      expect(tester.getRect(field), bounds);
      await tester.enterText(field, '');
      await tester.pumpAndSettle();
      expect(tester.getCenter(hint).dy, closeTo(bounds.center.dy, 1));
    });
  }
  for (final reduceMotion in [false, true]) {
    testWidgets(
        'composer focus follows the field without shifting it ($reduceMotion)',
        (tester) async {
      final c = DesktopSession(ConversationFixtureApi());
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c, reduceMotion: reduceMotion);
      await tester.pumpAndSettle();
      final field = find.byKey(const Key('composer'));
      final surface = find.byKey(const Key('composer-surface'));
      final bounds = tester.getRect(field);
      final scheme = Theme.of(tester.element(surface)).colorScheme;
      AnimatedContainer panel() => tester.widget<AnimatedContainer>(surface);
      Color borderColor() =>
          ((panel().decoration as BoxDecoration).border! as Border).top.color;
      expect(panel().duration,
          reduceMotion ? Duration.zero : const Duration(milliseconds: 140));
      expect(borderColor(), scheme.outlineVariant);
      final focus = tester.widget<TextField>(field).focusNode!;
      focus.requestFocus();
      await tester.pumpAndSettle();
      expect(borderColor(), scheme.primary);
      expect(tester.getRect(field), bounds);
      focus.unfocus();
      await tester.pumpAndSettle();
      expect(borderColor(), scheme.outlineVariant);
      expect(tester.getRect(field), bounds);
    });
  }
  testWidgets(
      'typing area is tallest with equal compact bars and expands for drafts',
      (tester) async {
    final api = ConversationFixtureApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c, size: const Size(1100, 900));
    final field = find.byKey(const Key('composer'));
    final initialHeight = tester.getSize(field).height;
    final contextStrip =
        tester.getRect(find.byKey(const Key('composer-context-bar')));
    final surface = tester.getRect(find.byKey(const Key('composer-surface')));
    expect(contextStrip.left, surface.left + 12);
    expect(contextStrip.right, surface.right - 12);
    expect(contextStrip.bottom, surface.top);
    expect(contextStrip.height, lessThanOrEqualTo(44));
    expect(initialHeight, greaterThan(contextStrip.height));
    expect(find.byKey(const Key('composer-branch')), findsNothing);
    expect(tester.getCenter(find.byKey(const Key('chat-device-status'))).dy,
        closeTo(contextStrip.center.dy, 1));
    expect(tester.getSize(find.byKey(const Key('composer-toolbar'))).height,
        lessThan(initialHeight));
    final portrait =
        tester.widget<Image>(find.byKey(const Key('welcome-portrait')));
    expect(portrait.height, lessThanOrEqualTo(140.4));
    final heading =
        tester.widget<Text>(find.text('What would you like to work on?'));
    expect(
        heading.style!.fontSize,
        closeTo(
            (odessyTheme(Brightness.dark).textTheme.headlineMedium?.fontSize ??
                    28) *
                .9,
            .01));
    expect(tester.widget<TextField>(field).minLines, 1);
    await tester.enterText(field, 'First line\nSecond line\nThird line');
    await tester.pumpAndSettle();
    expect(tester.getSize(field).height, greaterThan(initialHeight));
    expect(tester.widget<TextField>(field).controller!.text,
        contains('Third line'));
    expect(tester.takeException(), isNull);
  });
  for (final width in [480.0, 1100.0]) {
    testWidgets('first prompt keeps one usable composer at width $width',
        (tester) async {
      final api = ConversationFixtureApi();
      final session = DesktopSession(api);
      addTearDown(session.dispose);
      await session.start();
      await mountConversation(tester, session, size: Size(width, 900));
      final composer = find.byKey(const Key('composer'));
      final transcript = find.byKey(const Key('conversation-transcript'));
      final composerInTranscript =
          find.descendant(of: transcript, matching: composer);
      expect(composer, findsOneWidget);
      expect(composerInTranscript, findsNothing);
      await tester.enterText(composer, 'First prompt');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(api.sends, 1);
      expect(composer, findsOneWidget);
      expect(composerInTranscript, findsNothing);
      expect(tester.widget<TextField>(composer).controller!.text, isEmpty);
      await tester.enterText(composer, 'Follow-up');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(api.messages.map((m) => m.text), ['First prompt', 'Follow-up']);
    });
  }
  testWidgets('current running model stays distinct from next-turn selection',
      (tester) async {
    final api = ConversationFixtureApi()..running = true;
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    expect(find.text('Odessy is online'), findsNothing);
    expect(find.text('Active model: local'), findsOneWidget);
    expect(find.text('Next-turn model'), findsNothing);
    expect(find.byTooltip('Choose model for the next message'), findsOneWidget);
    expect(find.byTooltip('Stop current turn'), findsOneWidget);
    final composer = find.byKey(const Key('composer'));
    expect(tester.widget<TextField>(composer).enabled, isNot(false));
    await tester.enterText(composer, 'Next draft');
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    await tester.pump();
    expect(api.sends, 0);
    expect(tester.widget<TextField>(composer).controller!.text, 'Next draft\n');
  });

  for (final (name, brightness, trojan) in [
    ('Odyssey', Brightness.dark, false),
    ('Trojan', Brightness.dark, true),
    ('Marble', Brightness.light, false),
  ]) {
    testWidgets('$name composer status uses the palette signal colors',
        (tester) async {
      final api = ConversationFixtureApi();
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c,
          brightness: brightness, trojan: trojan);

      final theme = odessyTheme(brightness, trojan: trojan);
      void expectStatus(String label, Color color) {
        final text = tester.widget<Text>(find.text(label));
        expect(text.style?.color, color);
        final colorLuminance = color.computeLuminance();
        final baseLuminance = theme.colorScheme.surface.computeLuminance();
        final (light, dark) = colorLuminance > baseLuminance
            ? (colorLuminance, baseLuminance)
            : (baseLuminance, colorLuminance);
        expect((light + .05) / (dark + .05), greaterThanOrEqualTo(4.5));
      }

      expectStatus('Ready', theme.voyageSuccess);
      api.running = true;
      await c.refresh();
      await tester.pump();
      expectStatus('Working', theme.voyagePrimaryText);

      api.pending = [interactionFixture()];
      await c.refresh();
      await tester.pump();
      expectStatus('Waiting for you', theme.voyageHighlight);

      api
        ..pending = []
        ..running = false
        ..failSend = true;
      await c.refresh();
      await c.send('Simulated request');
      await tester.pump();
      expectStatus('Failed', theme.colorScheme.error);
    });
  }

  for (final reduceMotion in [false, true]) {
    testWidgets(
        'activity wave only accompanies active work (reduce motion: $reduceMotion)',
        (tester) async {
      final api = ConversationFixtureApi();
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c, reduceMotion: reduceMotion);
      final track = find.byKey(const Key('conversation-activity-track'));
      final status = find.text('Working on your request…');
      expect(track, findsNothing);
      expect(status, findsNothing);

      api.running = true;
      await c.refresh();
      await tester.pump();
      expect(track, findsOneWidget);
      expect(status, findsOneWidget);
      BoxDecoration decoration() =>
          tester.widget<DecoratedBox>(track).decoration as BoxDecoration;
      final before = decoration().gradient;
      await tester.pump(const Duration(milliseconds: 500));
      expect(
          decoration().gradient, reduceMotion ? equals(before) : isNot(before));

      api.pending = [interactionFixture()];
      await c.refresh();
      await tester.pump();
      expect(track, findsNothing);
      expect(status, findsNothing);

      api.pending = [];
      await c.refresh();
      await tester.pump();
      expect(track, findsOneWidget);

      api.running = false;
      await c.refresh();
      await tester.pumpAndSettle();
      expect(track, findsNothing);
      expect(status, findsNothing);
    });
  }

  testWidgets('model picker shows provider metadata but keeps profile identity',
      (tester) async {
    final c = DesktopSession(MetadataApi());
    addTearDown(c.dispose);
    await c.start();
    c.session = Session('demo', selectedProfile: 'current');
    await mountConversation(tester, c);
    expect(find.text('deepseek-flash · deepseek (current)'), findsOneWidget);
    final item = tester.widget<DropdownMenuItem<String>>(
        find.byType(DropdownMenuItem<String>).first);
    expect(item.value, 'current');
  });

  testWidgets('Odessy uses the boat in navigation and assistant messages',
      (tester) async {
    final api = ConversationFixtureApi()
      ..messages = [const ChatMessage('assistant', 'Hello')];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c,
        body: Row(children: [
          SizedBox(
              width: 240,
              child: DeviceSidebar(
                  hosts: const [],
                  onInspect: (_) {},
                  onConversation: () {},
                  onSettings: () {})),
          Expanded(child: ConversationPage(controller: c)),
        ]));
    expect(find.byType(PixelBoat), findsNWidgets(2));
  });

  testWidgets('offline empty session shows recovery instead of example prompts',
      (tester) async {
    final c = DesktopSession(ConversationFixtureApi());
    addTearDown(c.dispose);
    await mountConversation(tester, c);
    expect(find.text('Service offline'), findsOneWidget);
    expect(find.text('Refresh session'), findsOneWidget);
    expect(find.text('What would you like to work on?'), findsNothing);
    expect(find.text('Plan my next task'), findsNothing);
  });

  testWidgets('assistant lists are readable while full copy keeps source',
      (tester) async {
    const source = 'Tasks:\n- First item\n* Second item\n2. Third item';
    final api = ConversationFixtureApi()
      ..messages = [const ChatMessage('assistant', source)];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    String? copied;
    tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') {
        copied = (call.arguments as Map)['text'];
      }
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));
    await mountConversation(tester, c);
    await tester.pumpAndSettle();
    expect(find.text('Tasks:\n• First item\n• Second item\n2. Third item'),
        findsOneWidget);
    await tester.tap(find.byTooltip('Copy message'));
    await tester.pumpAndSettle();
    expect(copied, source);
  });

  for (final (name, brightness, trojan) in [
    ('Odyssey', Brightness.dark, false),
    ('Trojan', Brightness.dark, true),
    ('Marble', Brightness.light, false),
  ]) {
    testWidgets('$name assistant headings and lists use plain body typography',
        (tester) async {
      const source = '# Voyage report\n## Conditions\nOrdinary prose.\n'
          '### Checklist\n1. Inspect the deck.\n'
          '\x60\x60\x60text\n# Literal heading in code\n\x60\x60\x60';
      final api = ConversationFixtureApi()
        ..messages = [const ChatMessage('assistant', source)];
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      String? copied;
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') {
          copied = (call.arguments as Map)['text'];
        }
        return null;
      });
      addTearDown(() =>
          messenger.setMockMethodCallHandler(SystemChannels.platform, null));
      await mountConversation(tester, c,
          brightness: brightness, trojan: trojan);
      await tester.pumpAndSettle();

      final articleFinder = find.text(
          'Voyage report\nConditions\nOrdinary prose.\nChecklist\n1. Inspect the deck.\n');
      final article = tester.widget<Text>(articleFinder);
      final spans = (article.textSpan! as TextSpan).children!.cast<TextSpan>();
      TextStyle? styleFor(String label) =>
          spans.singleWhere((span) => span.text == label).style;
      final theme = Theme.of(tester.element(articleFinder));
      final body =
          theme.textTheme.bodyMedium?.copyWith(height: 1.7, letterSpacing: .2);
      for (final label in ['Voyage report', 'Conditions', 'Checklist', '1.']) {
        expect(styleFor(label), body);
      }
      expect(article.style, body);
      expect(find.text('# Literal heading in code\n'), findsOneWidget);
      await tester.tap(find.byTooltip('Copy message'));
      expect(copied, source);
    });
  }

  testWidgets('assistant code blocks copy exact code and preserve message copy',
      (tester) async {
    const source = 'Example <script>:\n'
        '\x60\x60\x60dart\nfinal value = 42;\n\x60\x60\x60\n'
        'More text\n~~~~text\nhello\n~~~~\n'
        'Unfinished:\n\x60\x60\x60python\nprint(1)';
    final api = ConversationFixtureApi()
      ..messages = [const ChatMessage('assistant', source)];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    String? copied;
    tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') {
        copied = (call.arguments as Map)['text'];
      }
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));
    await mountConversation(tester, c);
    await tester.pumpAndSettle();
    expect(find.text('Example <script>:\n'), findsOneWidget);
    expect(find.text('dart'), findsOneWidget);
    expect(find.text('text'), findsOneWidget);
    expect(find.textContaining('Unfinished:'), findsOneWidget);
    expect(find.byTooltip('Copy code'), findsNWidgets(2));
    await tester.tap(find.byTooltip('Copy code').first);
    await tester.pumpAndSettle();
    expect(copied, 'final value = 42;\n');
    await tester.tap(find.byTooltip('Copy message'));
    await tester.pumpAndSettle();
    expect(copied, source);
  });

  testWidgets('long code lines remain accessible in a narrow window',
      (tester) async {
    final code = 'x' * 300;
    final source = '\x60\x60\x60\n$code\n\x60\x60\x60';
    final api = ConversationFixtureApi()
      ..messages = [ChatMessage('assistant', source)];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c, size: const Size(360, 900), scale: 1.3);
    await tester.pumpAndSettle();
    expect(find.text('Code'), findsOneWidget);
    expect(find.text('$code\n'), findsOneWidget);
    expect(find.byTooltip('Copy code').hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('unclosed fences remain literal and shorter fences stay in code',
      (tester) async {
    const open = 'A partial response:\n\x60\x60\x60dart\nprint(1)';
    const fenced =
        '\x60\x60\x60\x60text\nline one\n\x60\x60\x60\nline two\n\x60\x60\x60\x60';
    final api = ConversationFixtureApi()
      ..messages = [
        const ChatMessage('assistant', open),
        const ChatMessage('assistant', fenced)
      ];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    await tester.pumpAndSettle();
    expect(find.text(open), findsOneWidget);
    expect(find.text('line one\n\x60\x60\x60\nline two\n'), findsOneWidget);
    expect(find.byTooltip('Copy code'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('session details are available on demand', (tester) async {
    final c = DesktopSession(ConversationFixtureApi());
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c,
        body: Center(child: ConversationSessionMenu(controller: c)));
    expect(find.textContaining('Coordinator:'), findsNothing);
    await tester.tap(find.byTooltip('Chat options'));
    await tester.pumpAndSettle();
    expect(find.text('Refresh session'), findsOneWidget);
    await tester.tap(find.text('Session details'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Coordinator:'), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Coordinator:'), findsNothing);
  });

  testWidgets('voice options stay accessible and active playback can stop',
      (tester) async {
    final api = AudioApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    final voice = VoiceController(c);
    addTearDown(voice.dispose);
    await voice.refresh();
    await mountConversation(tester, c,
        body: ConversationPage(controller: c, voice: voice));
    expect(find.text('Check voice availability'), findsNothing);
    await tester.tap(find.byTooltip('Voice options'));
    await tester.pumpAndSettle();
    expect(find.text('Check voice availability'), findsOneWidget);
    expect(find.text('Test speech output'), findsOneWidget);
    await tester.tapAt(const Offset(5, 5));
    await tester.pumpAndSettle();
    api.state = 'speaking';
    await voice.refresh();
    await tester.pump();
    expect(find.text('Audio: speaking'), findsNothing);
    expect(find.byTooltip('Stop playback'), findsOneWidget);
    await tester.tap(find.byTooltip('Stop playback'));
    await tester.pumpAndSettle();
    expect(api.commands, contains('stop_playback'));
    expect(tester.takeException(), isNull);
  });

  testWidgets('wake listening can stop while voice options are closed',
      (tester) async {
    final api = AudioApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    final voice = VoiceController(c);
    addTearDown(voice.dispose);
    await voice.refresh();
    voice.snapshot = VoiceSnapshot.fromJson({
      'supported': true,
      'state': 'idle',
      'mode': 'wake',
    });
    await mountConversation(tester, c,
        body: ConversationPage(controller: c, voice: voice));
    expect(find.text('Check voice availability'), findsNothing);
    expect(find.text('Wake listening'), findsNothing);
    expect(find.byTooltip('Stop wake listening'), findsOneWidget);
    await tester.tap(find.byTooltip('Stop wake listening'));
    await tester.pumpAndSettle();
    expect(api.commands, contains('disable_wake'));
  });

  for (final (width, scale) in [(800.0, 1.0), (360.0, 1.6)]) {
    testWidgets(
        'voice stop icons share the composer status row at $width ($scale×)',
        (tester) async {
      await (FontLoader('OdessyJakarta')
            ..addFont(rootBundle.load('assets/fonts/plus-jakarta-sans.ttf')))
          .load();
      final api = AudioApi()..state = 'speaking';
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      final voice = VoiceController(c);
      addTearDown(voice.dispose);
      await voice.refresh();
      voice.snapshot = VoiceSnapshot.fromJson({
        'supported': true,
        'state': 'speaking',
        'mode': 'wake',
      });
      await mountConversation(tester, c,
          size: Size(width, 900),
          scale: scale,
          body: ConversationPage(controller: c, voice: voice));
      final status = find.byKey(const Key('composer-status'));
      final actions = find.byKey(const Key('composer-voice-actions'));
      expect(find.descendant(of: status, matching: actions), findsOneWidget);
      expect(find.text('Wake listening'), findsNothing);
      expect(find.text('Audio: speaking'), findsNothing);

      final semantics = tester.ensureSemantics();
      try {
        await tester.pump();
        final bounds = tester.getRect(status);
        final actionBounds = tester.getRect(actions);
        expect(actionBounds.left, greaterThanOrEqualTo(bounds.left));
        expect(actionBounds.right, lessThanOrEqualTo(bounds.right));
        for (final (caption, tooltip, glyph) in [
          ('Stop wake', 'Stop wake listening', Icons.hearing_outlined),
          ('Stop playback', 'Stop playback', Icons.stop),
        ]) {
          final button = find.descendant(
            of: actions,
            matching: find.widgetWithText(OutlinedButton, caption),
          );
          final surface = find.descendant(
            of: button,
            matching: find.byType(Material),
          );
          final shape =
              tester.widget<Material>(surface).shape! as OutlinedBorder;
          expect(shape.side.style, BorderStyle.solid);
          expect(shape.side.width, greaterThan(0));
          expect(find.byTooltip(tooltip), findsOneWidget);
          expect(tester.getSize(find.byIcon(glyph)), const Size.square(12));
          expect(tester.getSize(button).shortestSide, greaterThanOrEqualTo(48));
          expect(tester.getCenter(button).dy, actionBounds.center.dy);
          expect(tester.getSemantics(button).getSemanticsData().label, tooltip);
        }
        if (width == 800) {
          expect(
              tester.getCenter(find.text('Ready')).dy, actionBounds.center.dy);
        }
      } finally {
        semantics.dispose();
      }
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('recording status and cancel remain visible with options closed',
      (tester) async {
    final api = AudioApi()..state = 'recording';
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    final voice = VoiceController(c);
    addTearDown(voice.dispose);
    await voice.refresh();
    await mountConversation(tester, c,
        body: ConversationPage(controller: c, voice: voice));
    expect(find.text('Audio: recording'), findsOneWidget);
    expect(
        find.byTooltip('Finish recording and submit speech'), findsOneWidget);
    await tester.tap(find.byTooltip('Cancel recording without submitting'));
    await tester.pumpAndSettle();
    expect(api.commands, contains('cancel_capture'));
  });

  for (final (error, expected) in [
    (
      'Ollama LFM API call failed: <urlopen error [WinError 10061] 连接被拒绝>',
      'Cannot connect to Ollama. Start the model service or choose another model in Settings.'
    ),
    (
      'Ollama API call failed (429): usage limit reached',
      'The model service reported a usage limit. Check the provider account or choose another model.'
    ),
    (
      'Ollama API call failed (404): model not found',
      'The selected model is unavailable. Check the model name and configure an available model in Settings.'
    ),
    (
      'Stop was not confirmed. Odessy service returned HTTP 500.',
      'Stop was not confirmed. Odessy service returned HTTP 500.'
    ),
  ]) {
    testWidgets('session notice retains actionable information: $error',
        (tester) async {
      final c = DesktopSession(ConversationFixtureApi());
      addTearDown(c.dispose);
      await c.start();
      c.error = error;
      var openedModels = false;
      await mountConversation(tester, c,
          body: ConversationPage(
              controller: c, onOpenModels: () => openedModels = true));
      expect(find.text(expected), findsOneWidget);
      if (expected != error) {
        expect(find.text(error), findsNothing);
        await tester.tap(find.text('Open model settings'));
        expect(openedModels, isTrue);
      } else {
        expect(find.text('Open model settings'), findsNothing);
      }
    });
  }

  for (final size in [const Size(1100, 1000), const Size(360, 900)]) {
    testWidgets('user messages fit their content and stay usable at $size',
        (tester) async {
      final api = ConversationFixtureApi()
        ..messages = [
          const ChatMessage('user', 'Hello'),
          ChatMessage('user', 'A long message with a URL: ${'x' * 200}'),
          const ChatMessage('assistant', 'Here is the response.'),
        ];
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c, size: size);
      await tester.pumpAndSettle();
      final bubbles = find.byKey(const Key('user-message-bubble'));
      expect(bubbles, findsNWidgets(2));
      final short = tester.getRect(bubbles.first);
      final long = tester.getRect(bubbles.last);
      expect(short.width, lessThan(long.width));
      expect(long.right, lessThanOrEqualTo(size.width));
      expect(short.right, closeTo(long.right, 1));
      expect(
          find.descendant(
              of: bubbles, matching: find.byTooltip('Copy message')),
          findsNothing);
      expect(find.byTooltip('Copy message'), findsAtLeastNWidgets(2));
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('new chat has one heading and no starter commands',
      (tester) async {
    final api = ConversationFixtureApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    expect(
        tester
            .widget<IconButton>(find.byKey(const Key('send-or-stop')))
            .onPressed,
        isNull);
    expect(find.text('What would you like to work on?'), findsOneWidget);
    expect(find.byType(ActionChip), findsNothing);
    expect(api.sends, 0);
  });

  testWidgets(
      'Enter submits once, Shift+Enter adds a line, composition cannot submit',
      (tester) async {
    final api = ConversationFixtureApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    final composer = find.byKey(const Key('composer'));
    await tester.enterText(composer, 'First line');
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    await tester.pump();
    expect(tester.widget<TextField>(composer).controller!.text, 'First line\n');
    expect(api.sends, 0);
    tester.testTextInput.updateEditingValue(const TextEditingValue(
        text: 'pending',
        selection: TextSelection.collapsed(offset: 7),
        composing: TextRange(start: 0, end: 7)));
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    expect(api.sends, 0);
    tester.testTextInput.updateEditingValue(const TextEditingValue(
        text: 'Ready to send', selection: TextSelection.collapsed(offset: 13)));
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(api.sends, 1);
    expect(api.messages.single.text, 'Ready to send');
    expect(tester.widget<TextField>(composer).controller!.text, isEmpty);
  });

  testWidgets(
      'failed send retains the draft and pending sends disable duplicates',
      (tester) async {
    final api = ConversationFixtureApi()
      ..failSend = true
      ..messages = List.generate(
          35, (i) => ChatMessage('assistant', 'Earlier message $i'));
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    final transcript = find.byKey(const Key('conversation-transcript'));
    final position = tester
        .state<ScrollableState>(find
            .descendant(of: transcript, matching: find.byType(Scrollable))
            .first)
        .position;
    position.jumpTo(position.maxScrollExtent);
    await tester.pumpAndSettle();
    final composer = find.byKey(const Key('composer'));
    await tester.enterText(composer, 'Keep this draft');
    await tester.pump();
    await tester.tap(find.byTooltip('Send message'));
    await tester.pumpAndSettle();
    expect(
        tester.widget<TextField>(composer).controller!.text, 'Keep this draft');
    final notice = find.text('Session needs attention');
    expect(notice.hitTestable(), findsOneWidget);
    expect(tester.getRect(notice).top,
        greaterThanOrEqualTo(tester.getRect(transcript).bottom));
    api.failSend = false;
    api.sendGate = Completer<void>();
    await tester.tap(find.byTooltip('Send message'));
    await tester.pump();
    expect(
        tester
            .widget<IconButton>(find.byKey(const Key('send-or-stop')))
            .onPressed,
        isNull);
    api.sendGate!.complete();
    await tester.pumpAndSettle();
    expect(api.sends, 2);
  });

  testWidgets('roles, literal message content and copying preserve source text',
      (tester) async {
    const literal = '<script>example</script>\n```dart\nprint(1);\n```';
    final api = ConversationFixtureApi()
      ..messages = [
        const ChatMessage('tool', literal),
        const ChatMessage('system', 'Service notice')
      ];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    String? copied;
    tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') {
        copied = (call.arguments as Map)['text'];
      }
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));
    await mountConversation(tester, c);
    expect(find.text('Tool output'), findsOneWidget);
    expect(find.text('System'), findsOneWidget);
    expect(find.text(literal), findsOneWidget);
    await tester.tap(find.byTooltip('Copy message').first);
    await tester.pumpAndSettle();
    expect(copied, literal);
  });

  testWidgets(
      'activity exposes complete payload without inferring tool success',
      (tester) async {
    final api = ConversationFixtureApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    final events = List.generate(
        15, (i) => SessionEvent(i + 1, 'progress', {'message': 'step $i'}));
    events.add(SessionEvent(16, 'result', {
      'tool_request': {
        'name': 'git.diff',
        'arguments': {'path': 'README.md'}
      },
      'tool_result': {'error': 'Permission denied'},
    }));
    await mountConversation(tester, c,
        body: SingleChildScrollView(child: SessionActivity(events: events)));
    await tester.tap(find.text('Activity & provenance'));
    await tester.pumpAndSettle();
    expect(find.text('Latest 12 of 16 available events'), findsOneWidget);
    await tester.tap(find.text('Turn result'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Permission denied'), findsOneWidget);
    expect(find.text('Completed'), findsNothing);
    expect(find.text('Read-only'), findsNothing);
  });

  testWidgets('service cost event is visible in activity', (tester) async {
    final api = ConversationFixtureApi()
      ..activity = [
        SessionEvent(1, 'cost', {
          'total': {'calls': 1, 'prompt': 27, 'cached': 3, 'completion': 5},
          'total_cost': null,
        })
      ];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c,
        body: SingleChildScrollView(
            child: SessionActivity(events: c.session!.events)));
    await tester.tap(find.text('Activity & provenance'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('API usage and estimated cost'));
    await tester.pumpAndSettle();
    expect(find.text('Input tokens: 27'), findsOneWidget);
    expect(find.text('Estimated total: Not reported'), findsOneWidget);
  });

  testWidgets(
      'new messages preserve reading position and latest action follows them',
      (tester) async {
    final api = ConversationFixtureApi()
      ..messages = List.generate(
          35,
          (i) => ChatMessage(
              'assistant', 'Message $i: ${'workspace detail ' * 12}'));
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c, size: const Size(1000, 700));
    final transcript = find.byKey(const Key('conversation-transcript'));
    final position = tester
        .state<ScrollableState>(find
            .descendant(of: transcript, matching: find.byType(Scrollable))
            .first)
        .position;
    position.jumpTo(300);
    await tester.pump();
    final before = position.pixels;
    api.messages = [
      ...api.messages,
      const ChatMessage('assistant', 'A new update')
    ];
    await c.refresh();
    await tester.pumpAndSettle();
    expect(position.pixels, closeTo(before, 1));
    await tester.tap(find.text('Latest messages'));
    await tester.pumpAndSettle();
    expect(position.extentAfter, lessThan(1));
  });

  for (final action in ['Reject', 'Allow once']) {
    testWidgets('$action binds to the displayed authoritative request',
        (tester) async {
      final api = ConversationFixtureApi()..pending = [interactionFixture()];
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      await mountConversation(tester, c);
      expect(
          find.text('Allow this exact workspace inspection?'), findsOneWidget);
      expect(find.text('Untrusted summary'), findsNothing);
      expect(find.textContaining('git diff --stat'), findsOneWidget);
      final button = find.text(action);
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(api.approvals, 1);
      expect(api.approved, action == 'Allow once');
      expect(api.requestId, 'request-1');
      expect(api.responseSession, 'demo');
      expect(api.answers, 0);
    });
  }

  for (final mode in [
    'expired',
    'channel',
    'offline',
    'stale',
    'busy',
    'stopping'
  ]) {
    testWidgets('$mode interactions cannot authorize', (tester) async {
      final api = ConversationFixtureApi()
        ..pending = [
          interactionFixture(
              expiry: mode == 'expired' ? 1 : null,
              channels: mode == 'channel' ? ['cli'] : ['authenticated_ui'])
        ];
      final c = DesktopSession(api);
      addTearDown(c.dispose);
      await c.start();
      final entry = c.session!.pending.single;
      if (mode == 'offline') c.connected = false;
      if (mode == 'busy') c.busy = true;
      if (mode == 'stopping') c.stopping = true;
      if (mode == 'stale') c.session = Session('demo');
      await mountConversation(tester, c,
          body: SingleChildScrollView(
              child: InteractionCard(entry: entry, controller: c)));
      expect(
          tester
              .widget<FilledButton>(
                  find.widgetWithText(FilledButton, 'Allow once'))
              .onPressed,
          isNull);
      expect(
          tester
              .widget<OutlinedButton>(
                  find.widgetWithText(OutlinedButton, 'Reject'))
              .onPressed,
          isNull);
      expect(api.approvals, 0);
    });
  }

  testWidgets(
      'a question response supplies information without granting approval',
      (tester) async {
    final api = ConversationFixtureApi()
      ..pending = [interactionFixture(kind: 'question')];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    expect(find.text('Allow once'), findsNothing);
    final submit = find.widgetWithText(FilledButton, 'Answer');
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);
    final answer = find.widgetWithText(TextField, 'Your answer');
    await tester.ensureVisible(answer);
    await tester.enterText(answer, '  Another folder  ');
    await tester.pump();
    await tester.ensureVisible(submit);
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(api.answers, 1);
    expect(api.response, 'Another folder');
    expect(api.approvals, 0);
  });

  testWidgets(
      'reused question IDs clear drafts when authoritative content changes',
      (tester) async {
    final api = ConversationFixtureApi()
      ..pending = [interactionFixture(kind: 'question')];
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    await mountConversation(tester, c);
    final answer = find.widgetWithText(TextField, 'Your answer');
    await tester.ensureVisible(answer);
    await tester.enterText(answer, 'Old request draft');
    await c.refresh();
    await tester.pump();
    expect(
        tester.widget<TextField>(answer).controller!.text, 'Old request draft');
    api.pending = [
      {...api.pending.single, 'question': 'Which new workspace?'}
    ];
    await c.refresh();
    await tester.pump();
    expect(tester.widget<TextField>(answer).controller!.text, isEmpty);
    expect(api.answers, 0);
  });

  for (final brightness in Brightness.values) {
    for (final kind in ['approval', 'question']) {
      testWidgets('$kind fits narrow large-text $brightness', (tester) async {
        final api = ConversationFixtureApi()
          ..pending = [interactionFixture(kind: kind)];
        final c = DesktopSession(api);
        addTearDown(c.dispose);
        await c.start();
        await mountConversation(tester, c,
            size: const Size(360, 640), scale: 2, brightness: brightness);
        await tester.pumpAndSettle();
        final action = find.text(kind == 'approval' ? 'Allow once' : 'Answer');
        await tester.ensureVisible(action);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      });
    }
  }
}
