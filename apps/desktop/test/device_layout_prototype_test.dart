import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';

import 'package:odessy_desktop/app/setup/disconnected_api.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/features/devices/controllers/device_monitoring_controller.dart';
import 'package:odessy_desktop/features/devices/presentation/device_layout_prototype.dart';

void main() {
  testWidgets(
      'Devices page has a useful offline state without inventing devices',
      (tester) async {
    tester.view.physicalSize = const Size(1200, 850);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final monitor = DeviceMonitoringController()..bind(DisconnectedApi());

    addTearDown(monitor.dispose);

    await tester.pumpWidget(MaterialApp(
      theme: odessyTheme(Brightness.dark),
      home: Scaffold(
        body: DeviceLayoutPrototype(
          monitor: monitor,
          themeControl: const SizedBox.shrink(),
        ),
      ),
    ));
    await tester.pumpAndSettle();

    expect(find.text('Devices'), findsOneWidget);
    expect(find.text('Monitoring unavailable'), findsOneWidget);
    expect(
        find.text(
            'No device data. Check that the monitoring service is running.'),
        findsOneWidget);
    expect(find.text('Run status check'), findsNothing);
    final scroll = tester.state<ScrollableState>(find.byType(Scrollable).first);
    expect(scroll.position.maxScrollExtent, 0);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Stale and restricted samples never appear as live meters',
      (tester) async {
    MonitoringHost host(String id,
            {String access = 'allowed', List<String>? stale}) =>
        MonitoringHost.fromJson({
          'host_id': 'host_$id',
          'display_name': id,
          'trust': {'state': 'paired'},
          'connectivity': {'state': 'online'},
          'monitoring_access': access,
          if (stale != null) 'stale_groups': stale,
          'sample': {
            'cpu': {'status': 'ok', 'utilization_percent': 13},
            'memory': {'status': 'ok', 'utilization_percent': 37},
          },
        });
    final monitor = DeviceMonitoringController()
      ..hosts = [
        host('partial', stale: ['cpu']),
        host('restricted', access: 'denied', stale: []),
        host('unknown_freshness'),
      ];
    addTearDown(monitor.dispose);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: DeviceLayoutPrototype(
      monitor: monitor,
      themeControl: const SizedBox.shrink(),
    ))));
    expect(find.text('13%'), findsNothing);
    expect(find.text('37%'), findsOneWidget);
    expect(find.text('Monitoring access denied'), findsOneWidget);
    expect(find.text('1 of 3 reporting'), findsOneWidget);
  });
}
