import 'dart:async';
import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_desktop/features/setup/controllers/setup_controller.dart';
import 'package:odessy_desktop/features/setup/presentation/setup_wizard.dart';
import 'setup_controller_test.dart' show Backend;

void main() {
  testWidgets(
      'custom speech discovery fills generic fields without overwriting paths',
      (tester) async {
    final controller = SetupController(CustomDiscoveryBackend());
    controller.update({
      'role': 'combined',
      'voice': {
        'enabled': true,
        'tts_provider': 'custom_tts:factory',
        'tts_executable': 'keep-existing-command'
      }
    }, '/tmp/config.json');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SetupWizardPage(controller: controller, initialStep: 3))));
    await tester.pumpAndSettle();
    expect(
        tester
            .widget<TextField>(find.byKey(const ValueKey('setup-tts_model')))
            .controller!
            .text,
        '/tmp/custom-model.onnx');
    expect(
        tester
            .widget<TextField>(
                find.byKey(const ValueKey('setup-tts_executable')))
            .controller!
            .text,
        'keep-existing-command');
    await tester.pumpWidget(const SizedBox());
    controller.dispose();
  });

  testWidgets('saved custom speech provider remains selected', (tester) async {
    final controller = SetupController(Backend());
    controller.update({
      'role': 'combined',
      'voice': {
        'enabled': true,
        'tts_provider': 'my_speech:make_tts',
        'tts_executable': 'my-command'
      }
    }, '/tmp/config.json');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SetupWizardPage(controller: controller, initialStep: 3))));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Custom: my_speech:make_tts'), findsOneWidget);
    expect(controller.selection['voice']['tts_provider'], 'my_speech:make_tts');
    await tester.pumpWidget(const SizedBox());
    controller.dispose();
  });

  testWidgets(
      'successful navigation never cancels coordinator during activation',
      (tester) async {
    final backend = DelayedActivationBackend();
    final visible = ValueNotifier(true);
    var cancelled = false;
    final c = SetupController(backend, onConnect: (_) async {
      visible.value = false;
    }, onCancelConnect: () async {
      cancelled = true;
    });
    c.update({
      'role': 'combined',
      'model': {'provider': 'ollama', 'name': 'existing'}
    }, '/tmp/setup.json');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ValueListenableBuilder<bool>(
                valueListenable: visible,
                builder: (_, show, __) => show
                    ? SetupWizardPage(controller: c)
                    : const Text('Live conversation')))));
    await tester.pumpAndSettle();
    final operation = c.finish();
    await tester.pump();
    expect(find.text('Live conversation'), findsOneWidget);
    expect(cancelled, isFalse);
    expect(backend.cancelled, isFalse);
    backend.activation.complete();
    await operation;
    await tester.pumpWidget(const SizedBox());
    c.dispose();
    visible.dispose();
  });

  testWidgets('save connects automatically and details stay collapsed',
      (tester) async {
    final backend = Backend();
    var connected = false;
    final controller = SetupController(backend, onConnect: (_) async {
      connected = true;
    });
    controller.update({
      'role': 'combined',
      'model': {
        'provider': 'ollama',
        'name': 'existing',
        'endpoint': 'http://127.0.0.1:11434'
      }
    }, '/tmp/configuration.json');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: SetupWizardPage(controller: controller))));
    for (var index = 0; index < 5; index++) {
      await tester.ensureVisible(find.text('Continue'));
      await tester.tap(find.text('Continue'));
      await tester.pumpAndSettle();
    }
    expect(find.text('Review changes'), findsNothing);
    expect(find.text('Run diagnostics'), findsNothing);
    expect(find.textContaining('"plan_id"'), findsNothing);
    final save = find.widgetWithText(FilledButton, 'Save and connect');
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(backend.requests.last.operation, 'activate');
    expect(connected, isTrue);
    expect(find.text('Connected to your configured model'), findsOneWidget);
    controller.recoveryRequired = true;
    controller.notifyListeners();
    await tester.pump();
    final field = find.byKey(const ValueKey('setup-output'));
    expect(tester.widget<TextField>(field).enabled, isTrue);
    await tester.enterText(field, '/tmp/new.json');
    await tester.pumpAndSettle();
    expect(controller.output, '/tmp/new.json');
    await tester.pumpWidget(const SizedBox());
    controller.dispose();
  });

  for (final width in [480.0, 1200.0]) {
    testWidgets('Continue waits for voice discovery at $width px',
        (tester) async {
      tester.view.physicalSize = Size(width, 760);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final backend = DelayedVoiceDiscoveryBackend();
      final controller = SetupController(backend);
      controller.update({
        'role': 'combined',
        'voice': {'enabled': true}
      }, '/tmp/configuration.json');
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SetupWizardPage(controller: controller, initialStep: 3))));
      await tester.pump();
      final next = find.widgetWithText(FilledButton, 'Continue');
      await tester.ensureVisible(next);
      expect(tester.widget<FilledButton>(next).onPressed, isNull);
      backend.discovery.complete();
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(next).onPressed, isNotNull);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(find.textContaining('5 of 6'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      controller.dispose();
    });
  }

  testWidgets('advanced execution node skips model and voice setup',
      (tester) async {
    final controller = SetupController(Backend());
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: SetupWizardPage(controller: controller))));
    await tester.tap(find.text('Coordinator host + local execution'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Execution node only — advanced/headless').last);
    await tester.pumpAndSettle();
    for (var index = 0; index < 2; index++) {
      await tester.ensureVisible(find.text('Continue'));
      await tester.tap(find.text('Continue'));
      await tester.pumpAndSettle();
    }
    expect(
        find.text(
            'Execution nodes need no LLM. Model configuration is skipped.'),
        findsOneWidget);
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(
        find.text(
            'Execution nodes do not need speech models or microphone access.'),
        findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    controller.dispose();
  });
}

class DelayedVoiceDiscoveryBackend extends CustomDiscoveryBackend {
  final discovery = Completer<void>();

  @override
  Future<SetupReply> execute(SetupRequest request) async {
    if (request.operation == 'voice-discover') await discovery.future;
    return super.execute(request);
  }
}

class DelayedActivationBackend extends Backend {
  final activation = Completer<void>();
  @override
  Future<SetupReply> execute(SetupRequest request) async {
    if (request.operation == 'activate') await activation.future;
    return super.execute(request);
  }
}

class CustomDiscoveryBackend extends Backend {
  @override
  Future<SetupReply> execute(SetupRequest request) async {
    if (request.operation == 'voice-discover') {
      return SetupReply.fromJson({
        'id': request.id,
        'status': 'ok',
        'result': {
          'candidates': {
            'tts_model': ['/tmp/custom-model.onnx'],
            'tts_executable': ['do-not-overwrite']
          }
        }
      }, request.id);
    }
    return super.execute(request);
  }
}
