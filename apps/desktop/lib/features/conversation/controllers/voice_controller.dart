import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../app/session_controller.dart';

/// A transcript the coordinator already admitted for [sessionId].
///
/// Submission is the backend's: it emits this after admitting the spoken turn.
/// The composer therefore displays it and never sends it a second time.
@immutable
class VoiceTranscript {
  const VoiceTranscript({
    required this.sessionId,
    required this.text,
    this.captureId,
  });
  final String sessionId, text;
  final String? captureId;
}

/// Bound to the existing API/session. No recorder, provider or permissions in Dart.
///
/// Lifecycle rules enforced here:
/// * nothing is captured, armed or played on construction or on [refresh];
/// * every reply is bound to the api/sid/epoch that issued it, so a late answer
///   from a previous target cannot overwrite the current state;
/// * changing target or disposing releases the previous audio owner instead of
///   leaving an orphan capture or overlapping playback behind.
class VoiceController extends ChangeNotifier {
  VoiceController(this.session) {
    session.addListener(_changed);
    _liveEvents = session.liveEvents.listen(_onLiveEvent);
    _changed();
  }
  final DesktopSession session;
  OdessyApi? _api;
  String? _sid;
  bool _disposed = false;
  int _epoch = 0;
  int _operation = 0, _event = 0;
  Future<void>? _refreshing;
  int _readVersion = 0;

  void _invalidateRead() {
    _readVersion++;
    _refreshing = null;
  }

  Future<VoiceSnapshot>? _starting, _enablingWake;
  Future<void>? _releasing;
  late final StreamSubscription<SessionEvent> _liveEvents;
  final _pendingBackgroundSpeech = <String>{};
  final _seenBackgroundJobs = <String>{};
  bool _chatVisible = false;
  bool _announcing = false;
  bool _speechScheduled = false;
  int _speechVersion = 0;

  void setChatVisible(bool visible) {
    _chatVisible = visible;
    if (!visible) _pendingBackgroundSpeech.clear();
  }

  void _onLiveEvent(SessionEvent event) {
    if (!_chatVisible || !session.connected || _releasing != null) return;
    final data = event.data, current = session.session;
    final origin = data['origin'];
    final job = data['job_id'];
    if (event.type == 'cursor_gap') _pendingBackgroundSpeech.clear();
    if (event.type == 'job' &&
        current?.conversationId != null &&
        data['type'] == 'collaboration.job' &&
        data['background'] == true &&
        data['state'] == 'completed' &&
        data['remote_state_unknown'] != true &&
        origin is Map &&
        origin['session_id'] == current!.id &&
        origin['conversation_id'] == current.conversationId &&
        job is String &&
        RegExp(r'^[0-9a-f]{32}$').hasMatch(job) &&
        _seenBackgroundJobs.add(job)) {
      if (_seenBackgroundJobs.length > 256) {
        _seenBackgroundJobs.remove(_seenBackgroundJobs.first);
      }
      if (snapshot?.outputActive == false) return;
      if (_pendingBackgroundSpeech.length >= 64) {
        _pendingBackgroundSpeech.remove(_pendingBackgroundSpeech.first);
      }
      _pendingBackgroundSpeech.add(job);
    }
    _scheduleBackgroundSpeech();
  }

  void _scheduleBackgroundSpeech() {
    _speechVersion++;
    if (_speechScheduled || _announcing || _pendingBackgroundSpeech.isEmpty) {
      return;
    }
    _speechScheduled = true;
    scheduleMicrotask(() {
      _speechScheduled = false;
      unawaited(_announceBackgroundSpeech());
    });
  }

  Future<void> _announceBackgroundSpeech() async {
    final api = _api, sid = _sid, epoch = _epoch;
    if (_disposed ||
        !_chatVisible ||
        !session.connected ||
        sid == null ||
        api is! BackgroundResultVoiceApi ||
        _pendingBackgroundSpeech.isEmpty ||
        session.busy ||
        session.stopping ||
        session.session?.running == true ||
        session.session?.pending.isNotEmpty != false ||
        busy ||
        _releasing != null ||
        snapshot?.outputActive != true ||
        !const {'idle', 'listening'}.contains(snapshot?.state)) {
      return;
    }
    final job = _pendingBackgroundSpeech.first;
    final version = _speechVersion;
    _announcing = true;
    try {
      final status = await (api as BackgroundResultVoiceApi)
          .announceBackgroundResult(sid, job);
      if (_epoch == epoch && status != BackgroundSpeechDisposition.busy) {
        _pendingBackgroundSpeech.remove(job);
      }
    } catch (_) {
      // The request may have reached the player; never replay uncertain speech.
      if (_epoch == epoch) _pendingBackgroundSpeech.remove(job);
    } finally {
      _announcing = false;
      if (version != _speechVersion ||
          (_pendingBackgroundSpeech.isNotEmpty &&
              _pendingBackgroundSpeech.first != job)) {
        _scheduleBackgroundSpeech();
      }
    }
  }

