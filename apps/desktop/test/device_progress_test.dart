import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/presentation/device_progress.dart';
import 'package:odessy_desktop/features/conversation/presentation/interaction_card.dart';

void main() {
  testWidgets(
      'device approval displays exact operation, identity, session and arguments',
      (tester) async {
    final session = DesktopSession(DemoApi());
    addTearDown(session.dispose);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: InteractionCard(controller: session, entry: {
      'id': 'approval-a',
      'kind': 'approval',
      'operation': 'device.status',
      'target_identity': {
        'host': 'atlas',
        'device_id': 'sim-atlas-001',
        'session_id': 'chat-a',
        'generation': 1,
        'simulated': true
      },
      'arguments': {'device_id': 'sim-atlas-001'},
      'expires_at': DateTime.now()
              .add(const Duration(minutes: 5))
              .millisecondsSinceEpoch /
          1000,
    })))));
    expect(find.text('device.status'), findsOneWidget);
    expect(find.textContaining('sim-atlas-001'), findsWidgets);
    expect(find.textContaining('chat-a'), findsNothing);
    expect(find.text('Exact arguments'), findsOneWidget);
    expect(find.text('Allow once'), findsOneWidget);
    expect(find.text('Reject'), findsOneWidget);
    await tester.tap(find.text('Details'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('chat-a'), findsOneWidget);
  });

  testWidgets('a completed nod adds no details row or spacing', (tester) async {
    final job = DeviceJob.fromJson({
      'id': 'job-a',
      'session_id': 'chat-a',
      'device_id': 'sim-atlas-001',
      'alias': 'atlas',
      'operation': 'servo.gesture',
      'state': 'completed',
      'generation': 1,
      'dispatched': true,
      'cancel_requested': false,
      'result': {'completed_repeats': 1, 'pwm_off_confirmed': true},
    });
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: Align(child: DeviceResultCard(job: job)))));
    expect(find.byType(ExpansionTile), findsNothing);
    expect(tester.getSize(find.byType(DeviceResultCard)).height, 0);
  });

  for (final simulated in [true, false, null]) {
    testWidgets('image caption respects recorded simulated flag: $simulated',
        (tester) async {
      final job = DeviceJob.fromJson({
        'id': 'job-image',
        'session_id': 'chat-a',
        'device_id': 'device-nova',
        'alias': 'nova',
        'operation': 'device.image',
        'state': 'completed',
        'generation': 1,
        'dispatched': true,
        'cancel_requested': false,
        'result': {if (simulated != null) 'simulated': simulated},
      });
      final image = base64Decode(
          'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNQmXbnPwAFDgKWks+QpwAAAABJRU5ErkJggg==');
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(body: DeviceResultCard(job: job, image: image))));
      await tester.pumpAndSettle();
      expect(
          find.byKey(const ValueKey('device-image-job-image')), findsOneWidget);
      expect(find.byType(ExpansionTile), findsNothing);
      expect(find.text('Simulated test image'),
          simulated == true ? findsOneWidget : findsNothing);
      expect(find.bySemanticsLabel('Simulated test image from nova'),
          simulated == true ? findsOneWidget : findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
}
