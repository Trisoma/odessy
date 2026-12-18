import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_desktop/app/periodic_poll.dart';

void main() {
  testWidgets('periodic poll serializes ticks and stops cleanly',
      (tester) async {
    var calls = 0;
    final gate = Completer<void>();
    final poll = PeriodicPoll(const Duration(seconds: 1), () async {
      calls++;
      if (calls == 1) await gate.future;
    });

    poll.start();
    expect(poll.active, isTrue);
    await tester.pump(const Duration(seconds: 1));
    expect(calls, 1);
    await tester.pump(const Duration(seconds: 1));
    expect(calls, 1);

    gate.complete();
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(calls, 2);

    poll.stop();
    expect(poll.active, isFalse);
    await tester.pump(const Duration(seconds: 2));
    expect(calls, 2);
  });
}