  VoiceSnapshot? snapshot;
  VoiceTranscript? transcript;
  String error = '';
  bool busy = false;
  String? approvalId;
  String approvalHeard = '';
  String? _approvalBinding;
  final _observedApprovals = <String>{};
  final _activeApprovalSessions = <String>{};
  bool get approvalVoiceAvailable =>
      supported && snapshot?.approvalVoiceSupported == true;

  void _observeApprovals() {
    final sid = _sid;
    if (sid == null || wakeMode) return;
    if (approvalId != null &&
        hasCapture &&
        !(session.session?.pending.any((e) =>
                e['id'] == approvalId && jsonEncode(e) == _approvalBinding) ??
            false)) {
      scheduleMicrotask(() => release());
      return;
    }
    final entries = session.session?.pending
            .where((e) => e['kind'] == 'approval')
            .toList() ??
        [];
    if (_activeApprovalSessions.add(sid)) {
      for (final e in entries) {
        _observedApprovals.add('$sid/${e['id']}');
      }
      return;
    }
    for (final e in entries) {
      final key = '$sid/${e['id']}';
      if (e['allowed_channels'] is! List ||
          !(e['allowed_channels'] as List).contains('voice') ||
          _observedApprovals.contains(key) ||
          !approvalVoiceAvailable ||
          snapshot?.outputActive != true ||
          busy ||
          speaking ||
          hasCapture) {
        continue;
      }
      _observedApprovals.add(key);
      scheduleMicrotask(() => approvalCommand(e, 'speak_approval'));
    }
  }

  Future<void> approvalCommand(Json entry, String action) async {
    if (!approvalVoiceAvailable ||
        wakeMode ||
        session.session?.pending.length != 1 ||
        !session.session!.pending.any((e) => identical(e, entry)) ||
        speaking ||
        busy) {
      return;
    }
    final sid = _sid, api = _api, epoch = _epoch;
    if (api is! DesktopVoiceApi || sid == null) return;
    final id = entry['id'];
    if (id is! String) return;
    final stamp = jsonEncode(entry);
    if (action == 'finish_capture' &&
        (approvalId != id || _approvalBinding != stamp)) {
      await release();
      return;
    }
    if (action == 'start_capture') {
      approvalHeard = '';
      _approvalBinding = stamp;
    }
    if (approvalId != id) approvalHeard = '';
    approvalId = id;
    busy = true;
    error = '';
    notifyListeners();
    Future<VoiceSnapshot>? starting;
    try {
      final task = (api as DesktopVoiceApi).voiceCommand(sid, action,
          captureId: snapshot?.captureId, interactionId: id);
      if (action == 'start_capture' || action == 'speak_approval') {
        _starting = starting = task;
      }
      final value = await task;
      if (!_disposed && epoch == _epoch && _sid == sid) {
        snapshot = value;
        _invalidateRead();
      }
    } catch (failure) {
      if (!_disposed && epoch == _epoch) {
        error = failure is VoiceActionFailure
            ? failure.message
            : 'Audio unavailable. Use the approval card.';
      }
    } finally {
      if (starting != null && identical(_starting, starting)) _starting = null;
      if (!_disposed && epoch == _epoch) {
        busy = false;
        notifyListeners();
      }
    }
  }

  bool get recording => snapshot?.state == 'recording';
  bool get transcribing => snapshot?.state == 'transcribing';
  bool get preparing => snapshot?.state == 'preparing';
  bool get cancelling => snapshot?.state == 'cancelling';
  bool get speaking => snapshot?.state == 'speaking';
  bool get wakeMode => snapshot?.mode == 'wake';
  bool get supported => snapshot?.supported == true && session.connected;
  String get state => snapshot?.state ?? 'unavailable';
  String get message => snapshot?.message ?? '';
  String? get captureId => snapshot?.captureId;
  bool get hasCapture => snapshot?.captureId != null;

  /// Offered only for idle, non-wake audio. A failed action may be retried.
  bool get canStartCapture =>
      supported &&
      (session.session?.pending.isEmpty ?? true) &&
      !busy &&
      !wakeMode &&
      !hasCapture &&
      !transcribing &&
      !preparing &&
      !cancelling;
  bool get canFinishCapture => supported && !busy && recording && hasCapture;
  bool get canCancelCapture => supported && hasCapture;
  bool get canEnableWake => supported && !busy && !wakeMode;
  bool get canDisableWake => supported && wakeMode;
  bool get canTestInput =>
      supported && !busy && !wakeMode && !hasCapture && !transcribing;
  bool get canTestOutput => supported && !busy && !transcribing;

