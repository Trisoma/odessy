import 'models.dart';

abstract interface class LiveVoiceConfigurationApi {
  Future<Json> applyVoiceConfiguration(String fingerprint);
}

class VoiceActionFailure implements Exception {
  const VoiceActionFailure(this.status, this.message);
  final int status;
  final String message;
  @override
  String toString() => message;
}

abstract interface class DesktopVoiceApi {
  Future<VoiceSnapshot> voiceState(String session);
  Future<VoiceSnapshot> voiceCommand(
    String session,
    String action, {
    String? captureId,
    String? interactionId,
  });
}

enum BackgroundSpeechDisposition { busy, skipped, attempted }

abstract interface class BackgroundResultVoiceApi {
  Future<BackgroundSpeechDisposition> announceBackgroundResult(
      String session, String job);
}

class VoiceSnapshot {
  VoiceSnapshot.fromJson(Json data) {
    if (data['supported'] is! bool || data['state'] is! String)
      throw const FormatException('Invalid voice state');
    supported = data['supported'] as bool;
    approvalVoiceSupported = data['approval_voice_supported'] == true;
    outputActive = data['output_active'] == true;
    state = data['state'] as String;
    captureId = data['capture_id'] as String?;
    host = data['recorder_host'] as String? ?? 'coordinator computer';
    message = data['message'] as String? ?? '';
    mode = data['mode'] as String? ?? 'push_to_talk';
  }
  late final bool supported, approvalVoiceSupported, outputActive;
  late final String state, host, message, mode;
  late final String? captureId;
}
