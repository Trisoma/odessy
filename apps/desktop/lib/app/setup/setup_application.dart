import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show AppExitResponse;

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../features/setup/controllers/installed_manage_controller.dart';
import '../../features/setup/controllers/package_setup_controller.dart';
import '../../features/setup/presentation/manage_page.dart';
import '../../features/setup/presentation/path_field.dart';
import '../../features/setup/presentation/setup_shell.dart';
import '../../features/setup/presentation/stage_list.dart';
import '../theme.dart';
import 'installed_startup.dart' show exitApp;
import 'launch_acknowledgement.dart';
import 'local_setup_backend.dart';
import 'native_picker.dart';
import 'platform_copy.dart';

String? installationMode(List<String> args) => args.contains('--installed')
    ? 'installed'
    : args.contains('--uninstall')
        ? 'uninstall'
        : args.contains('--setup')
            ? 'setup'
            : args.contains('--manage')
                ? 'manage'
                : null;

typedef SetupBackendFactory = SetupBackend Function();

/// Writes the bounded installation log to a user-chosen file. Kept here so
/// presentation never performs filesystem work.
Future<void> exportLines(String path, List<String> lines) async {
  final file = File(path);
  await file.parent.create(recursive: true);
  await file.writeAsString(lines.join('\n'), flush: true);
}

class SetupApplication extends StatefulWidget {
  const SetupApplication({
    super.key,
    required this.mode,
    this.payloadRoot = '',
    this.installRoot = '',
    this.backendFactory,
    this.picker = const UnavailablePicker(),
    this.acknowledgement,
    this.onExit,
  });

  final String mode, payloadRoot, installRoot;
  final SetupBackendFactory? backendFactory;
  final NativePicker picker;
  final LaunchAcknowledgement? acknowledgement;
  final Future<void> Function()? onExit;

  @override
  State<SetupApplication> createState() => _SetupApplicationState();
}

class _SetupApplicationState extends State<SetupApplication> {
  late final PackageSetupController controller;
  final location = TextEditingController();
  final model = TextEditingController();
  final endpoint = TextEditingController(text: 'http://127.0.0.1:11434');
  final credential = TextEditingController();
  final whisperBin = TextEditingController();
  final whisperModel = TextEditingController();
  final kokoroModel = TextEditingController();
  final kokoroVoices = TextEditingController();
  final piperExecutable = TextEditingController();
  final piperModel = TextEditingController();
  String ttsProvider = 'piper';
  bool _automaticVoiceVerified = false;

  int step = 0;
  String role = 'combined', provider = 'later';
  bool voice = true, customSetup = false, voiceDownloadRequested = false;
  bool voiceDownloaded = false;
  String? locationError;
  String launchError = '';
  bool launching = false;
  InstalledManageController? management;
  late final AppLifecycleListener lifecycle;
  bool _closing = false;
  int _operationGeneration = 0;
  bool _wakeChoiceEdited = false;
  bool _detectingVoice = false;
  bool _detectedSpeech = false;
  bool _voiceSupportAdmitted = false;
  String _detectedWakePath = '';
  Json _speechSupportPlan = const {};

  List<String> get _existingSupportFeatures => [
        if (_speechSelected && !voiceDownloadRequested) 'voice',
        if (_wakeSelected && _detectedWakePath.isNotEmpty) 'wake',
      ];

  bool get _working =>
      c.busy || installingVoice || installingWake || voiceDependenciesRunning;
  bool get _wakeSelected => role != 'execution' && wakeRequested;
  bool get _speechSelected =>
      role != 'execution' &&
      voice &&
      {..._sttPaths, ..._ttsPaths}.values.any((path) => path.isNotEmpty);

  Future<void> _cancelInstallation() async {
    _operationGeneration++;
    await c.cancel();
  }

  void _back() {
    _operationGeneration++;
    setState(() => step = step == 4 ? 3 : step - 1);
  }

  // Review runs by itself when the review step opens and again whenever an
  // option changes, so the user never has to press a separate button.
  bool reviewing = false;
  bool _reviewQueued = false;

  // Opt-in voice download. Absent plan means it was never asked for.
  Json voicePlan = const {};
  Json voiceState = const {};
  Json voiceDependencies = const {};
  bool voicePlanLoading = false, installingVoice = false;
  bool voiceDependenciesRunning = false;
  String voiceError = '', voiceNotice = '', voiceDependenciesError = '';
  Timer? _voicePoll;
  bool _voicePolling = false;
  double? voiceProgress;

  // The wake word is its own opt-in: a different model, a non-commercial
  // licence, and a directory outside the voice components.
  Json wakePlan = const {};
  Json wakeState = const {};
  bool wakeRequested = false, wakePlanLoading = false, installingWake = false;
  bool wakeInstalled = false;
  String wakeError = '', wakeNotice = '', wakeModelPath = '';
  Timer? _wakePoll;
  bool _wakePolling = false;
  double? wakeProgress;

  PackageSetupController get c => controller;

  /// The State's own context sits above the MaterialApp, so theme lookups here
  /// must use the same theme the surface is built with.
  ThemeData get _theme => odessyTheme(Brightness.dark);

  SetupBackend _newBackend() => (widget.backendFactory ??
      () => LocalSetupBackend(payloadRoot: widget.payloadRoot))();

