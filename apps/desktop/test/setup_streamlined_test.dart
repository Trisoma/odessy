import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/setup/setup_application.dart';

import 'setup_flow_fakes.dart';
import 'setup_usability_test.dart' show FakeAck, FakePicker;

class MissingVoiceWheelsBackend extends FlowBackend {
  @override
  Future<SetupReply> execute(SetupRequest request) async {
    if (request.parameters['action'] == 'voice-python-install' &&
        FlowBackend.featuresOf(request).contains('voice')) {
      requests.add(request);
      throw StateError('Voice wheels have not been downloaded');
    }
    return super.execute(request);
  }
}

class DelayedWakeProgressBackend extends FlowBackend {
  final progress = Completer<SetupReply>();
  SetupRequest? progressRequest;

  @override
  Future<SetupReply> execute(SetupRequest request) {
    if (request.id.startsWith('wake-progress-')) {
      progressRequest = request;
      return progress.future;
    }
    return super.execute(request);
  }
}

/// Drives the packaged setup surface the way a person would: continue, continue,
/// continue. The review is expected to have run by the time the third tap settles.
Future<void> _openReview(WidgetTester tester, FlowBackend backend) async {
  await tester.pumpWidget(SetupApplication(
      mode: 'setup',
      backendFactory: () => backend,
      picker: FakePicker(),
      acknowledgement: FakeAck(true),
      onExit: () async {}));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  for (var tap = 0; tap < 3; tap++) {
    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
  }
}

int _reviews(FlowBackend backend) => backend.requests
    .where((request) => request.parameters['action'] == 'package-review')
    .length;

/// Opens the model-and-voice step without going on to the review.
Future<void> _openVoiceStep(WidgetTester tester, FlowBackend backend,
    {bool kokoro = true}) async {
  await tester.pumpWidget(SetupApplication(
      mode: 'setup',
      backendFactory: () => backend,
      picker: FakePicker(),
      acknowledgement: FakeAck(true),
      onExit: () async {}));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  for (var tap = 0; tap < 2; tap++) {
    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
  }
  if (kokoro) {
    final selector = find.byKey(const Key('setup-tts-provider'));
    await tester.ensureVisible(selector);
    await tester.tap(selector);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Kokoro').last);
    await tester.pumpAndSettle();
  }
}

