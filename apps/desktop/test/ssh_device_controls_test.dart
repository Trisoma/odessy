import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/ssh_connection_controller.dart';
import 'package:odessy_desktop/features/devices/presentation/ssh_device_controls.dart';

import 'ssh_connection_test.dart' show FakeSsh;
import 'ssh_direct_connect_test.dart' show mount;

class FleetSsh extends FakeSsh
    implements
        SshManagedDeviceApi,
        SshHardwareApi,
        SshExecutionApi,
        MultiHostSshApi {
  final targets = <String, Map<String, dynamic>>{
    'host_a': {
      'host_id': 'host_a',
      'alias': 'a@example',
      'display_name': 'Camera A',
      'port': 22,
      'fingerprint': 'SHA256:a',
      'generation': 'gen-host_a',
      'connected': true,
      'monitoring': true,
      'authentication': 'agent',
      'temporary': true,
      'password_required': false,
    },
    'host_b': {
      'host_id': 'host_b',
      'alias': 'b@example',
      'display_name': 'Device B',
      'port': 22,
      'fingerprint': 'SHA256:b',
      'generation': 'gen-host_b',
      'connected': true,
      'monitoring': true,
      'authentication': 'agent',
      'temporary': true,
      'password_required': false,
    },
  };
  final devices = <Map<String, dynamic>>[
    {
      'id': 'device-a',
      'host_id': 'host_a',
      'alias': 'Camera A hardware',
      'capabilities': ['device.status', 'device.image'],
    },
    {
      'id': 'device-b',
      'host_id': 'host_b',
      'alias': 'Device B hardware',
      'capabilities': ['device.status', 'device.image', 'servo.move'],
    },
  ];
  final connections = <Map<String, dynamic>>[];
  final renameCalls = <(String, String)>[];
  final enableHardwareCalls = <String>[];
  final enableExecutionCalls = <String>[];
  String selectedHost = 'host_a';

  @override
  Future<Json> sshTarget() async => {
        'schema_version': 1,
        'target': targets[selectedHost],
        'targets': targets.values.toList(growable: false),
      };
  @override
  Future<Json> connectNamedSsh(String target,
          {int? port,
          String password = '',
          required String displayName}) async =>
      sshTarget();
  @override
  Future<Json> sshHardwareStatus() async =>
      {'devices': devices.toList(growable: false)};
  @override
  Future<Json> enableSshHardware(String hostId) async {
    enableHardwareCalls.add(hostId);
    return sshHardwareStatus();
  }

  @override
  Future<Json> renameSshHardware(String deviceId, String alias) async {
    for (final device in devices) {
      if (device['id'] == deviceId) device['alias'] = alias;
    }
    return sshHardwareStatus();
  }

  @override
  Future<Json> disableSshHardware(String deviceId) async {
    devices.removeWhere((device) => device['id'] == deviceId);
    return sshHardwareStatus();
  }

  @override
  Future<Json> renameSshDeviceTarget(String hostId, String displayName) async {
    renameCalls.add((hostId, displayName));
    targets[hostId]!['display_name'] = displayName;
    for (final device in devices) {
      if (device['host_id'] == hostId) device['alias'] = displayName;
    }
    return sshTarget();
  }

  @override
  Future<Json> sshExecutionStatus() async => {
        'execution': connections.isEmpty ? null : connections.first,
        'connections': connections.toList(growable: false),
        'multi_host': true,
      };
  @override
  Future<Json> enableSshExecution() async {
    final row = targets[selectedHost]!;
    _connect(row);
    return sshExecutionStatus();
  }

  void _connect(Map<String, dynamic> row) {
    final hostId = row['host_id'] as String;
    if (connections.any((connection) => connection['host_id'] == hostId)) {
      return;
    }
    connections.add({
      'target': row['alias'],
      'alias': row['alias'],
      'name': row['display_name'],
      'port': row['port'],
      'execution': true,
      'connection_id': 'conn-$hostId',
      'host_id': hostId,
      'platform': 'POSIX shell',
      'sandbox': 'none',
      'temporary': true,
    });
  }

  @override
  Future<Json> disableSshExecution() async {
    connections.clear();
    return sshExecutionStatus();
  }

  @override
  Future<Json> enableSshExecutionForHost(String hostId) async {
    enableExecutionCalls.add(hostId);
    _connect(targets[hostId]!);
    return sshExecutionStatus();
  }

  @override
  Future<Json> disconnectSshDevice(String connectionId) async {
    connections.removeWhere(
        (connection) => connection['connection_id'] == connectionId);
    return sshExecutionStatus();
  }
}

