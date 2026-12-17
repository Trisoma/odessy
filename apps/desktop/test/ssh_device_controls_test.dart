import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/ssh_connection_controller.dart';
import 'package:odessy_desktop/features/devices/presentation/ssh_device_controls.dart';

class FleetSsh
    implements
        SshConnectionApi,
        SshDeviceTargetApi,
        SshManagedDeviceApi,
        TemporarySshConnectionApi,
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
  final disconnectCalls = <String>[];
  String selectedHost = 'host_a';

  @override
  Future<Json> sshTarget() async => {
        'schema_version': 1,
        'target': targets[selectedHost],
        'targets': targets.values.toList(growable: false),
      };
  @override
  Future<Json> sshAliases() async => {
        'schema_version': 1,
        'aliases': [
          {'alias': 'a@example'},
          {'alias': 'b@example'},
        ],
      };
  @override
  Future<Json> inspectSshAlias(String alias) async => {
        'schema_version': 1,
        'identity': {
          'alias': alias,
          'hostname': alias.split('@').last,
          'user': alias.split('@').first,
          'port': 22,
          'endpoint': alias,
          'known': true,
          'known_fingerprints': ['SHA256:fixture'],
          'discovered_fingerprints': ['SHA256:fixture'],
          'changed': false,
        },
      };
  @override
  Future<Json> testSshAlias(String alias) async => {
        'schema_version': 1,
        'test': {'ok': true, 'code': 'SSH_OK'},
      };
  @override
  Future<Json> saveSshTarget(String alias, {String displayName = ''}) async =>
      sshTarget();
  @override
  Future<Json> removeSshTarget() async =>
      {'schema_version': 1, 'removed': true};
  @override
  Future<Json> sshComputer() async => {
        'schema_version': 1,
        'computer': {
          'method': 'ssh',
          'readiness': 'ready',
          'status': {
            'connectivity': 'online',
            'observed_at': '2026-11-11T12:00:00Z',
          },
          'capabilities': {
            'transport': true,
            'monitoring': true,
            'execution': false,
            'workspace': false,
          },
        },
      };
  @override
  Future<Json> connectSsh(String target,
          {int? port, String password = ''}) async =>
      sshTarget();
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
    disconnectCalls.add(connectionId);
    connections.removeWhere(
        (connection) => connection['connection_id'] == connectionId);
    return sshExecutionStatus();
  }

  @override
  Future<Json> removeSshDeviceTarget(String hostId) async {
    targets.remove(hostId);
    return sshTarget();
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

void main() {
  testWidgets(
      'SSH device controls bind actions to the requested host and keep peers intact',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final api = FleetSsh();
    final controller = SshConnectionController(api);
    await controller.load();
    var renameRefreshes = 0;
    final hostA = host('host_a', 'Camera A');
    final hostB = host('host_b', 'Device B');

    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: SshDeviceControls(
                    key: const ValueKey('host_b'),
                    controller: controller,
                    host: hostB,
                    onRename: () async => renameRefreshes++)))));
    await tester.pumpAndSettle();
    expect(find.text('Device B hardware'), findsOneWidget);
    expect(find.text('Camera A hardware'), findsNothing);
    expect(find.byKey(const Key('ssh-execution')), findsOneWidget);
    expect(find.text('Use for agent commands'), findsOneWidget);

    await tester.tap(find.byKey(const Key('ssh-enable-hardware')));
    await tester.pumpAndSettle();
    expect(find.text('Enable camera and mount for Device B?'), findsOneWidget);
    await tester.tap(find.text('Enable'));
    await tester.pumpAndSettle();
    expect(api.enableHardwareCalls, ['host_b']);

    await tester.tap(find.byKey(const Key('ssh-execution')));
    await tester.pumpAndSettle();
    expect(api.enableExecutionCalls, ['host_b']);
    expect(api.connections.single['host_id'], 'host_b');
    expect(find.text('SSH command target: b@example'), findsOneWidget);

    await tester.tap(find.byKey(const Key('ssh-rename-device')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField), 'Renamed B');
    await tester.tap(find.widgetWithText(FilledButton, 'Rename'));
    await tester.pumpAndSettle();
    expect(api.renameCalls, [('host_b', 'Renamed B')]);
    expect(renameRefreshes, 1);
    expect(api.targets['host_b']!['display_name'], 'Renamed B');
    expect(api.targets['host_a']!['display_name'], 'Camera A');
    expect(api.devices.firstWhere((d) => d['id'] == 'device-a')['alias'],
        'Camera A hardware');
    expect(api.devices.firstWhere((d) => d['id'] == 'device-b')['alias'],
        'Renamed B');

    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: SshDeviceControls(
                    key: const ValueKey('host_a'),
                    controller: controller,
                    host: hostA)))));
    await tester.pumpAndSettle();
    expect(find.text('Camera A hardware'), findsOneWidget);
    expect(find.text('Renamed B'), findsNothing);
    expect(find.text('Use for agent commands'), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
    controller.dispose();
  });

  testWidgets('a pending hardware confirmation does not cross a service rebind',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final first = FleetSsh();
    final controller = SshConnectionController(first);
    await controller.load();
    final hostB = host('host_b', 'Device B');

    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: SshDeviceControls(
                    key: const ValueKey('host_b'),
                    controller: controller,
                    host: hostB)))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('ssh-enable-hardware')));
    await tester.pumpAndSettle();
    expect(find.text('Enable camera and mount for Device B?'), findsOneWidget);

    final second = FleetSsh();
    controller.bind(second);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Enable'));
    await tester.pumpAndSettle();
    expect(first.enableHardwareCalls, isEmpty);
    expect(second.enableHardwareCalls, isEmpty);

    await tester.pumpWidget(const SizedBox.shrink());
    controller.dispose();
  });
}
