import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:odessy_client/odessy_client.dart';

/// Reads recorded jobs and images; never dispatches, retries, or approves work.
class DeviceResultsController extends ChangeNotifier {
  DeviceJobsApi? _api;
  String? _sid, _cid;
  Object? _stamp;
  int _epoch = 0;
  bool _disposed = false;
  List<DeviceJob> jobs = const [];
  final Map<String, Uint8List> images = {};
  String? error;
  bool loading = false;

  void observe(OdessyApi transport, Session? snapshot, bool connected) {
    final api = transport is DeviceJobsApi ? transport as DeviceJobsApi : null;
    final sid = connected ? snapshot?.id : null;
    final cid = snapshot?.conversationId;
    if (!identical(api, _api) || sid != _sid || cid != _cid) {
      ++_epoch;
      _api = api;
      _sid = sid;
      _cid = cid;
      _stamp = null;
      jobs = const [];
      images.clear();
      error = null;
      loading = false;
    }
    if (api == null || sid == null || snapshot == null) return;
    final updates =
        snapshot.events.where((e) => e.data['device_job_id'] is String);
    final stamp = (sid, updates.lastOrNull?.id);
    if (stamp == _stamp) return;
    _stamp = stamp;
    unawaited(_read(api, sid, cid, ++_epoch));
  }

  bool _current(int epoch) => !_disposed && epoch == _epoch;
  Future<void> _read(
      DeviceJobsApi api, String sid, String? cid, int epoch) async {
    loading = true;
    try {
      final history = api is ConversationDeviceJobsApi && cid != null
          ? api as ConversationDeviceJobsApi
          : null;
      final values = history == null
          ? await api.deviceJobs(sid)
          : await history.conversationDeviceJobs(cid!);
      if (!_current(epoch)) return;
      if (values.any((job) =>
          history == null ? job.sessionId != sid : job.conversationId != cid)) {
        throw StateError('Device owner changed');
      }
      jobs = values;
      error = null;
      notifyListeners();
      for (final job in values) {
        if (job.artifact == null || images.containsKey(job.id)) continue;
        try {
          final bytes = history == null
              ? await api.deviceArtifact(job)
              : await history.conversationDeviceArtifact(cid!, job);
          if (!_current(epoch)) return;
          images[job.id] = bytes;
        } catch (_) {
          if (!_current(epoch)) return;
          error = 'Image unavailable. No operation was rerun.';
        }
      }
    } catch (_) {
      if (!_current(epoch)) return;
      // Older services have no device-job endpoint. Do not invent results.
      if (jobs.isNotEmpty || _stamp is (String, int)) {
        error =
            'Recorded device results are unavailable. No operation was rerun.';
      }
    } finally {
      if (_current(epoch)) {
        loading = false;
        notifyListeners();
      }
    }
  }

  @override
  void dispose() {
    _disposed = true;
    ++_epoch;
    super.dispose();
  }
}