MonitoringHost host(String id, String name) => MonitoringHost.fromJson({
      'host_id': id,
      'display_name': name,
      'trust': {'state': 'unknown'},
      'connectivity': {'state': 'online'},
      'monitoring_access': 'allowed',
      'connection': {'method': 'ssh', 'alias': 'a@example'},
      'stale_groups': <String>[],
    });

Future<void> showDevice(
  WidgetTester tester,
  SshConnectionController controller,
  String id,
  String name, {
  Future<void> Function()? onRename,
}) async {
  await tester.pumpWidget(MaterialApp(
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(2)),
      child: child!,
    ),
    home: Scaffold(
      body: SingleChildScrollView(
        child: SshDeviceControls(
          key: ValueKey(id),
          controller: controller,
          host: host(id, name),
          onRename: onRename,
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> tapControl(WidgetTester tester, Finder control) async {
  await tester.ensureVisible(control);
  await tester.tap(control);
  await tester.pumpAndSettle();
}

void main() {
  final hardware = find.byKey(const Key('ssh-enable-hardware'));
  final execution = find.byKey(const Key('ssh-execution'));

  testWidgets('Devices controls affect only the displayed host at 200% text',
      (tester) async {
    final api = FleetSsh();
    await api.enableSshExecution(); // A already has a command grant.
    final controller = SshConnectionController(api);
    var refreshes = 0;
    await showDevice(tester, controller, 'host_b', 'Device B',
        onRename: () async => refreshes++);
    expect(find.text('Device B hardware'), findsOneWidget);
    expect(find.text('Camera A hardware'), findsNothing);

    await tapControl(tester, hardware);
    expect(find.text('Enable camera and mount for Device B?'), findsOneWidget);
    await tapControl(tester, find.text('Enable'));
    expect(api.enableHardwareCalls, ['host_b']);
    expect(api.connections.single['host_id'], 'host_a');

    await tapControl(tester, execution);
    expect(api.enableExecutionCalls, ['host_b']);
    expect(api.connections.map((row) => row['host_id']), ['host_a', 'host_b']);
    expect(find.text('SSH command target: b@example'), findsOneWidget);

    await tapControl(tester, find.byKey(const Key('ssh-rename-device')));
    await tester.enterText(find.byType(TextFormField), 'Renamed B');
    await tapControl(tester, find.widgetWithText(FilledButton, 'Rename'));
    expect(api.renameCalls, [('host_b', 'Renamed B')]);
    expect(refreshes, 1);
    expect(api.devices.map((row) => row['alias']),
        ['Camera A hardware', 'Renamed B']);

    await tapControl(tester, execution);
    expect(api.connections.single['host_id'], 'host_a');
    expect(api.devices.length, 2);
    await tapControl(tester, find.text('Disable camera and mount'));
    expect(api.devices.single['host_id'], 'host_a');
    expect(api.connections.single['host_id'], 'host_a');
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
    controller.dispose();
  });

  for (final change in ['rebind', 'reconnect', 'switch']) {
    testWidgets('hardware confirmation does not survive $change',
        (tester) async {
      final original = FleetSsh();
      final controller = SshConnectionController(original);
      final replacement = FleetSsh();
      await showDevice(tester, controller, 'host_b', 'Device B');
      await tapControl(tester, hardware);
      if (change == 'rebind') {
        controller.bind(replacement);
      } else if (change == 'reconnect') {
        original.targets['host_b']!['generation'] = 'reconnected';
        await controller.load();
      } else {
        await showDevice(tester, controller, 'host_a', 'Camera A');
      }
      await tester.pumpAndSettle();
      await tapControl(tester, find.text('Enable'));
      expect(original.enableHardwareCalls, isEmpty);
      expect(replacement.enableHardwareCalls, isEmpty);
      await tester.pumpWidget(const SizedBox.shrink());
      controller.dispose();
    });
  }

  testWidgets(
      'standalone SSH settings can revoke hardware without a selected host',
      (tester) async {
    final api = FleetSsh()..selectedHost = '';
    final controller = await mount(tester, api, size: const Size(1100, 1800));
    try {
      expect(find.text('Camera A hardware'), findsOneWidget);
      expect(find.text('Device B hardware'), findsOneWidget);
      expect(hardware, findsNothing);
      await tapControl(tester, find.text('Disable camera and mount').last);
      expect(api.devices.single['host_id'], 'host_a');
    } finally {
      controller.dispose();
    }
  });
}
