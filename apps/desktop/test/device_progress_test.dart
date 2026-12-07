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
    await tester.tap(find.text('Details'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('chat-a'), findsOneWidget);
    expect(find.text('Exact arguments'), findsOneWidget);
    expect(find.text('Allow once'), findsOneWidget);
    expect(find.text('Reject'), findsOneWidget);
  });

  testWidgets(
      'inline progress preserves each target and hides unrelated activity',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: DeviceProgress(events: [
      SessionEvent(1, 'progress', {
        'message': 'device.status running on atlas (sim-atlas-001) · simulated'
      }),
      SessionEvent(2, 'progress', {
        'message':
            'device.status completed on nova (sim-nova-002) · health: ok · simulated'
      }),
      SessionEvent(3, 'progress', {
        'message': 'device.image completed on nova (sim-nova-002) · simulated'
      }),
      SessionEvent(4, 'progress', {'message': 'unrelated progress'}),
    ]))));
    expect(find.textContaining('atlas (sim-atlas-001)'), findsOneWidget);
    expect(find.textContaining('nova (sim-nova-002)'), findsNWidgets(2));
    expect(find.text('unrelated progress'), findsNothing);
    expect(find.byType(SelectableText), findsNWidgets(3));
  });
}