void main() {
  testWidgets('first install persists detected speech and wake automatically',
      (tester) async {
    final backend = FlowBackend()
      ..detectedVoice = {
        'tts_provider': 'piper',
        'whisper_bin': 'C:/voice/whisper-cli.exe',
        'whisper_model': 'C:/voice/ggml-base.bin',
        'tts_executable': 'C:/voice/piper.exe',
        'tts_model': 'C:/voice/en.onnx',
        'wake_model': 'C:/voice/hey_odessy.onnx',
      };
    await _openReview(tester, backend);
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 90; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final install = backend.requests.singleWhere(
        (request) => request.parameters['action'] == 'package-install');
    expect((install.parameters['selection'] as Map)['voice'], {
      ...backend.detectedVoice,
      'enabled': true,
    });
    expect(
        backend.requests.any((request) =>
            request.parameters['action'] == 'voice-install' &&
            request.parameters['support_only'] == true),
        isTrue);
    expect(backend.voiceDependenciesInstalled, isTrue);
    expect(backend.wakeDependenciesInstalled, isTrue);
  });

  testWidgets('first install saves partial speech and keeps voice on',
      (tester) async {
    final backend = FlowBackend()
      ..detectedVoice = {'whisper_model': 'C:/voice/ggml-base.bin'};
    await _openReview(tester, backend);
    final review = backend.requests.lastWhere(
        (request) => request.parameters['action'] == 'package-review');
    expect((review.parameters['selection'] as Map)['voice'], {
      'enabled': true,
      'tts_provider': 'piper',
      'whisper_model': 'C:/voice/ggml-base.bin',
    });
  });
  for (final failure in ['dependencies', 'model-load']) {
    testWidgets('Piper $failure failure stays disabled and offers retry',
        (tester) async {
      final backend = failure == 'dependencies'
          ? MissingVoiceWheelsBackend()
          : (FlowBackend()..piperModelLoads = false);
      await _openVoiceStep(tester, backend, kokoro: false);
      await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
      await tester.tap(find.byKey(const Key('setup-voice-download')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Continue'));
      await tester.tap(find.text('Continue'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Install'));
      for (var i = 0; i < 90; i++) {
        await tester.pump(const Duration(milliseconds: 50));
      }
      expect(
          backend.requests.where(
              (r) => r.parameters['action'] == 'package-voice-configure'),
          isEmpty);
      expect(find.text('Install speech dependencies'), findsOneWidget);
      expect(
          find.textContaining(
              'components and their Python dependencies are installed'),
          findsNothing);
    });
  }
  testWidgets('Piper retry cannot reuse a previous ready status',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'package-voice-configure'}
      ..failureReason = 'configuration conflict';
    await _openVoiceStep(tester, backend, kokoro: false);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 90; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    backend.failActions = {'voice-status'};
    backend.failureReason = 'status unavailable';
    await tester.ensureVisible(find.text('Install speech dependencies'));
    await tester.tap(find.text('Install speech dependencies'));
    for (var i = 0; i < 40; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-voice-configure')
            .length,
        1);
    expect(find.textContaining('Speech configuration was not activated'),
        findsOneWidget);
  });

  testWidgets('Piper configuration failure never claims speech is installed',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'package-voice-configure'}
      ..failureReason = 'Configuration could not be saved';
    await _openVoiceStep(tester, backend, kokoro: false);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 90; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.textContaining('Speech configuration was not activated'),
        findsOneWidget);
    expect(
        find.textContaining(
            'components and their Python dependencies are installed'),
        findsNothing);
    expect(find.text('Install speech dependencies'), findsOneWidget);
    backend.failActions = {};
    backend.failureReason = '';
    await tester.ensureVisible(find.text('Install speech dependencies'));
    await tester.tap(find.text('Install speech dependencies'));
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-voice-configure')
            .length,
        2);
    expect(find.textContaining('Speech configuration was not activated'),
        findsNothing);
  });

  testWidgets(
      'fresh Piper downloads install and configure without existing paths',
      (tester) async {
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend, kokoro: false);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Continue'));
    expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Continue'))
            .onPressed,
        isNotNull);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 90; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final install = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'voice-python-install');
    expect(install.parameters['tts_provider'], 'piper');
    final saved = backend.requests
        .lastWhere((r) => r.parameters['action'] == 'package-voice-configure');
    final initial = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'package-install');
    expect(
        ((initial.parameters['selection'] as Map)['voice'] as Map)['enabled'],
        isFalse);
    final audio = (saved.parameters['selection'] as Map)['voice'] as Map;
    expect(audio['enabled'], isTrue);
    expect(audio['tts_provider'], 'piper');
    expect(audio['tts_executable'],
        '${install.parameters['install_root']}\\versions\\${'a' * 32}\\Scripts\\python.exe');
    expect(audio['tts_model'], voicePath('en_US-ljspeech-medium.onnx'));
  });

  testWidgets(
      'cached downloads do not claim installed speech and zero size is honest',
      (tester) async {
    final backend = FlowBackend()..voiceInstalled = true;
    await _openVoiceStep(tester, backend, kokoro: false);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    await tester.pumpAndSettle();
    expect(find.textContaining('All voice components are already installed'),
        findsNothing);
    expect(find.textContaining('unknown size'), findsNothing);
    expect(find.textContaining('No downloads needed'), findsOneWidget);
    expect(find.textContaining('Cached files'), findsOneWidget);
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 90; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final actions =
        backend.requests.map((r) => r.parameters['action']).toList();
    expect(actions.indexOf('voice-python-install'),
        lessThan(actions.indexOf('package-voice-configure')));
  });

  testWidgets('Piper default saves external runtime and model without Kokoro',
      (tester) async {
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend, kokoro: false);
    expect(find.text('Piper (recommended for CPU)'), findsOneWidget);
    expect(
        tester
            .widget<SwitchListTile>(find.byKey(const Key('setup-voice-toggle')))
            .value,
        isTrue);
    for (final field in {
      'setup-whisper-bin': 'C:/voice/whisper.exe',
      'setup-whisper-model': 'C:/voice/whisper.bin',
      'setup-piper-executable': 'C:/piper/piper.exe',
      'setup-piper-model': 'C:/piper/en.onnx'
    }.entries) {
      final input = find.byKey(Key(field.key));
      await tester.ensureVisible(input);
      await tester.enterText(input, field.value);
    }
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('setup-kokoro-model')), findsNothing);
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    final review = backend.requests
        .lastWhere((r) => r.parameters['action'] == 'package-review');
    final voice = (review.parameters['selection'] as Map)['voice'] as Map;
    expect(voice['tts_provider'], 'piper');
    expect(voice['tts_executable'], 'C:/piper/piper.exe');
    expect(voice['tts_model'], 'C:/piper/en.onnx');
    expect(voice.containsKey('kokoro_model'), isFalse);
  });

  testWidgets('missing voice wheels do not block installed wake support',
      (tester) async {
    final backend = MissingVoiceWheelsBackend();
    await _openVoiceStep(tester, backend);
    expect(
        tester
            .widget<SwitchListTile>(find.byKey(const Key('setup-voice-toggle')))
            .value,
        isTrue);
    for (final field in {
      'setup-whisper-bin': 'C:/voice/whisper-cli.exe',
      'setup-whisper-model': 'C:/voice/whisper.bin',
      'setup-kokoro-model': 'C:/voice/kokoro.onnx',
      'setup-kokoro-voices': 'C:/voice/voices.bin',
    }.entries) {
      final input = find.byKey(Key(field.key));
      await tester.ensureVisible(input);
      await tester.enterText(input, field.value);
    }
    await _toggleWake(tester);
    await tester.ensureVisible(find.text('Continue'));
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 80; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(backend.wakeDependenciesInstalled, isTrue);
    expect(backend.voiceDependenciesInstalled, isFalse);
    expect(find.textContaining('Voice wheels have not been downloaded'),
        findsOneWidget);
    expect(find.text('Install speech dependencies'), findsOneWidget);
    expect(find.textContaining('Wake-word detection is ready'), findsOneWidget);
  });
  testWidgets('unrequested wake plan failures stay out of the review',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'voice-plan'}
      ..failureReason = 'wake manifest missing';
    await _openReview(tester, backend);
    expect(find.textContaining('wake manifest missing'), findsNothing);
    expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Install'))
            .onPressed,
        isNotNull);
  });

  testWidgets('execution role excludes an already installed wake model',
      (tester) async {
    final backend = FlowBackend()..wakeInstalled = true;
    await _openVoiceStep(tester, backend);
    await tester.tap(find.text('Back'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Custom setup'));
    await tester.tap(find.text('Custom setup'));
    await tester.pumpAndSettle();
    final role = find.byType(DropdownButtonFormField<String>);
    await tester.ensureVisible(role);
    await tester.tap(role);
    await tester.pumpAndSettle();
    await tester
        .tap(find.text('Execution node owned by another coordinator').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(find.text('Model installed'), findsNothing);
    await tester.tap(find.text('Install'));
    await tester.pumpAndSettle();
    final install = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'package-install');
    expect(
        (install.parameters['selection'] as Map).containsKey('voice'), isFalse);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'voice-python-install'),
        isEmpty);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'voice-install'),
        isEmpty);
  });

  testWidgets('wake download cancellation stops the pending runtime install',
      (tester) async {
    final backend = FlowBackend()..pendingWakeInstall = Completer();
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    await tester.pump();
    expect(find.text('Cancel installation'), findsOneWidget);
    await tester.tap(find.text('Cancel installation'));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(backend.pendingWakeInstall!.isCompleted, isTrue);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-install'),
        isEmpty);
  });

  testWidgets(
      'opting out of an existing wake model omits saved wake configuration and dependencies',
      (tester) async {
    final backend = FlowBackend()..wakeInstalled = true;
    await _openVoiceStep(tester, backend);
    final toggle = find.byKey(const Key('setup-wake-download'));
    expect(tester.widget<SwitchListTile>(toggle).value, isTrue);
    await tester.ensureVisible(toggle);
    await tester.tap(toggle);
    await tester.pump();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    await tester.pumpAndSettle();
    final install = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'package-install');
    final selection = install.parameters['selection'] as Map;
    expect((selection['voice'] as Map).containsKey('wake_model'), isFalse);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'voice-python-install'),
        isEmpty);
    expect(backend.wakeInstalled, isTrue,
        reason: 'opting out preserves downloaded files');
  });

  testWidgets('user can cancel an in-progress voice download', (tester) async {
    final backend = FlowBackend()..pendingVoiceInstall = Completer();
    await _openVoiceStep(tester, backend);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    await tester.tap(find.text('Install'));
    await tester.pump();
    expect(find.text('Cancel installation'), findsOneWidget);
    await tester.tap(find.text('Cancel installation'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(backend.pendingVoiceInstall!.isCompleted, isTrue);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-install'),
        isEmpty);
  });
  testWidgets('selected voice installs with Odessy after confirmation',
      (tester) async {
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('Download and install voice components'), findsNothing);
    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.textContaining('Voice components will be downloaded'),
        findsOneWidget);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'voice-install'),
        isEmpty);
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final actions =
        backend.requests.map((r) => r.parameters['action']).toList();
    expect(
        actions,
        containsAllInOrder([
          'voice-install',
          'package-review',
          'package-install',
          'voice-python-install'
        ]));
    final request = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'package-install');
    expect(
        (request.parameters['selection'] as Map)['voice']['enabled'], isTrue);
  });
  testWidgets('opening the review step generates the review by itself',
      (tester) async {
    final backend = FlowBackend();
    await _openReview(tester, backend);
    expect(_reviews(backend), 1);
    expect(find.text('Components'), findsOneWidget);
    expect(find.text('Recalculate this review'), findsOneWidget);
    expect(find.text('Review this installation'), findsNothing);
  });

  testWidgets('a failed review explains itself and offers a retry',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'package-review'}
      ..failureReason = 'the payload has no runtime component';
    await _openReview(tester, backend);
    expect(find.text('Review again'), findsOneWidget);
    expect(find.text('the payload has no runtime component'), findsOneWidget);
    expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Install'))
            .onPressed,
        isNull,
        reason: 'Install stays disabled without a reviewed plan');

    backend.failureReason = '';
    await tester.ensureVisible(find.text('Review again'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Review again'));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('Components'), findsOneWidget);
    expect(_reviews(backend), 2);
  });

  testWidgets(
      'editing an option invalidates the review and re-reviews on return',
      (tester) async {
    final backend = FlowBackend();
    await _openReview(tester, backend);
    const installKey = Key('setup-model-provider');

    await tester.tap(find.text('Back'));
    await tester.pump();
    await tester.tap(find.byKey(installKey));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Configure a model later').last);
    await tester.pumpAndSettle();

    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(_reviews(backend), 2,
        reason: 'the changed selection must produce a new review');
    expect(find.text('Install'), findsOneWidget);
  });

  testWidgets('a narrow window keeps navigation and errors reachable',
      (tester) async {
    tester.view.physicalSize = const Size(720, 540);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final backend = FlowBackend();
    await _openReview(tester, backend);
    expect(tester.takeException(), isNull);
    expect(find.text('Back'), findsOneWidget);
    expect(find.text('Install'), findsOneWidget);
    expect(find.text('Recalculate this review'), findsOneWidget);
  });

  testWidgets('nothing is offered when every component is already installed',
      (tester) async {
    // OpenClaw's setup checks act per case and ask nothing when there is nothing
    // to do; an installed voice folder must not offer a download again.
    final backend = FlowBackend()..voiceInstalled = true;
    await _openVoiceStep(tester, backend);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.textContaining('Cached files'), findsOneWidget);
    expect(find.text('Download and install voice components'), findsNothing);
  });

  testWidgets('a failed voice download allows retry without installing Odessy',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'voice-install'}
      ..failureReason = 'the connection was interrupted';
    await _openVoiceStep(tester, backend);
    await tester.ensureVisible(find.byKey(const Key('setup-voice-download')));
    await tester.tap(find.byKey(const Key('setup-voice-download')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 12; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(
        find.textContaining('the connection was interrupted'), findsOneWidget);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-install'),
        isEmpty);
    backend.failureReason = '';
    await tester.tap(find.text('Install'));
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'package-install'),
        hasLength(1));
    expect(backend.voiceDependenciesInstalled, isTrue);
  });

  testWidgets('large text keeps the voice controls visible and reachable',
      (tester) async {
    tester.view.physicalSize = const Size(720, 540);
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      tester.platformDispatcher.clearTextScaleFactorTestValue();
    });
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend);
    final overflow = tester.takeException();
    expect(overflow, isNull,
        reason:
            'no overflow with double-size text at 720x540: ${overflow is FlutterError ? overflow.toStringDeep() : overflow}');

    final toggle = find.byKey(const Key('setup-voice-download'));
    expect(toggle, findsOneWidget);
    expect(tester.widget<SwitchListTile>(toggle).onChanged, isNotNull,
        reason: 'the opt-in stays operable at large text');

    await tester.ensureVisible(toggle);
    await tester.pumpAndSettle();
    final before = FocusManager.instance.primaryFocus;
    for (var i = 0; i < 30; i++) {
      if (!identical(FocusManager.instance.primaryFocus, before)) break;
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.pump();
    }
    expect(identical(FocusManager.instance.primaryFocus, before), isFalse,
        reason: 'Tab must move focus through the setup surface');
  });

  testWidgets('the wake word is its own opt-in, with its own licence',
      (tester) async {
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend);
    final toggle = find.byKey(const Key('setup-wake-download'));
    expect(toggle, findsOneWidget);
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
    expect(find.text('Download and install the wake-word model'), findsNothing,
        reason: 'nothing is offered before the option is chosen');
    expect(find.textContaining('CC BY-NC-SA'), findsNothing,
        reason: 'the licence belongs with the choice, not ahead of it');

    await _toggleWake(tester);
    expect(find.textContaining('CC BY-NC-SA 4.0'), findsOneWidget);
    expect(find.textContaining('may not be used commercially'), findsOneWidget);
    expect(find.textContaining('1 MB'), findsWidgets,
        reason: 'the download size and licence travel with the component');
    expect(
        find.text('Download and install the wake-word model'), findsOneWidget);
    final request = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'voice-plan');
    expect(request.parameters['features'], ['wake'],
        reason:
            'choosing the wake word must not plan the voice components too');
  });

  testWidgets('the wake-word model is installed with the runtime when chosen',
      (tester) async {
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);

    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('Model will be installed with Odessy'), findsOneWidget);
    expect(find.textContaining('wake-word model will be downloaded'),
        findsOneWidget);
    expect(
        backend.requests
            .where((r) => r.parameters['action'] == 'voice-install'),
        isEmpty,
        reason: 'nothing is downloaded before the installation is confirmed');

    await tester.tap(find.text('Install'));
    for (var i = 0; i < 80; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final actions =
        backend.requests.map((r) => r.parameters['action']).toList();
    expect(
        actions,
        containsAllInOrder(
            ['voice-install', 'package-install', 'voice-python-install']));
    final install = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'voice-install');
    expect(install.parameters['features'], ['wake'],
        reason: 'the model request is bound to the wake feature only');
    expect(install.parameters['confirm'], 'voice-1');
    expect(backend.wakeInstalled, isTrue);
    expect(backend.wakeDependenciesInstalled, isTrue);
    expect(backend.voiceInstalled, isFalse,
        reason: 'the speech components were not selected');
    final dependencies = backend.requests
        .firstWhere((r) => r.parameters['action'] == 'voice-python-install');
    expect(dependencies.parameters['features'], ['wake']);
    expect(find.text('Wake word'), findsOneWidget);
    expect(
        find.textContaining(
            'The wake-word Python support is installed and importable'),
        findsOneWidget);
  });

  testWidgets('a late wake progress reply cannot overwrite installed readiness',
      (tester) async {
    final backend = DelayedWakeProgressBackend()
      ..pendingWakeInstall = Completer<SetupReply>();
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Install'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 650));
    expect(backend.progressRequest, isNotNull);

    final pending = backend.pendingWakeInstall!;
    final request = backend.requests.singleWhere(
        (request) => request.parameters['action'] == 'voice-install');
    backend.pendingWakeInstall = null;
    pending.complete(await backend.execute(request));
    for (var i = 0; i < 80; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final ready = find.textContaining(
        'The wake-word Python support is installed and importable');
    expect(ready, findsOneWidget);

    final dynamic setup = tester.state(find.byType(SetupApplication));
    final settledState = setup.wakeState;
    final id = backend.progressRequest!.id;
    backend.progress.complete(SetupReply.fromJson({
      'id': id,
      'status': 'ok',
      'result': {'severity': 'warning'},
    }, id));
    await tester.pump();
    expect(setup.wakeState, same(settledState));
    expect(ready, findsOneWidget);
  });

  testWidgets('a failed wake-word download offers a retry and an opt-out',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'voice-install'}
      ..failureReason = 'the connection was interrupted';
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    await _tapWakeDownload(tester);
    expect(
        find.textContaining('the connection was interrupted'), findsOneWidget);
    expect(find.textContaining('You can try again'), findsOneWidget);
    expect(find.text('Skip the wake word'), findsOneWidget);
    expect(backend.wakeInstalled, isFalse);

    // The same control retries, and a success clears the failure.
    backend.failureReason = '';
    await _tapWakeDownload(tester);
    expect(backend.wakeInstalled, isTrue);
    expect(find.textContaining('The wake-word model is installed'),
        findsOneWidget);
    expect(find.text('Skip the wake word'), findsNothing);
  });

  testWidgets('skipping a failed wake-word download keeps the installation',
      (tester) async {
    final backend = FlowBackend()
      ..failActions = {'voice-install'}
      ..failureReason = 'the connection was interrupted';
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    await _tapWakeDownload(tester);
    await tester.ensureVisible(find.text('Skip the wake word'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip the wake word'));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final toggle = tester
        .widget<SwitchListTile>(find.byKey(const Key('setup-wake-download')));
    expect(toggle.value, isFalse);
    expect(find.text('Download and install the wake-word model'), findsNothing);

    await tester.tap(find.text('Continue'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('Not installed'), findsOneWidget);
    expect(find.text('Install'), findsOneWidget,
        reason: 'skipping the wake word must not block the installation');
  });

  testWidgets('an installed wake-word model is reported, not offered again',
      (tester) async {
    final backend = FlowBackend()..wakeInstalled = true;
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    expect(find.textContaining('already installed'), findsWidgets);
    expect(find.text('Download and install the wake-word model'), findsNothing);
    expect(find.text('Install the wake-word model again'), findsNothing);
    expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Continue'))
            .onPressed,
        isNotNull,
        reason: 'an installed model must not strand the step without a toggle');
  });

  testWidgets('wake-word readiness waits for the package that loads the model',
      (tester) async {
    final backend = FlowBackend()..wakeInstalled = true;
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    expect(
        find.textContaining('openwakeword is not importable'), findsOneWidget,
        reason: 'a verified model on its own is not a working detector');
    expect(find.textContaining('Wake-word detection is ready'), findsNothing);
  });

  testWidgets('wake-word readiness is claimed once model and package are ready',
      (tester) async {
    final backend = FlowBackend()
      ..wakeInstalled = true
      ..wakeDependenciesInstalled = true;
    await _openVoiceStep(tester, backend);
    await _toggleWake(tester);
    expect(find.textContaining('Wake-word detection is ready'), findsOneWidget);
    expect(find.textContaining('not importable'), findsNothing);
  });

  testWidgets('large text keeps the wake-word controls visible and reachable',
      (tester) async {
    tester.view.physicalSize = const Size(720, 540);
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      tester.platformDispatcher.clearTextScaleFactorTestValue();
    });
    final backend = FlowBackend();
    await _openVoiceStep(tester, backend);
    final toggle = find.byKey(const Key('setup-wake-download'));
    await tester.ensureVisible(toggle);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(tester.widget<SwitchListTile>(toggle).onChanged, isNotNull);
    await tester.tap(toggle);
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    final overflow = tester.takeException();
    expect(overflow, isNull,
        reason:
            'no overflow with double-size text: ${overflow is FlutterError ? overflow.toStringDeep() : overflow}');
    final button = find.text('Download and install the wake-word model');
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(button, findsOneWidget);
  });
}

/// Chooses the wake-word option and waits for its plan.
Future<void> _toggleWake(WidgetTester tester) async {
  final toggle = find.byKey(const Key('setup-wake-download'));
  await tester.ensureVisible(toggle);
  await tester.pumpAndSettle();
  // An installed model arrives already chosen; tapping would switch it off.
  if (tester.widget<SwitchListTile>(toggle).value) return;
  await tester.tap(toggle);
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

/// Starts the wake-word download without settling: polling keeps frames coming.
Future<void> _tapWakeDownload(WidgetTester tester) async {
  final button = find.text('Download and install the wake-word model');
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  for (var i = 0; i < 20; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}