  void _changed() {
    if (!session.connected) _pendingBackgroundSpeech.clear();
    final sid = session.session?.id;
    if (!identical(_api, session.api) || _sid != sid) {
      final previousApi = _api, previousSid = _sid, previous = snapshot;
      final starting = _starting;
      _starting = null;
      _enablingWake = null;
      if (previousSid != null && previousApi is DesktopVoiceApi) {
        unawaited(
          _releaseOwner(
            previousApi as DesktopVoiceApi,
            previousSid,
            previous,
            starting,
          ),
        );
      }
      _pendingBackgroundSpeech.clear();
      _seenBackgroundJobs.clear();
      _api = session.api;
      _sid = sid;
      _epoch++;
      approvalId = null;
      approvalHeard = '';
      _approvalBinding = null;
      snapshot = null;
      transcript = null;
      error = '';
      busy = false;
      _event = 0;
      _refreshing = null;
      if (sid != null) unawaited(refresh());
    }
    for (final event in (session.session?.events ?? <SessionEvent>[]).where(
      (e) => e.id > _event,
    )) {
      _event = event.id;
      if (event.type == 'voice_state') {
        try {
          snapshot = VoiceSnapshot.fromJson(event.data);
          _invalidateRead();
          if (!_disposed) notifyListeners();
        } catch (_) {
          /* Unknown event remains in activity. */
        }
      } else if (event.type == 'voice_approval') {
        final id = event.data['interaction_id'];
        if (wakeMode &&
            id is String &&
            (session.session?.pending.any((e) => e['id'] == id) ?? false)) {
          approvalId = id;
          approvalHeard = '';
        }
      } else if (event.type == 'voice_transcript') {
        final text = event.data['text'], captured = _sid;
        if (captured != null && text is String && text.trim().isNotEmpty) {
          if (approvalId != null &&
              ((wakeMode && event.data['interaction_id'] == approvalId) ||
                  (!wakeMode &&
                      snapshot?.captureId != null &&
                      event.data['capture_id'] == snapshot?.captureId))) {
            approvalHeard = text.trim();
          }
          if (event.data['interaction_id'] != null) {
            if (!_disposed) notifyListeners();
            continue;
          }
          transcript = VoiceTranscript(
            sessionId: captured,
            text: text.trim(),
            captureId: event.data['capture_id'] as String?,
          );
          if (!_disposed) notifyListeners();
        }
      }
    }
    _observeApprovals();
    if (snapshot?.outputActive == false) _pendingBackgroundSpeech.clear();
    _scheduleBackgroundSpeech();
  }

  Future<void> refresh() async {
    final api = _api, sid = _sid, epoch = _epoch;
    if (api is! DesktopVoiceApi || sid == null) return;
    final pending = _refreshing;
    if (pending != null) return pending;
    final task = _refresh(api as DesktopVoiceApi, sid, epoch, _readVersion);
    _refreshing = task;
    try {
      await task;
    } finally {
      if (identical(_refreshing, task)) _refreshing = null;
    }
  }

  Future<void> _refresh(
    DesktopVoiceApi api,
    String sid,
    int epoch,
    int readVersion,
  ) async {
    try {
      final value = await api.voiceState(sid);
      if (!_disposed && epoch == _epoch && readVersion == _readVersion) {
        snapshot = value;
        if (!value.outputActive) _pendingBackgroundSpeech.clear();
        _scheduleBackgroundSpeech();
        notifyListeners();
      }
    } catch (_) {
      if (!_disposed && epoch == _epoch && readVersion == _readVersion) {
        error = 'Desktop audio unavailable. Text remains available.';
        notifyListeners();
      }
    }
  }