  @override
  void initState() {
    super.initState();
    controller =
        PackageSetupController(_newBackend(), progressBackend: _newBackend());
    controller.addListener(_refresh);
    lifecycle = AppLifecycleListener(onExitRequested: () async {
      if (_working) {
        final keep = await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
                    title: const Text('Cancel and close setup?'),
                    content: const Text(
                        'Reopen setup to inspect interrupted work. Nothing is automatically repeated.'),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(ctx, true),
                          child: const Text('Keep open')),
                      TextButton(
                          onPressed: () => Navigator.pop(ctx, false),
                          child: const Text('Cancel and close')),
                    ]));
        if (keep != false) return AppExitResponse.cancel;
      }
      await _shutdown();
      return AppExitResponse.exit;
    });
    _load();
  }

  void _refresh() {
    if (mounted) setState(() {});
  }

  Future<void> _load() async {
    c.root = widget.installRoot;
    await c.run('context');
    if (!mounted) return;
    location.text = c.root;
    setState(() {});
    if (widget.mode == 'setup') {
      if (!c.existingInstallation) await _detectVoice();
      if (!mounted || _closing) return;
      _edit();
      await _refreshVoiceState();
      if (!mounted || _closing) return;
      await _refreshWakeState();
      if (!mounted || _closing) return;
      // Planned up front and offline: an already-installed model arrives chosen,
      // and the step must be able to carry on without a toggle to fetch a plan.
      await _loadWakePlan();
    }
    if (widget.mode == 'manage' || widget.mode == 'uninstall') {
      _openManagement(reviewUninstall: widget.mode == 'uninstall');
    }
  }

  Future<void> _detectVoice() async {
    setState(() => _detectingVoice = true);
    try {
      final result = await c.discoverVoice();
      if (!mounted || _closing) return;
      final recommended = result['recommended'];
      if (recommended is! Map) return;
      final fields = {
        'whisper_bin': whisperBin,
        'whisper_model': whisperModel,
        'kokoro_model': kokoroModel,
        'kokoro_voices': kokoroVoices,
        'tts_executable': piperExecutable,
        'tts_model': piperModel,
      };
      setState(() {
        for (final entry in fields.entries) {
          final value = recommended[entry.key];
          if (entry.value.text.isEmpty && value is String) {
            entry.value.text = value;
          }
        }
        if (recommended['tts_provider'] == 'kokoro') ttsProvider = 'kokoro';
        _detectedSpeech = _speechSelected;
        final wake = recommended['wake_model'];
        if (wake is String && wake.isNotEmpty) {
          _detectedWakePath = wake;
          wakeModelPath = wake;
          wakeInstalled = true;
          wakeRequested = true;
        }
      });
    } catch (_) {
      // A failed scan leaves the manual fields and the text setup available.
    } finally {
      if (mounted && !_closing) setState(() => _detectingVoice = false);
    }
  }

  Future<void> _shutdown() async {
    if (_closing) return;
    _closing = true;
    _operationGeneration++;
    await c.close();
    management?.dispose();
  }

  Future<void> _closeApplication() async {
    await _shutdown();
    final exit = widget.onExit;
    if (exit != null) {
      await exit();
      return;
    }
    // Setup owns no coordinator; closing it ends this process. The downloaded
    // setup file is left alone.
    exitApp();
  }

  bool get _voiceComplete =>
      whisperBin.text.trim().isNotEmpty &&
      whisperModel.text.trim().isNotEmpty &&
      (ttsProvider == 'piper'
          ? piperExecutable.text.trim().isNotEmpty &&
              piperModel.text.trim().isNotEmpty
          : kokoroModel.text.trim().isNotEmpty &&
              kokoroVoices.text.trim().isNotEmpty);

  Map<String, String> get _sttPaths => {
        'whisper_bin': whisperBin.text.trim(),
        'whisper_model': whisperModel.text.trim(),
      };

  Map<String, String> get _ttsPaths => ttsProvider == 'piper'
      ? {
          'tts_executable': piperExecutable.text.trim(),
          'tts_model': piperModel.text.trim(),
        }
      : {
          'kokoro_model': kokoroModel.text.trim(),
          'kokoro_voices': kokoroVoices.text.trim(),
        };

  bool get _modelIncomplete =>
      role != 'execution' &&
      provider != 'later' &&
      (model.text.trim().isEmpty || endpoint.text.trim().isEmpty);

  Json _selection() => {
        'role': role,
        if (role != 'execution' && provider != 'later')
          'model': {
            'provider': provider,
            'name': model.text.trim(),
            if (endpoint.text.trim().isNotEmpty)
              'endpoint': endpoint.text.trim(),
            if (credential.text.trim().isNotEmpty)
              'credential_env': credential.text.trim(),
          },
        if (role != 'execution')
          'voice': {
            'tts_provider': ttsProvider,
            'enabled': voice &&
                (ttsProvider != 'piper' ||
                    !voiceDownloadRequested ||
                    _automaticVoiceVerified),
            for (final entry in {..._sttPaths, ..._ttsPaths}.entries)
              if (entry.value.isNotEmpty) entry.key: entry.value,
            // Recorded only once the model exists, so the saved configuration
            // never points at a file that is not there.
            if (_wakeSelected && wakeModelPath.isNotEmpty)
              'wake_model': wakeModelPath,
          },
      };

  void _edit() {
    c.edit(destination: location.text, value: _selection());
    // Editing invalidates the reviewed plan. While the review step is showing,
    // it is regenerated immediately instead of leaving a stale page behind.
    if (step == 3) unawaited(_reviewNow());
  }

  Future<void> _reviewNow() async {
    if (c.busy || reviewing) {
      _reviewQueued = true;
      return;
    }
    setState(() => reviewing = true);
    try {
      _speechSupportPlan = const {};
      final features = _existingSupportFeatures;
      if (features.isNotEmpty) {
        try {
          _speechSupportPlan = await c.call('voice-plan', parameters: {
            'features': features,
            'tts_provider': ttsProvider,
            'support_only': true,
          });
        } catch (_) {
          // Setup can still save the components when support is unavailable.
        }
      }
      if (mounted && !_closing && step == 3) await c.run('package-review');
    } finally {
      if (mounted) {
        setState(() => reviewing = false);
        if (_reviewQueued) {
          _reviewQueued = false;
          if (step == 3 && c.review.isEmpty) unawaited(_reviewNow());
        }
      }
    }
  }

  Future<void> _loadVoicePlan() async {
    if (voicePlanLoading || c.busy) return;
    setState(() => voicePlanLoading = true);
    try {
      final value = await c.call('voice-plan', parameters: {
        'tts_provider': ttsProvider,
        'features': ['voice']
      });
      if (!mounted) return;
      setState(() {
        voicePlan = value;
        voiceError = '';
      });
    } catch (failure) {
      if (!mounted) return;
      setState(() => voiceError =
          'Voice downloads could not be checked: ${failure.toString().replaceFirst('Bad state: ', '')}');
    } finally {
      if (mounted) setState(() => voicePlanLoading = false);
    }
  }

  Future<Json?> _refreshVoiceState() async {
    final provider = ttsProvider;
    try {
      // The installation root lets the helper check the interpreter that will
      // actually import the voice modules, rather than guessing from files.
      final value = await c.call('voice-status', parameters: {
        'tts_provider': ttsProvider,
        'features': ['voice'],
        if (c.root.trim().isNotEmpty) 'install_root': c.root,
      });
      if (!mounted || _closing || provider != ttsProvider) return null;
      setState(() => voiceState = value);
      return value;
    } catch (_) {
      if (mounted && provider == ttsProvider) {
        setState(() => voiceState = const {});
      }
      return null;
    }
  }

  /// Install the downloaded Python voice packages into the installed runtime.
  ///
  /// This is the only step that needs an installation, so it runs after the
  /// installation completes and reports its own failure instead of blocking it.
  Future<void> _installVoiceDependencies() async {
    if (voiceDependenciesRunning || c.root.trim().isEmpty) return;
    final features = <String>[
      if (_speechSelected || (voiceDownloadRequested && role != 'execution'))
        'voice',
      if (_wakeSelected && wakeInstalled) 'wake',
    ];
    if (features.isEmpty) return;
    final generation = _operationGeneration;
    bool active() => mounted && !_closing && generation == _operationGeneration;
    setState(() {
      voiceDependenciesRunning = true;
      voiceDependenciesError = '';
    });
    try {
      final results = <String, Json>{};
      final errors = <String>[];
      final supportPlan = _speechSupportPlan['plan_id'];
      if (_voiceSupportAdmitted &&
          _speechSupportPlan['installable'] == true &&
          _speechSupportPlan['requires_internet'] == true &&
          supportPlan is String &&
          supportPlan.isNotEmpty) {
        try {
          final support =
              await c.call('voice-install', confirm: supportPlan, parameters: {
            'features': _speechSupportPlan['features'],
            'tts_provider': ttsProvider,
            'support_only': true,
          });
          if (!active()) return;
          if (support['verified'] != true) {
            errors.add('Some speech support files could not be verified.');
          }
        } catch (_) {
          if (!active()) return;
          errors.add('Speech support could not be downloaded.');
        }
      }
      for (final feature in features) {
        try {
          final result = await c.call('voice-python-install', parameters: {
            'install_root': c.root,
            'features': [feature],
            'tts_provider': ttsProvider,
          });
          if (!active()) return;
          results[feature] = result;
          if (result['verified'] != true) {
            errors.add(
                '$feature: ${result['manual_step'] ?? 'Python support is not ready.'}');
          }
        } catch (failure) {
          if (!active()) return;
          errors.add(
              '$feature: ${failure.toString().replaceFirst('Bad state: ', '')} '
              'You can retry, or keep using text only.');
        }
      }
      if (!active()) return;
      setState(() {
        voiceDependencies = {
          ...results,
          'verified': features
              .every((feature) => results[feature]?['verified'] == true),
        };
        voiceDependenciesError = errors.join('\n');
      });
      if (features.contains('voice')) {
        final current = await _refreshVoiceState();
        if (!active()) return;
        if (ttsProvider == 'piper' &&
            voiceDownloadRequested &&
            results['voice']?['verified'] == true) {
          try {
            if (current == null || current['ready'] != true) {
              throw StateError(
                  'Piper was downloaded but its installed engine and model did not load. Retry speech setup.');
            }
            final paths = current['paths'];
            if (paths is! Map ||
                paths['tts_executable'] is! String ||
                paths['tts_model'] is! String) {
              throw StateError(
                  'Piper verification did not return its exact runtime and model.');
            }
            piperExecutable.text = paths['tts_executable'] as String;
            piperModel.text = paths['tts_model'] as String;
            _automaticVoiceVerified = true;
            _edit();
            if (!_voiceComplete) {
              throw StateError('Speech paths are incomplete.');
            }
            final patch = {
              'selection': {'voice': _selection()['voice']}
            };
            final plan = await c.call('package-voice-configure-review',
                parameters: patch);
            if (!active()) return;
            await c.call('package-voice-configure',
                confirm: plan['plan_id'] as String, parameters: patch);
          } catch (failure) {
            if (!active()) return;
            setState(() {
              voiceDependencies = {
                ...voiceDependencies,
                'voice': {...?results['voice'], 'verified': false},
                'verified': false,
              };
              _automaticVoiceVerified = false;
              voiceDependenciesError =
                  'Speech configuration was not activated: $failure';
            });
          }
        }
      }
      if (!active()) return;
      if (features.contains('wake')) await _refreshWakeState();
    } finally {
      if (mounted) setState(() => voiceDependenciesRunning = false);
    }
  }

  void _startVoicePolling() {
    _voicePoll?.cancel();
    _voicePoll = Timer.periodic(const Duration(milliseconds: 600), (_) async {
      if (!installingVoice || _voicePolling) return;
      _voicePolling = true;
      try {
        final reply = await c.progressBackend.execute(SetupRequest(
            id: 'voice-progress-${DateTime.now().microsecondsSinceEpoch}',
            operation: 'manage',
            selection: const {},
            parameters: {
              'action': 'voice-status',
              'tts_provider': ttsProvider,
              'features': ['voice'],
              if (c.context['payload_root'] is String)
                'payload': c.context['payload_root'],
            }));
        if (!reply.ok) return;
        final value = reply.result;
        if (!mounted) return;
        final progress = value['progress'];
        final done =
            progress is Map ? (progress['downloaded_bytes'] as num?) : null;
        final total =
            progress is Map ? (progress['total_bytes'] as num?) : null;
        setState(() {
          voiceState = value;
          voiceProgress = done == null || total == null || total <= 0
              ? null
              : (done / total).clamp(0.0, 1.0).toDouble();
        });
      } catch (_) {
        // Progress is advisory; installation reports any actual failure.
      } finally {
        _voicePolling = false;
      }
    });
  }

  Future<bool> _installVoice() async {
    final planId = voicePlan['plan_id'];
    if (installingVoice || c.busy || planId is! String || planId.isEmpty) {
      return false;
    }
    setState(() {
      installingVoice = true;
      voiceError = '';
      voiceProgress = 0;
    });
    _startVoicePolling();
    try {
      final result =
          await c.call('voice-install', confirm: planId, parameters: {
        'tts_provider': ttsProvider,
        'features': ['voice']
      });
      if (!mounted) return false;
      final missing = result['missing'];
      final verified = result['verified'] == true;
      final ready = verified && (missing is! List || missing.isEmpty);
      if (!ready) {
        setState(() => voiceError =
            'Voice components could not be verified. ${result['manual_step'] ?? 'Try again.'}');
        return false;
      }
      final paths = result['paths'];
      if (paths is Map &&
          ['whisper_bin', 'whisper_model'].every((key) =>
              paths[key] is String && (paths[key] as String).isNotEmpty)) {
        for (final entry in <String, TextEditingController>{
          'whisper_bin': whisperBin,
          'whisper_model': whisperModel,
          'kokoro_model': kokoroModel,
          'kokoro_voices': kokoroVoices,
          'tts_executable': piperExecutable,
          'tts_model': piperModel,
        }.entries) {
          final value = paths[entry.key];
          if (value is String && value.isNotEmpty) entry.value.text = value;
        }
        setState(() => voice = true);
        _edit();
      } else {
        setState(() => voiceError =
            'Whisper components are incomplete. Try installation again.');
        return false;
      }
      final wheels = result['wheel_count'];
      setState(() {
        if (ready &&
            result['installed'] is List &&
            (result['installed'] as List).isNotEmpty) {
          voiceDownloaded = true;
        }
        voiceError = ready
            ? ''
            : 'Voice still needs attention: ${missing is List ? missing.join(', ') : 'some components are missing'}. '
                '${result['manual_step'] is String ? result['manual_step'] : ''}';
        // A success is not an error: the packages still have to be installed into
        // the runtime, so this is stated as a notice, not a failure.
        voiceNotice = ready && wheels is int && wheels > 0
            ? 'Voice components are downloaded. $wheels Python voice packages will be installed into Odessy after it is installed.'
            : (ready ? 'Voice components are ready.' : '');
      });
      await _refreshVoiceState();
      if (!mounted || _closing) return false;
      if (!_voiceComplete && ttsProvider != 'piper') {
        setState(() => voiceError =
            'Select the chosen speech engine paths above, or turn off voice to continue.');
      }
      return _voiceComplete ||
          (ttsProvider == 'piper' && piperModel.text.trim().isNotEmpty);
    } catch (failure) {
      if (!mounted) return false;
      // The remedy is part of the message: a bare failure leaves the user with a
      // Retry button and no idea what else to try.
      setState(() => voiceError =
          'Voice installation did not finish: ${failure.toString().replaceFirst('Bad state: ', '')} '
              'You can try again, select existing voice files above, or continue with text only.');
      return false;
    } finally {
      _voicePoll?.cancel();
      _voicePoll = null;
      if (mounted) setState(() => installingVoice = false);
    }
  }

  /// The explicit escape from a failed voice download. The path fields are left
  /// untouched, so nothing typed or detected is lost if the user changes course.
  void _continueWithoutVoice() {
    setState(() {
      voice = false;
      voiceDownloadRequested = false;
      voiceError = '';
      voiceNotice = '';
    });
    _edit();
  }

  // ---------------------------------------------------------------- wake word

  Future<void> _loadWakePlan() async {
    if (wakePlanLoading || c.busy) return;
    setState(() => wakePlanLoading = true);
    try {
      final value = await c.call('voice-plan', parameters: {
        'features': ['wake']
      });
      if (!mounted) return;
      setState(() {
        wakePlan = value;
        wakeError = '';
      });
      // A plan with nothing pending means the model is already where the
      // runtime reads it; that is a result, not an action to offer.
      if (value['nothing_to_do'] == true) {
        setState(() {
          wakeInstalled = true;
          if (!_wakeChoiceEdited && role != 'execution') wakeRequested = true;
        });
        _edit();
        await _refreshWakeState();
      }
    } catch (failure) {
      if (!mounted) return;
      setState(() => wakeError =
          'The wake-word download could not be checked: ${failure.toString().replaceFirst('Bad state: ', '')}');
    } finally {
      if (mounted) setState(() => wakePlanLoading = false);
    }
  }

  Future<void> _refreshWakeState() async {
    try {
      final value = await c.call('voice-status', parameters: {
        'features': ['wake'],
        if (c.root.trim().isNotEmpty) 'install_root': c.root,
      });
      if (!mounted) return;
      final paths = value['paths'];
      final installed = value['readiness'] is Map &&
          (value['readiness'] as Map)['wake'] == true;
      final path = paths is Map && paths['wake_model'] is String
          ? paths['wake_model'] as String
          : '';
      // Captured before the rebuild: the form is only dirty when the path is news.
      final previous = wakeModelPath;
      setState(() {
        wakeState = value;
        if (installed) {
          wakeInstalled = true;
          // An already-installed model is worth showing without a toggle first.
          if (!_wakeChoiceEdited && role != 'execution') wakeRequested = true;
        }
        if (path.isNotEmpty && _detectedWakePath.isEmpty) wakeModelPath = path;
      });
      if (previous != wakeModelPath) _edit();
    } catch (_) {
      // Readiness is observational here; errors stay in the requested flow.
    }
  }

  void _startWakePolling() {
    _wakePoll?.cancel();
    _wakePoll = Timer.periodic(const Duration(milliseconds: 600), (_) async {
      if (!installingWake || _wakePolling) return;
      _wakePolling = true;
      try {
        final reply = await c.progressBackend.execute(SetupRequest(
            id: 'wake-progress-${DateTime.now().microsecondsSinceEpoch}',
            operation: 'manage',
            selection: const {},
            parameters: {
              'action': 'voice-status',
              'features': ['wake'],
              if (c.context['payload_root'] is String)
                'payload': c.context['payload_root'],
            }));
        if (!reply.ok) return;
        final value = reply.result;
        if (!mounted) return;
        final progress = value['progress'];
        final done =
            progress is Map ? (progress['downloaded_bytes'] as num?) : null;
        final total =
            progress is Map ? (progress['total_bytes'] as num?) : null;
        setState(() {
          wakeState = value;
          wakeProgress = done == null || total == null || total <= 0
              ? null
              : (done / total).clamp(0.0, 1.0).toDouble();
        });
      } catch (_) {
        // Progress is advisory; installation reports any actual failure.
      } finally {
        _wakePolling = false;
      }
    });
  }

  Future<bool> _installWake() async {
    // Toggling the switch asks for the plan; pressing Install is allowed to win
    // that race, so the plan is awaited rather than assumed.
    if (wakePlan.isEmpty) await _loadWakePlan();
    if (!mounted) return false;
    final planId = wakePlan['plan_id'];
    if (installingWake || c.busy || planId is! String || planId.isEmpty) {
      setState(() => wakeError =
          'The wake-word download could not be planned. Try again, or skip the wake word.');
      return false;
    }
    setState(() {
      installingWake = true;
      wakeError = '';
      wakeProgress = 0;
    });
    _startWakePolling();
    try {
      final result =
          await c.call('voice-install', confirm: planId, parameters: {
        'features': ['wake']
      });
      if (!mounted) return false;
      final missing = result['missing'];
      final ready =
          result['verified'] == true && (missing is! List || missing.isEmpty);
      if (!ready) {
        setState(() => wakeError =
            'The wake-word model could not be verified. ${result['manual_step'] ?? 'Try again.'}');
        return false;
      }
      final paths = result['paths'];
      final path = paths is Map && paths['wake_model'] is String
          ? paths['wake_model'] as String
          : '';
      if (path.isEmpty) {
        setState(() => wakeError =
            'The wake-word model was not placed where the runtime reads it. Try again.');
        return false;
      }
      setState(() {
        wakeInstalled = true;
        wakeModelPath = path;
        wakeError = '';
        wakeNotice =
            'The wake-word model is installed. Its Python support is added to Odessy after the installation.';
      });
      _edit();
      await _refreshWakeState();
      return true;
    } catch (failure) {
      if (!mounted) return false;
      setState(() => wakeError =
          'The wake-word model did not finish installing: ${failure.toString().replaceFirst('Bad state: ', '')} '
              'You can try again, or skip the wake word and keep everything else.');
      return false;
    } finally {
      _wakePoll?.cancel();
      _wakePoll = null;
      if (mounted) setState(() => installingWake = false);
    }
  }

  void _continueWithoutWake() {
    setState(() {
      _wakeChoiceEdited = true;
      wakeRequested = false;
      wakeError = '';
      wakeNotice = '';
    });
    _edit();
  }

  void _openManagement({bool reviewUninstall = false}) {
    final controller = InstalledManageController(c.backend,
        progressBackend: _newBackend(),
        spec: {'root': c.root},
        setupPayload: widget.payloadRoot);
    setState(() => management = controller);
    controller.load().then((_) {
      if (reviewUninstall && !controller.uninstalled) {
        controller.reviewUninstall();
      }
    });
  }

  Future<void> _browseInstallFolder() async {
    final selected = await widget.picker
        .pickDirectory(initial: location.text.isEmpty ? null : location.text);
    if (selected == null || selected.trim().isEmpty) return;
    location.text = selected;
    setState(() => locationError = null);
    await _checkLocation();
  }

  Future<void> _browseVoice(TextEditingController target,
      {List<String> extensions = const []}) async {
    final selected = await widget.picker.pickFile(extensions: extensions);
    if (!mounted || _closing || selected == null || selected.trim().isEmpty) {
      return;
    }
    target.text = selected;
    _edit();
    setState(() {});
  }

  Future<void> _checkLocation() async {
    if (c.busy) return;
    c.edit(destination: location.text);
    await c.run('context');
    if (!mounted) return;
    location.text = c.root;
    setState(() => locationError =
        c.existingInstallation ? 'An installation already exists here.' : null);
  }

  @override
  void dispose() {
    _voicePoll?.cancel();
    _wakePoll?.cancel();
    lifecycle.dispose();
    controller.removeListener(_refresh);
    controller.dispose();
    management?.dispose();
    for (final editor in [
      location,
      model,
      endpoint,
      credential,
      whisperBin,
      whisperModel,
      kokoroModel,
      kokoroVoices,
      piperExecutable,
      piperModel,
    ]) {
      editor.dispose();
    }
    super.dispose();
  }

  // ---------------------------------------------------------------- steps

  Widget _welcome() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SetupSection(
            title: 'Install Odessy on this computer',
            description:
                'Setup verifies the downloaded package, installs it into a folder you choose, $registrationTargetCopy',
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const _Bullet(
                  'Nothing is downloaded from the internet and no model is pulled.'),
              const _Bullet(
                  'A model you already have can be selected next, or configured later.'),
              _Bullet(accountScopeCopy),
            ])),
        const SetupMessage(
            text:
                'Installing files and getting ready to chat are separate. You can configure a model after installation.'),
      ]);

  Widget _machine() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SetupSection(
            title: 'Where should Odessy be installed?',
            description:
                'Use a dedicated folder. Only files Odessy records are removed later; other files are preserved.',
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              PathField(
                  fieldKey: const Key('setup-location'),
                  controller: location,
                  label: 'Installation folder',
                  hint: r'C:\Users\you\AppData\Local\Odessy\App',
                  error: locationError,
                  enabled: !c.busy,
                  onChanged: (_) => _edit(),
                  onBrowse: _browseInstallFolder),
              Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                      onPressed: c.busy ? null : _checkLocation,
                      icon: const Icon(Icons.check_circle_outline, size: 18),
                      label: const Text('Check this folder'))),
              // Checking a folder can fail too, and a search field with no
              // answer looks like it did nothing.
              if (c.error.isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceMedium),
                    child: SetupMessage(
                        error: true, text: c.error, details: c.reason)),
            ])),
        if (c.existingInstallation)
          SetupMessage(
              text: 'Odessy is already installed in this folder.',
              details:
                  'Installing into the same folder is refused. Use management to repair, update, roll back, reconfigure or uninstall it.',
              actionLabel: 'Manage this installation',
              onAction: c.busy ? null : () => _openManagement()),
        SetupSection(
            title: 'This computer',
            description: customSetup
                ? 'Choose the role this machine performs.'
                : 'Standard setup installs a coordinator that also runs tools on this computer.',
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (!customSetup)
                TextButton.icon(
                    onPressed: () => setState(() => customSetup = true),
                    icon: const Icon(Icons.tune, size: 18),
                    label: const Text('Custom setup')),
              if (customSetup)
                DropdownButtonFormField<String>(
                    isExpanded: true,
                    initialValue: role,
                    // Unconstrained dropdowns size themselves to their widest
                    // item, which overflows at large text on a narrow window.
                    decoration: const InputDecoration(labelText: 'Role'),
                    items: const [
                      DropdownMenuItem(
                          value: 'combined',
                          child:
                              Text('Coordinator that also runs tools locally')),
                      DropdownMenuItem(
                          value: 'coordinator',
                          child:
                              Text('Coordinator only (tools run elsewhere)')),
                      DropdownMenuItem(
                          value: 'execution',
                          child: Text(
                              'Execution node owned by another coordinator')),
                    ],
                    onChanged: c.busy
                        ? null
                        : (value) {
                            setState(() {
                              role = value ?? 'combined';
                              if (role == 'execution') {
                                voiceDownloadRequested = false;
                                wakeRequested = false;
                                _wakeChoiceEdited = true;
                              }
                            });
                            _edit();
                          }),
            ])),
      ]);

  Widget _modelAndVoice() {
    final models = <String>[];
    final discoveryModels = c.discovery['models'];
    if (discoveryModels is List) {
      for (final entry in discoveryModels) {
        if (entry is Map && entry['name'] is String) {
          models.add(entry['name'] as String);
        }
      }
    }
    if (role == 'execution') {
      return const SetupSection(
          title: 'Execution node',
          description:
              'Execution nodes run tools for another coordinator. They need no model, voice or desktop runtime.',
          child: SizedBox.shrink());
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SetupSection(
          title: 'Model',
          description:
              'Optional now. Selecting an existing model here does not start it or download anything.',
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            DropdownButtonFormField<String>(
                isExpanded: true,
                key: const Key('setup-model-provider'),
                initialValue: provider,
                decoration: const InputDecoration(labelText: 'Model source'),
                items: const [
                  DropdownMenuItem(
                      value: 'later', child: Text('Configure a model later')),
                  DropdownMenuItem(
                      value: 'ollama',
                      child: Text('An Ollama model already installed')),
                  DropdownMenuItem(
                      value: 'openai',
                      child: Text('A compatible remote endpoint')),
                ],
                onChanged: c.busy
                    ? null
                    : (value) {
                        setState(() => provider = value ?? 'later');
                        _edit();
                      }),
            if (provider != 'later') ...[
              const SizedBox(height: OdessyTokens.spaceMedium),
              PathField(
                  fieldKey: const Key('setup-endpoint'),
                  controller: endpoint,
                  label: 'Endpoint',
                  hint: 'http://127.0.0.1:11434',
                  enabled: !c.busy,
                  onChanged: (_) => _edit()),
              if (provider == 'ollama')
                Align(
                    alignment: Alignment.centerLeft,
                    child: OutlinedButton.icon(
                        onPressed: c.busy || c.discovering
                            ? null
                            : () => c.discover(endpoint: endpoint.text.trim()),
                        icon: const Icon(Icons.search, size: 18),
                        label: Text(c.discovering
                            ? 'Reading the endpoint…'
                            : 'Find installed models'))),
              const SizedBox(height: OdessyTokens.spaceMedium),
              if (models.isNotEmpty)
                DropdownButtonFormField<String>(
                    isExpanded: true,
                    initialValue: models.contains(model.text.trim())
                        ? model.text.trim()
                        : null,
                    decoration:
                        const InputDecoration(labelText: 'Installed model'),
                    items: [
                      for (final name in models)
                        DropdownMenuItem(value: name, child: Text(name))
                    ],
                    onChanged: c.busy
                        ? null
                        : (value) {
                            model.text = value ?? '';
                            _edit();
                          })
              else
                TextField(
                    key: const Key('setup-model'),
                    controller: model,
                    enabled: !c.busy,
                    onChanged: (_) => _edit(),
                    decoration: InputDecoration(
                        labelText: 'Existing model name',
                        hintText: 'For example llama3.1:8b',
                        helperText: c.discovery['status'] == 'empty'
                            ? 'The endpoint answered but has no models installed. Odessy will not download one.'
                            : c.discovery['status'] == 'unreachable'
                                ? 'The endpoint did not answer. Check that it is running; nothing was installed.'
                                : null)),
              if (provider != 'ollama')
                TextField(
                    controller: credential,
                    enabled: !c.busy,
                    onChanged: (_) => _edit(),
                    decoration: const InputDecoration(
                        labelText: 'Credential environment variable (optional)',
                        hintText: 'ODESSY_CLOUD_API_KEY',
                        helperText:
                            'The variable name only. Never enter a key here.')),
            ],
          ])),
      SetupSection(
          title: 'Voice',
          description: _detectedSpeech
              ? 'Setup found speech files and filled in their paths.'
              : 'Voice is on by default. You can add missing speech files here or in Settings.',
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const Key('setup-tts-provider'),
              initialValue: ttsProvider,
              decoration:
                  const InputDecoration(labelText: 'Speech output engine'),
              items: const [
                DropdownMenuItem(
                    value: 'piper', child: Text('Piper (recommended for CPU)')),
                DropdownMenuItem(value: 'kokoro', child: Text('Kokoro')),
              ],
              onChanged: _working || voicePlanLoading
                  ? null
                  : (value) {
                      if (value == null || value == ttsProvider) return;
                      setState(() {
                        ttsProvider = value;
                        _automaticVoiceVerified = false;
                        voicePlan = const {};
                        voiceState = const {};
                        voiceError = '';
                        voiceNotice = '';
                        voiceDownloaded = false;
                      });
                      _edit();
                      if (voiceDownloadRequested) unawaited(_loadVoicePlan());
                    },
            ),
            const SizedBox(height: OdessyTokens.spaceMedium),
            SwitchListTile(
                key: const Key('setup-voice-toggle'),
                contentPadding: EdgeInsets.zero,
                title: const Text('Enable the voice pipeline'),
                value: voice,
                onChanged: c.busy
                    ? null
                    : (value) {
                        setState(() => voice = value);
                        _edit();
                      }),
            if (voice ||
                (voiceDownloadRequested && ttsProvider == 'piper')) ...[
              PathField(
                  fieldKey: const Key('setup-whisper-bin'),
                  controller: whisperBin,
                  label: 'Whisper.cpp executable',
                  enabled: !c.busy,
                  onChanged: (_) => _edit(),
                  onBrowse: () =>
                      _browseVoice(whisperBin, extensions: const ['exe'])),
              PathField(
                  fieldKey: const Key('setup-whisper-model'),
                  controller: whisperModel,
                  label: 'Whisper model file',
                  enabled: !c.busy,
                  onChanged: (_) => _edit(),
                  onBrowse: () =>
                      _browseVoice(whisperModel, extensions: const ['bin'])),
              if (ttsProvider == 'piper') ...[
                PathField(
                  fieldKey: const Key('setup-piper-executable'),
                  controller: piperExecutable,
                  label: 'Piper executable or Python interpreter',
                  enabled: !_working,
                  onChanged: (_) => _edit(),
                  onBrowse: () =>
                      _browseVoice(piperExecutable, extensions: const ['exe']),
                ),
                PathField(
                  fieldKey: const Key('setup-piper-model'),
                  controller: piperModel,
                  label: 'Piper ONNX voice model',
                  enabled: !_working,
                  onChanged: (_) => _edit(),
                  onBrowse: () =>
                      _browseVoice(piperModel, extensions: const ['onnx']),
                ),
                const Text(
                    'For existing files, keep the matching .onnx.json beside the model. Or enable downloads below to install Piper and its English voice automatically.'),
              ] else ...[
                PathField(
                    fieldKey: const Key('setup-kokoro-model'),
                    controller: kokoroModel,
                    label: 'Kokoro model file',
                    enabled: !c.busy,
                    onChanged: (_) => _edit(),
                    onBrowse: () =>
                        _browseVoice(kokoroModel, extensions: const ['onnx'])),
                PathField(
                    fieldKey: const Key('setup-kokoro-voices'),
                    controller: kokoroVoices,
                    label: 'Kokoro voices file',
                    enabled: !c.busy,
                    onChanged: (_) => _edit(),
                    onBrowse: () =>
                        _browseVoice(kokoroVoices, extensions: const ['bin'])),
              ],
            ],
          ])),
      SetupSection(
          title: 'Voice downloads (optional)',
          description: ttsProvider == 'piper'
              ? 'Install Piper, its English voice and Whisper.cpp with Odessy. Verified cached downloads are reused. No Kokoro files are downloaded. Piper is GPL-3.0-or-later; voice repository terms are MIT.'
              : 'Download Whisper.cpp, Kokoro models and their dependencies. Files are verified before use.',
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SwitchListTile(
                key: const Key('setup-voice-download'),
                contentPadding: EdgeInsets.zero,
                title: const Text('Install voice components'),
                subtitle: Text(voicePlan['total_bytes'] is int
                    ? (voicePlan['nothing_to_do'] == true
                        ? 'No downloads needed; cached files will be verified and installed.'
                        : (voicePlan['installable'] == true
                            ? 'About ${_megabytes(voicePlan['total_bytes'] as int)} will be downloaded.'
                            : 'Automatic speech components are unavailable in this build.'))
                    : 'Choose this to see the download size first.'),
                value: voiceDownloadRequested,
                onChanged: c.busy || installingVoice
                    ? null
                    : (value) {
                        setState(() => voiceDownloadRequested = value);
                        if (value) unawaited(_loadVoicePlan());
                      }),
            if (voiceDownloadRequested) ...[
              if (voicePlanLoading)
                const Padding(
                    padding: EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: LinearProgressIndicator()),
              if (voicePlan['requires_internet'] == true)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text(
                        'An internet connection is required. Download starts when you install Odessy.',
                        style: _theme.textTheme.bodySmall)),
              // Say what the download costs the rest of the machine before it
              // happens, not after an unrelated write fails.
              if (voicePlan['space_warning'] is String &&
                  (voicePlan['space_warning'] as String).isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text('Free space: ${voicePlan['space_warning']}',
                        style: _theme.textTheme.bodySmall
                            ?.copyWith(color: _theme.colorScheme.error))),
              if (voicePlan['available'] is List &&
                  (voicePlan['available'] as List).isNotEmpty) ...[
                const SizedBox(height: OdessyTokens.spaceCompact),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final item in (voicePlan['available'] as List)
                      .whereType<Map>()
                      .where((item) => item['kind'] != 'wheel'))
                    Chip(
                        label: Text(
                            '${item['label']} · ${_megabytes((item['size_bytes'] as num?)?.toInt() ?? 0)}')),
                  if ((voicePlan['available'] as List)
                      .whereType<Map>()
                      .any((item) => item['kind'] == 'wheel'))
                    Chip(
                        label: Text(
                            '${(voicePlan['available'] as List).whereType<Map>().where((item) => item['kind'] == 'wheel').length} '
                            'Python packages · ${_megabytes((voicePlan['available'] as List).whereType<Map>().where((item) => item['kind'] == 'wheel').fold<int>(0, (sum, item) => sum + ((item['size_bytes'] as num?)?.toInt() ?? 0)))}')),
                ]),
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text(
                        'Models and the speech engine are yours; the Python packages are installed into the Odessy installation so they cannot affect other software.',
                        style: _theme.textTheme.bodySmall)),
                const SizedBox(height: OdessyTokens.spaceCompact),
                // Nothing to fetch means nothing to ask: an eligible plan with
                // zero pending bytes is already installed.
                if (voicePlan['nothing_to_do'] == true)
                  Text(
                      'Cached files are verified in ${voicePlan['root'] ?? 'the voice folder'}. Setup still installs and checks the selected speech engine in Odessy.',
                      style: _theme.textTheme.bodySmall)
              ],
              if (voicePlan['unavailable'] is List &&
                  (voicePlan['unavailable'] as List).isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text(
                        'Not offered in this build: ${(voicePlan['unavailable'] as List).whereType<Map>().map((item) => '${item['label']} — ${item['reason']}').join('; ')}. Select existing files above instead.',
                        style: _theme.textTheme.bodySmall)),
              if (installingVoice) ...[
                const SizedBox(height: OdessyTokens.spaceCompact),
                LinearProgressIndicator(value: voiceProgress),
                const SizedBox(height: OdessyTokens.spaceCompact),
                Text(_voiceProgressCopy(voiceState['progress'])),
              ],
              if (voiceNotice.isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child:
                        Text(voiceNotice, style: _theme.textTheme.bodySmall)),
              if (voiceError.isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: SetupMessage(
                        error: true,
                        text: voiceError,
                        actionLabel: voicePlan.isEmpty ? 'Try again' : null,
                        onAction: voicePlan.isEmpty ? _loadVoicePlan : null)),
              // The alternative to retrying is always available: voice is
              // optional, so a failure must never strand the person here.
              if (voiceError.isNotEmpty && !installingVoice)
                Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton(
                        onPressed: _continueWithoutVoice,
                        child: const Text('Continue with text only'))),
              // One statement of state at a time: the notice already says the
              // components are downloaded, so repeating it here adds noise.
              if (voiceNotice.isEmpty &&
                  !voiceDownloadRequested &&
                  voiceState['components'] is List &&
                  (voiceState['components'] as List).isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text(_voiceReadinessCopy(voiceState))),
            ],
          ])),
      _wakeSection(),
    ]);
  }

  /// The wake word is offered separately from speech in and out: a different
  /// model, a different directory, and a licence a user must actively accept.
  Widget _wakeSection() => SetupSection(
      title: 'Wake word (optional)',
      description:
          'Say the phrase to start a request hands-free. This is a separate pretrained model, not part of the voice components.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SwitchListTile(
            key: const Key('setup-wake-download'),
            contentPadding: EdgeInsets.zero,
            title: const Text('Install the wake-word model'),
            subtitle: Text(wakePlan['total_bytes'] is int &&
                    wakePlan['total_bytes'] > 0
                ? 'Hey Jarvis · about ${_megabytes(wakePlan['total_bytes'] as int)} to download.'
                : wakeInstalled
                    ? 'Hey Jarvis · already installed.'
                    : 'Hey Jarvis · openWakeWord. Choose this to see the download size.'),
            value: wakeRequested,
            onChanged: c.busy || installingWake
                ? null
                : (value) {
                    setState(() {
                      _wakeChoiceEdited = true;
                      wakeRequested = value;
                    });
                    _edit();
                    if (value) unawaited(_loadWakePlan());
                  }),
        if (wakeRequested) ...[
          // The licence difference is the reason this is a separate switch; it
          // is stated before the download, not buried in a notice afterwards.
          const SetupMessage(
              text:
                  'The pretrained wake-word model is licensed CC BY-NC-SA 4.0.',
              details:
                  'It may not be used commercially. Odessy itself remains Apache-2.0, and this choice only affects this model file.'),
          if (wakePlanLoading)
            const Padding(
                padding: EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: LinearProgressIndicator()),
          if (wakePlan['requires_internet'] == true)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text(
                    'An internet connection is required. Nothing is downloaded until you start it.',
                    style: _theme.textTheme.bodySmall)),
          if (wakePlan['space_warning'] is String &&
              (wakePlan['space_warning'] as String).isNotEmpty)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text('Free space: ${wakePlan['space_warning']}',
                    style: _theme.textTheme.bodySmall
                        ?.copyWith(color: _theme.colorScheme.error))),
          if (wakePlan['available'] is List &&
              (wakePlan['available'] as List).isNotEmpty) ...[
            const SizedBox(height: OdessyTokens.spaceCompact),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final item in (wakePlan['available'] as List)
                  .whereType<Map>()
                  .where((item) => item['kind'] != 'wheel'))
                Chip(
                    label: Text(
                        '${item['label']} · ${_megabytes((item['size_bytes'] as num?)?.toInt() ?? 0)} · ${item['license']}')),
            ]),
            const SizedBox(height: OdessyTokens.spaceCompact),
            if (wakePlan['nothing_to_do'] == true)
              Text(
                  'The wake-word model is already installed in ${wakePlan['wake_root'] ?? 'the wake-word folder'}.',
                  style: _theme.textTheme.bodySmall)
            else
              Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                      onPressed: installingWake || c.busy ? null : _installWake,
                      icon: const Icon(Icons.record_voice_over_outlined,
                          size: 18),
                      label: Text(wakeInstalled
                          ? 'Install the wake-word model again'
                          : 'Download and install the wake-word model'))),
          ],
          if (wakePlan['unavailable'] is List &&
              (wakePlan['unavailable'] as List).isNotEmpty)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text(
                    'Not offered in this build: ${(wakePlan['unavailable'] as List).whereType<Map>().map((item) => '${item['label']} — ${item['reason']}').join('; ')}. Odessy works without a wake word.',
                    style: _theme.textTheme.bodySmall)),
          if (installingWake) ...[
            const SizedBox(height: OdessyTokens.spaceCompact),
            LinearProgressIndicator(value: wakeProgress),
            const SizedBox(height: OdessyTokens.spaceCompact),
            Text(_wakeProgressCopy(wakeState['progress'])),
          ],
          if (wakeNotice.isNotEmpty)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text(wakeNotice, style: _theme.textTheme.bodySmall)),
          if (_wakeSelected && wakeError.isNotEmpty)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: SetupMessage(
                    error: true,
                    text: wakeError,
                    actionLabel: wakePlan.isEmpty ? 'Try again' : null,
                    onAction: wakePlan.isEmpty ? _loadWakePlan : null)),
          if (wakeError.isNotEmpty && !installingWake)
            Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                    onPressed: _continueWithoutWake,
                    child: const Text('Skip the wake word'))),
          if (wakeNotice.isEmpty && wakeError.isEmpty && wakeInstalled)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text(_wakeReadinessCopy(),
                    style: _theme.textTheme.bodySmall)),
        ],
      ]));

  String _wakeProgressCopy(Object? progress) {
    if (progress is! Map) return 'Downloading the wake-word model…';
    final message = progress['message'] is String
        ? progress['message'] as String
        : 'Downloading the wake-word model…';
    final done = (progress['downloaded_bytes'] as num?)?.toInt() ?? 0;
    final total = (progress['total_bytes'] as num?)?.toInt() ?? 0;
    return total > 0
        ? '$message · ${_megabytes(done)} of ${_megabytes(total)}'
        : message;
  }

  /// Wake-word readiness comes from the helper's own gate, never from the file
  /// simply existing: it needs the model *and* the package that loads it.
  String _wakeReadinessCopy() {
    final wake = wakeState['wake'];
    if (wake is Map && wake['ready'] == true) {
      return 'Wake-word detection is ready. The microphone is checked when the session starts.';
    }
    final reason = wake is Map && wake['message'] is String
        ? wake['message'] as String
        : 'The wake-word model is not ready yet.';
    final hint = wake is Map && wake['fix_hint'] is String
        ? wake['fix_hint'] as String
        : '';
    return '$reason ${hint.isEmpty ? '' : '$hint '}The microphone is checked when the session starts.';
  }

  static String _megabytes(int bytes) =>
      bytes <= 0 ? '0 MB' : '${(bytes / (1024 * 1024)).toStringAsFixed(0)} MB';

  String _voiceProgressCopy(Object? progress) {
    if (progress is! Map) return 'Downloading voice components…';
    final message = progress['message'] is String
        ? progress['message'] as String
        : 'Downloading voice components…';
    final done = (progress['downloaded_bytes'] as num?)?.toInt() ?? 0;
    final total = (progress['total_bytes'] as num?)?.toInt() ?? 0;
    return total > 0
        ? '$message · ${_megabytes(done)} of ${_megabytes(total)}'
        : message;
  }

  /// Readiness is only claimed when every required component was found and
  /// verified. Each finding carries its own remedy, so the sentence names the
  /// next action instead of only the symptom.
  String _voiceReadinessCopy(Json state) {
    final missing = state['missing'];
    final componentsReady = missing is! List || missing.isEmpty;
    final pythonReady =
        state['python'] is Map && (state['python'] as Map)['ready'] == true;
    if (state['ready'] == true && componentsReady) {
      return 'Voice is ready. Microphone and audio devices are checked separately in Settings.';
    }
    // Components on disk are not the same as an importable runtime; say which
    // half is missing instead of a generic "needs attention".
    if (componentsReady && !pythonReady) {
      return 'Voice components are downloaded. Their Python packages are installed into Odessy after it is installed.';
    }
    final findings = state['findings'];
    if (findings is List && findings.isNotEmpty) {
      final attention = findings
          .whereType<Map>()
          .where((item) => item['severity'] != 'info')
          .map((item) =>
              '${item['message'] ?? ''} ${item['fix_hint'] ?? ''}'.trim())
          .where((item) => item.isNotEmpty)
          .toList();
      if (attention.isNotEmpty) {
        return 'Voice needs attention: ${attention.join(' ')} '
            'Microphone and audio devices are checked separately.';
      }
    }
    final names = missing is List ? missing.join(', ') : 'some components';
    return 'Voice still needs attention: $names. Microphone and audio devices are checked separately.';
  }

  /// What the installation will fetch, named per feature so the two opt-ins are
  /// never rolled into one unexplained number.
  String _downloadsCopy() {
    if (role == 'execution') return 'None. This is an offline package.';
    final wake = _wakeSelected && !wakeInstalled
        ? _megabytes((wakePlan['total_bytes'] as num?)?.toInt() ?? 0)
        : '';
    final voiceBytes =
        _megabytes((voicePlan['total_bytes'] as num?)?.toInt() ?? 0);
    if (voiceDownloadRequested && wake.isNotEmpty) {
      return 'Voice components will be downloaded ($voiceBytes), '
          'and the wake-word model ($wake).';
    }
    if (voiceDownloadRequested) {
      return 'Voice components will be downloaded ($voiceBytes).';
    }
    if (wake.isNotEmpty) {
      return 'The wake-word model will be downloaded ($wake).';
    }
    if (voiceDownloaded) {
      return 'Voice components were downloaded and verified before this review.';
    }
    if (_wakeSelected && wakeInstalled) {
      return 'The wake-word model was downloaded and verified before this review.';
    }
    return 'None. This is an offline package.';
  }

  Widget _review() {
    final review = c.review;
    final components = review['components'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SetupSection(
          title: 'Review before installing',
          description:
              'This is exactly what will be written. Editing any option invalidates the review.',
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            _row('Role', role),
            const SizedBox(height: 2),
            SummaryPath(path: c.root, label: 'Install into'),
            _row(
                'Model',
                role == 'execution' || provider == 'later'
                    ? 'Configure later — nothing is started'
                    : model.text.trim()),
            _row(
                'Voice',
                role == 'execution'
                    ? 'Text only'
                    : voiceDownloadRequested
                        ? 'Voice components will be installed with Odessy'
                        : voice && voiceDownloaded && _voiceComplete
                            ? 'Installed voice components'
                            : voice && _voiceComplete
                                ? 'Existing components'
                                : _speechSelected
                                    ? 'On · using detected or selected files'
                                    : voice
                                        ? 'On · speech files can be added later'
                                        : 'Off'),
            _row(
                'Wake word',
                _wakeSelected && wakeInstalled
                    ? 'Model installed'
                    : _wakeSelected
                        ? 'Model will be installed with Odessy'
                        : 'Not installed'),
            _row('Downloads', _downloadsCopy()),
            if (_speechSupportPlan['requires_internet'] == true)
              _row('Speech support',
                  'Download runtime packages and any missing wake support files (${_megabytes((_speechSupportPlan['total_bytes'] as num?)?.toInt() ?? 0)}).'),
            _row('Service',
                'Not created here; available later under Installation.'),
          ])),
      if (role != 'execution' &&
          voiceDownloadRequested &&
          voiceError.isNotEmpty)
        SetupMessage(error: true, text: voiceError),
      if (_wakeSelected && wakeError.isNotEmpty)
        SetupMessage(error: true, text: wakeError),
      if (review.isEmpty) ...[
        if (reviewing || c.busy)
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const LinearProgressIndicator(),
            const SizedBox(height: OdessyTokens.spaceCompact),
            Text('Reviewing this installation…',
                style: _theme.textTheme.bodySmall),
          ])
        else if (c.error.isNotEmpty)
          SetupMessage(
              error: true,
              text: c.error,
              details: c.reason,
              actionLabel: 'Review again',
              onAction: _reviewNow)
        else
          Align(
              alignment: Alignment.centerLeft,
              child: FilledButton(
                  onPressed: _reviewNow,
                  child: const Text('Review this installation'))),
      ] else ...[
        Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
                onPressed: c.busy || reviewing ? null : _reviewNow,
                icon: const Icon(Icons.refresh, size: 18),
                label: Text(
                    reviewing ? 'Recalculating…' : 'Recalculate this review'))),
        if (reviewing) const LinearProgressIndicator(),
        if (c.error.isNotEmpty)
          SetupMessage(
              error: true,
              text: c.error,
              details: c.reason,
              actionLabel: 'Review again',
              onAction: _reviewNow),
      ],
      if (review.isNotEmpty)
        SetupSection(
            title: 'Components',
            description: 'Packaged components this installation will contain.',
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Wrap(spacing: 8, runSpacing: 8, children: [
                if (components is List)
                  for (final item in components.whereType<String>())
                    Chip(label: Text(item)),
              ]),
              if (review['absent_components'] is List &&
                  (review['absent_components'] as List).isNotEmpty)
                Padding(
                    padding:
                        const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                    child: Text(
                        'Not included in this package: ${(review['absent_components'] as List).join(', ')}. Core tools still work.',
                        style: _theme.textTheme.bodySmall)),
              const SizedBox(height: OdessyTokens.spaceMedium),
              ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  title: const Text('Technical details'),
                  children: [
                    SizedBox(
                        height: 220,
                        child: SingleChildScrollView(
                            child: SelectionArea(
                                child: Text(
                                    const JsonEncoder.withIndent('  ')
                                        .convert(review),
                                    style: const TextStyle(fontSize: 11)))))
                  ]),
            ])),
    ]);
  }

  Widget _row(String label, String value) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(
            width: 108, child: Text(label, style: _theme.textTheme.bodySmall)),
        Expanded(child: Text(value)),
      ]));

  Widget _progress() => SetupSection(
      title: c.interrupted && !c.busy
          ? 'Installation stopped'
          : 'Installing Odessy',
      description: installingVoice
          ? 'Downloading and verifying the selected voice components.'
          : installingWake
              ? 'Downloading and verifying the selected wake-word model.'
              : voiceDependenciesRunning
                  ? 'Installing voice dependencies in the Odessy runtime.'
                  : c.busy
                      ? 'Preparation and package checks finished before this page opened; their recorded times are retained. The remaining stages follow the installation journal.'
                      : c.interrupted
                          ? 'A previous version, if any, stays active and no files were removed.'
                          : 'Installation finished.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (installingVoice || installingWake || voiceDependenciesRunning) ...[
          LinearProgressIndicator(
              value: installingVoice
                  ? voiceProgress
                  : installingWake
                      ? wakeProgress
                      : null),
          const SizedBox(height: OdessyTokens.spaceCompact),
          Text(installingVoice
              ? _voiceProgressCopy(voiceState['progress'])
              : installingWake
                  ? _wakeProgressCopy(wakeState['progress'])
                  : 'Installing voice dependencies…'),
        ],
        if (voiceError.isNotEmpty) SetupMessage(error: true, text: voiceError),
        if (c.busy) ...[
          LinearProgressIndicator(value: c.progress),
          const SizedBox(height: OdessyTokens.spaceCompact),
          Text(
              c.longRunning
                  ? 'Still working · ${formatElapsed(c.elapsed)} elapsed · ${c.stage}'
                  : formatElapsed(c.elapsed),
              style: _theme.textTheme.bodySmall),
          const SizedBox(height: OdessyTokens.spaceMedium),
        ],
        if (c.stepsTotal > 0)
          Text('${c.stepsDone} of ${c.stepsTotal} packaged steps completed',
              style: _theme.textTheme.bodySmall),
        const SizedBox(height: OdessyTokens.spaceCompact),
        StageList(stages: c.visibleStages),
        if (c.error.isNotEmpty)
          Padding(
              padding: const EdgeInsets.only(top: OdessyTokens.spaceMedium),
              child:
                  SetupMessage(error: true, text: c.error, details: c.reason)),
        if (c.interrupted && !c.busy)
          Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.tonal(
                  onPressed: () {
                    setState(() => step = 3);
                    c.run('package-review');
                  },
                  child: const Text('Inspect and review recovery'))),
        InstallOutputPane(
            lines: c.output,
            running: c.busy,
            onExport: c.output.isEmpty ? null : _exportOutput),
      ]));

  Future<void> _exportOutput() async {
    final target = await widget.picker.pickSaveLocation(
        suggestedName: 'odessy-installation-output.txt',
        extensions: const ['txt']);
    if (target == null) return;
    await exportLines(target, c.output);
    if (!mounted) return;
    setState(() => launchError = 'Installation output saved.');
  }

  Widget _finish() {
    final result = c.result;
    final registration = (result['registration'] as String?) ?? 'skipped';
    final configured = role != 'execution' && provider != 'later';
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SetupSection(
          title: 'Odessy is installed',
          description: openFromMenuCopy,
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SummaryPath(path: c.root, label: 'Installed at'),
            _row(
                'State',
                configured
                    ? 'Installed and configured — not yet verified'
                    : 'Installed — model not configured'),
            _row(
                registrationRowLabel,
                registration == 'complete' || registration == 'skipped'
                    ? 'Created'
                    : 'Needs repair — use Manage installation'),
            if (result['registration_error'] != null)
              Padding(
                  padding:
                      const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                  child: Text('${result['registration_error']}',
                      style: _theme.textTheme.bodySmall)),
          ])),
      if (_speechSelected ||
          (voiceDownloadRequested && role != 'execution') ||
          (_wakeSelected && wakeInstalled))
        _voiceDependenciesSection(),
      if (launchError.isNotEmpty)
        SetupMessage(
            text: launchError,
            error: true,
            actionLabel: launching ? null : 'Open Odessy again',
            onAction: _openAndFinish),
      ExpansionTile(
          tilePadding: EdgeInsets.zero,
          title: const Text('Installation details'),
          children: [
            SelectableText(const JsonEncoder.withIndent('  ').convert(result),
                style: const TextStyle(fontSize: 11))
          ]),
    ]);
  }

  /// The Python side of the speech features lives in the installed runtime, so
  /// it is reported here, after the installation exists. Saying "ready" here
  /// without a passing import check would be a claim the machine cannot back up.
  Widget _voiceDependenciesSection() {
    final speech =
        _speechSelected || (voiceDownloadRequested && role != 'execution');
    // A wake-only installation is reported against the wake-word checks; there
    // is no speech state to speak from in that case.
    final state = speech ? voiceState : wakeState;
    final featureResult = voiceDependencies[speech ? 'voice' : 'wake'];
    final verified = featureResult is Map && featureResult['verified'] == true;
    final severity = state['severity'];
    final wakeReady =
        wakeState['wake'] is Map && (wakeState['wake'] as Map)['ready'] == true;
    return SetupSection(
        title: speech ? 'Speech' : 'Wake word',
        description: speech
            ? 'The speech packages are installed into this Odessy installation, not system-wide.'
            : 'The wake-word model needs its Python support installed into this Odessy installation, not system-wide.',
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (voiceDependenciesRunning) ...[
            const LinearProgressIndicator(),
            const SizedBox(height: OdessyTokens.spaceCompact),
            Text('Installing Python speech dependencies…',
                style: _theme.textTheme.bodySmall),
          ] else if (verified && (severity == 'info' || severity == null))
            Text(speech
                ? 'The speech components and their Python dependencies are installed and importable. '
                    'Microphone and audio devices are checked separately in Settings.'
                : 'The wake-word Python support is installed and importable. '
                    'The microphone is checked when the session starts.')
          else ...[
            Text(severity == 'error'
                ? (speech
                    ? 'A speech component or dependency did not check out.'
                    : 'The wake-word model or its Python support did not check out.')
                : (speech
                    ? 'The speech dependencies are not installed yet.'
                    : 'The Python wake-word support is not installed yet.')),
            if (voiceDependenciesError.isNotEmpty)
              Padding(
                  padding:
                      const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                  child: Text(voiceDependenciesError,
                      style: _theme.textTheme.bodySmall)),
            Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                    onPressed: voiceDependenciesRunning
                        ? null
                        : _installVoiceDependencies,
                    icon: const Icon(Icons.download_outlined, size: 18),
                    label: Text(verified
                        ? (speech
                            ? 'Check speech again'
                            : 'Check the wake word again')
                        : (speech
                            ? 'Install speech dependencies'
                            : 'Install wake-word support')))),
            Text(
                speech
                    ? 'Odessy runs without speech; typing works either way.'
                    : 'Odessy runs without a wake word; push-to-talk and typing still work.',
                style: _theme.textTheme.bodySmall),
          ],
          if (!voiceDependenciesRunning &&
              verified &&
              voiceDependenciesError.isNotEmpty)
            SetupMessage(
                error: true,
                text: voiceDependenciesError,
                actionLabel: 'Retry wake-word support',
                onAction: _installVoiceDependencies),
          // With both features chosen, the speech answer is above and the wake
          // word gets its own sentence rather than a shared "all good".
          if (speech && _wakeSelected && wakeInstalled)
            Padding(
                padding: const EdgeInsets.only(top: OdessyTokens.spaceCompact),
                child: Text(
                    wakeReady
                        ? 'Wake-word detection is ready: the model is verified and its Python support is importable. The microphone is checked when the session starts.'
                        : _wakeReadinessCopy(),
                    style: _theme.textTheme.bodySmall)),
        ]));
  }

  Future<void> _openAndFinish() async {
    if (launching) return;
    final installationId = c.context['installation_id'];
    if (installationId is! String || installationId.isEmpty) {
      setState(() => launchError =
          'The installation identity is unavailable, so setup cannot confirm a hand-off.');
      return;
    }
    setState(() {
      launching = true;
      launchError = '';
    });
    // The identifier is ours, not the helper's, and it is passed through the
    // launch so the receipt can only answer for this attempt.
    final launchId = LaunchAcknowledgement.newId();
    final acknowledgement = widget.acknowledgement ??
        BackendLaunchAcknowledgement(c.progressBackend, root: c.root);
    try {
      final launched =
          await c.call('package-launch', parameters: {'launch_id': launchId});
      if (!mounted) return;
      if (launched['launched'] != true) {
        setState(() => launchError =
            'Odessy did not start. Setup will stay open so you can retry or close.');
        return;
      }
      final state = await acknowledgement.waitFor(launchId);
      if (!mounted) return;
      if (state == launchReady || state == launchConfigurationRequired) {
        await _closeApplication();
        return;
      }
      setState(() => launchError = state == launchFailed
          ? 'Odessy started but reported that it could not finish starting. Setup stays open; use Retry or Close.'
          : 'Odessy was started but has not reported readiness yet. Setup stays open; use Retry or Close.');
    } catch (failure) {
      if (!mounted) return;
      setState(() => launchError =
          'Odessy could not be started: ${failure.toString().replaceFirst('Bad state: ', '')}');
    } finally {
      if (mounted) setState(() => launching = false);
    }
  }

  // ---------------------------------------------------------------- shell

  static const _titles = [
    'Welcome',
    'Installation folder',
    'Model and voice',
    'Review',
    'Install',
    'Finish',
  ];
  static const _subtitles = [
    'A local assistant owned by you.',
    'Choose where Odessy lives on this computer.',
    'Optional now; change it any time in settings.',
    'Exactly what will be written.',
    'Named stages, real progress.',
    'Open Odessy or close setup.',
  ];

  bool get _canContinue => switch (step) {
        0 => true,
        1 => c.root.trim().isNotEmpty &&
            !c.existingInstallation &&
            !_detectingVoice,
        2 => !_modelIncomplete &&
            (!voiceDownloadRequested ||
                (!voicePlanLoading &&
                    voicePlan['installable'] == true &&
                    (voicePlan['unavailable'] is List &&
                        (voicePlan['unavailable'] as List).isEmpty))) &&
            (!wakeRequested ||
                wakeInstalled ||
                (!wakePlanLoading &&
                    (wakePlan.isEmpty || wakePlan['installable'] == true))),
        3 => !reviewing && c.review.isNotEmpty,
        _ => true,
      };

  Future<void> _primary() async {
    final generation = _operationGeneration;
    bool active() => mounted && !_closing && generation == _operationGeneration;
    if (_working) return;
    if (step == 3) {
      _voiceSupportAdmitted = true;
      setState(() => step = 4);
      // Both downloads edit the selection, and an edit invalidates the reviewed
      // plan; the review is therefore rebuilt once, after the last one.
      var edited = false;
      if (role != 'execution' && voiceDownloadRequested) {
        final ok = await _installVoice();
        if (!active()) return;
        if (!ok) {
          setState(() => step = 3);
          return;
        }
        edited = true;
      }
      // The wake-word model is chosen on the same step and travels with the
      // installation. A failure here returns to that step, where the retry and
      // the skip live, instead of stranding the runtime half-claimed.
      if (_wakeSelected && !wakeInstalled) {
        final installed = await _installWake();
        if (!active()) return;
        if (!installed) {
          setState(() => step = 2);
          return;
        }
        edited = true;
      }
      if (edited) {
        await c.run('package-review');
        if (!active()) return;
        if (c.review.isEmpty) {
          setState(() => step = 3);
          return;
        }
      }
      await c.run('package-install');
      if (!active()) return;
      if (c.installed) {
        await c.run('context');
        if (!active()) return;
        if (_speechSelected ||
            (role != 'execution' && voiceDownloadRequested) ||
            (_wakeSelected && wakeInstalled)) {
          await _installVoiceDependencies();
          if (!active()) return;
        }
        setState(() => step = 5);
      }
    } else if (step == 5) {
      await _openAndFinish();
    } else {
      setState(() => step++);
      if (step == 3) {
        // Automatic review: reaching this step is the request to review.
        await _reviewNow();
        if (step == 3) unawaited(_refreshVoiceState());
      }
    }
  }

  Widget _body() {
    if (c.context.isEmpty || _detectingVoice) {
      return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const LinearProgressIndicator(),
        const SizedBox(height: OdessyTokens.spaceMedium),
        Text(c.error.isEmpty
            ? 'Preparing setup. This usually takes a few seconds.'
            : 'The installer package could not be verified. ${c.reason}'),
      ]);
    }
    return switch (step) {
      0 => _welcome(),
      1 => _machine(),
      2 => _modelAndVoice(),
      3 => _review(),
      4 => _progress(),
      _ => _finish(),
    };
  }

  Widget _managementSurface(InstalledManageController manage) =>
      Column(children: [
        Expanded(
            child: ManagePage(
                controller: manage,
                external: widget.payloadRoot.isNotEmpty,
                onOpenMaintenance: null)),
        Padding(
            padding: const EdgeInsets.all(OdessyTokens.spaceRegular),
            child: TextButton(
                onPressed: widget.mode == 'manage' || widget.mode == 'uninstall'
                    ? _closeApplication
                    : () => setState(() => management = null),
                child: Text(
                    widget.mode == 'manage' || widget.mode == 'uninstall'
                        ? 'Close'
                        : 'Back to setup'))),
      ]);

  @override
  Widget build(BuildContext context) {
    final manage = management;
    final managing =
        manage != null || widget.mode == 'manage' || widget.mode == 'uninstall';
    final title = widget.mode == 'uninstall'
        ? 'Uninstall Odessy'
        : managing
            ? 'Manage Odessy'
            : 'Odessy Setup';
    return MaterialApp(
        title: title,
        debugShowCheckedModeBanner: false,
        theme: odessyTheme(Brightness.dark),
        home: Scaffold(
            body: SafeArea(
                child: managing
                    ? Column(children: [
                        Padding(
                            padding: const EdgeInsets.symmetric(
                                horizontal: OdessyTokens.spaceLarge,
                                vertical: OdessyTokens.spaceRegular),
                            child: Row(children: [
                              const OdessyBrandMark(),
                              const SizedBox(width: OdessyTokens.spaceMedium),
                              Text(title, style: _theme.textTheme.titleLarge),
                            ])),
                        const Divider(height: 1),
                        // The management page reports its own failures; without
                        // this the setup step that produced its root stayed silent.
                        if (c.error.isNotEmpty)
                          Padding(
                              padding: const EdgeInsets.fromLTRB(
                                  OdessyTokens.spaceLarge,
                                  OdessyTokens.spaceMedium,
                                  OdessyTokens.spaceLarge,
                                  0),
                              child: SetupMessage(
                                  error: true,
                                  text: c.error,
                                  details: c.reason)),
                        Expanded(
                            child: manage == null
                                ? const Center(
                                    child: CircularProgressIndicator())
                                : _managementSurface(manage)),
                      ])
                    : SetupShell(
                        title: _titles[step],
                        subtitle: _subtitles[step],
                        stepLabel: 'Step ${step + 1} of ${_titles.length}',
                        footer: step < 4
                            ? SetupFooter(
                                primaryLabel:
                                    step == 3 ? 'Install' : 'Continue',
                                onPrimary:
                                    _working || !_canContinue ? null : _primary,
                                secondaryLabel: step == 0 ? null : 'Back',
                                onSecondary: step == 0
                                    ? null
                                    : _working
                                        ? null
                                        : _back,
                                busy: _working)
                            : step == 4
                                ? SetupFooter(
                                    primaryLabel: 'Continue',
                                    onPrimary: c.installed && !_working
                                        ? _primary
                                        : null,
                                    secondaryLabel: _working
                                        ? 'Cancel installation'
                                        : 'Back',
                                    onSecondary:
                                        _working ? _cancelInstallation : _back,
                                    busy: false,
                                    note: _working
                                        ? 'Cancelling stops future steps; completed work is kept.'
                                        : null)
                                : SetupFooter(
                                    primaryLabel: launching
                                        ? 'Opening Odessy…'
                                        : 'Open Odessy and finish',
                                    onPrimary: _openAndFinish,
                                    secondaryLabel: 'Close',
                                    onSecondary: _closeApplication,
                                    busy: launching,
                                    note:
                                        'Setup closes only after Odessy reports that it is ready. The downloaded setup file is kept.'),
                        child: _body()))));
  }
}

class _Bullet extends StatelessWidget {
  const _Bullet(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
      padding: const EdgeInsets.only(bottom: OdessyTokens.spaceCompact),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Icon(Icons.check_circle_outline, size: 16),
        const SizedBox(width: OdessyTokens.spaceCompact),
        Expanded(child: Text(text)),
      ]));
}
