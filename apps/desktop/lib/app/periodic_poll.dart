import 'dart:async';

/// A periodic callback that never overlaps itself.
///
/// Controllers keep their own disposed/epoch checks; this only owns the timer
/// lifecycle and in-flight guard shared by polling loops.
class PeriodicPoll {
  PeriodicPoll(this.interval, this._callback);

  final Duration interval;
  final FutureOr<void> Function() _callback;
  Timer? _timer;
  bool _running = false;

  bool get active => _timer != null;

  void start() {
    _timer?.cancel();
    _timer = Timer.periodic(interval, (_) => _tick());
  }

  void stop() {
    _timer?.cancel();
    _timer = null;
  }

  Future<void> _tick() async {
    if (_running) return;
    _running = true;
    try {
      await _callback();
    } finally {
      _running = false;
    }
  }
}