  Future<void> command(String action) async {
    if (const {'start_capture', 'finish_capture'}.contains(action) &&
        (session.session?.pending.any((e) => e['kind'] == 'approval') ??
            false)) {
      return;
    }
    if (session.promptBlocked &&
        const {
          'start_capture',
          'finish_capture',
          'enable_wake',
        }.contains(action)) {
      return;
    }
    if (action == 'cancel_capture' && snapshot?.mode == 'wake') {
      action = 'disable_wake';
    }
    final api = _api, sid = _sid, epoch = _epoch;
    if (_releasing != null ||
        api is! DesktopVoiceApi ||
        sid == null ||
        (busy &&
            action != 'cancel_capture' &&
            action != 'stop_playback' &&
            action != 'disable_wake')) {
      return;
    }
    final operation = ++_operation;
    busy = true;
    error = '';
    notifyListeners();
    final pending = session.session?.pending ?? [];
    final interaction =
        pending.length == 1 ? pending.first['id'] as String? : null;
    Future<VoiceSnapshot>? starting;
    try {
      final task = (api as DesktopVoiceApi).voiceCommand(
        sid,
        action,
        captureId: snapshot?.captureId,
        interactionId: interaction,
      );
      if (const {
        'start_capture',
        'enable_wake',
        'test_input',
        'test_output',
      }.contains(action)) {
        _starting = starting = task;
        if (action == 'enable_wake') _enablingWake = task;
      }
      final value = await task;
      if (!_disposed && epoch == _epoch && operation == _operation) {
        _invalidateRead();
        snapshot = value;
      }
    } catch (failure) {
      if (!_disposed && epoch == _epoch && operation == _operation) {
        error = failure is VoiceActionFailure
            ? failure.message
            : 'Audio action failed. Check voice settings or answer in text; no model request was retried.';
      }
    } finally {
      if (starting != null && identical(_starting, starting)) _starting = null;
      if (identical(_enablingWake, starting)) _enablingWake = null;
      if (!_disposed && epoch == _epoch && operation == _operation) {
        busy = false;
        notifyListeners();
        unawaited(refresh());
      }
    }
  }

  /// Releases the audio owner this controller currently drives.
  ///
  /// For an explicit shell-level release (leaving the conversation) or a
  /// session change. It never starts capture and ignores failures: a revoked or
  /// closed target simply stays released.
  Future<void> release(
      {bool stopPlayback = true, bool keepWake = false}) async {
    if (keepWake && (wakeMode || _enablingWake != null)) return;
    final releasing = _releasing;
    if (releasing != null) return releasing;
    final api = _api, sid = _sid, value = snapshot, starting = _starting;
    _starting = null;
    _enablingWake = null;
    _forgetLocal();
    try {
      if (api is DesktopVoiceApi && sid != null) {
        final task = _releaseOwner(
          api as DesktopVoiceApi,
          sid,
          value,
          starting,
          stopPlayback: stopPlayback,
        );
        _releasing = task;
        await task;
      }
    } finally {
      _releasing = null;
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> _releaseOwner(
    DesktopVoiceApi api,
    String sid,
    VoiceSnapshot? value,
    Future<VoiceSnapshot>? starting, {
    bool stopPlayback = true,
  }) async {
    if (starting != null) {
      try {
        value = await starting;
      } catch (_) {
        try {
          value = await api.voiceState(sid);
        } catch (_) {
          // Attempt release using the last known owner.
        }
      }
    }
    if (value != null && _ownedAudio(value)) {
      await _release(api, sid, value, stopPlayback: stopPlayback);
    }
  }

  void _forgetLocal() {
    _pendingBackgroundSpeech.clear();
    _epoch++;
    approvalId = null;
    approvalHeard = '';
    _approvalBinding = null;
    snapshot = null;
    transcript = null;
    error = '';
    busy = false;
    _refreshing = null;
  }

  bool _ownedAudio(VoiceSnapshot value) =>
      value.mode == 'wake' ||
      value.captureId != null ||
      const {
        'recording',
        'preparing',
        'transcribing',
        'speaking',
        'listening',
      }.contains(value.state);

  /// Best effort, bounded to the target it was issued for.
  Future<void> _release(
    DesktopVoiceApi api,
    String sid,
    VoiceSnapshot value, {
    bool stopPlayback = true,
  }) async {
    final epoch = _epoch;
    Future<void> send(String action, {String? capture}) async {
      try {
        await api.voiceCommand(sid, action, captureId: capture);
      } catch (_) {
        // Released or unreachable is the intended end state.
      }
    }

    final capture = value.captureId;
    if (capture != null) await send('cancel_capture', capture: capture);
    if (value.mode == 'wake') await send('disable_wake');
    if (stopPlayback && value.state == 'speaking') await send('stop_playback');
    // The released target's own stream is authoritative for its final state;
    // re-reading is only useful while this controller still owns it.
    if (!_disposed && epoch == _epoch && _sid == sid) unawaited(refresh());
  }

  @override
  void dispose() {
    unawaited(_liveEvents.cancel());
    if (_disposed) return;
    final api = _api, sid = _sid, value = snapshot;
    _disposed = true;
    _epoch++;
    session.removeListener(_changed);
    if (api is DesktopVoiceApi && sid != null) {
      unawaited(_releaseOwner(api as DesktopVoiceApi, sid, value, _starting));
    }
    super.dispose();
  }
}
