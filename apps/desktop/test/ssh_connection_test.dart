import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/app/execution_hosts_controller.dart';
import 'package:odessy_desktop/app/ssh_connection_controller.dart';
import 'package:odessy_desktop/features/devices/presentation/execution_hosts_page.dart';
import 'package:odessy_desktop/features/devices/presentation/monitoring_details.dart';

final sshHostId = 'host_${List.filled(64, 'a').join()}';

class FakeExecutionHosts implements ExecutionHostsApi {
  @override
  Future<Json> scanExecutionHosts() async => {'hosts': <Json>[]};
  @override
  Future<Json> executionHostStatus() async => {'state': 'disconnected'};
  @override
  Future<Json> connectExecutionHost(String id) async =>
      {'host': {}, 'tools': 0};
  @override
  Future<void> disconnectExecutionHost() async {}
}

class FakeSsh implements SshConnectionApi, TemporarySshConnectionApi {
  FakeSsh({this.known = true, this.changed = false, this.failStatus = 0});
  @override
  Future<Json> connectSsh(String target,
      {int? port, String password = ''}) async {
    receivedTarget = target;
    receivedPort = port;
    receivedPassword = password;
    if (!known || changed) {
      throw SshConnectionFailure(
          409,
          changed
              ? 'Host key changed. Verify it independently.'
              : 'Host key is not in known_hosts. Verify it independently.');
    }
    final tested = await testSshAlias(target);
    final reviewed = await inspectSshAlias(target);
    if (tested['test']['ok'] != true) {
      return {...tested, ...reviewed, 'connected': false};
    }
    await saveSshTarget(target);
    currentTarget = {...currentTarget!, 'temporary': true, 'port': port};
    return {...tested, ...reviewed, 'connected': true, 'target': currentTarget};
  }

  bool known, changed;
  final int failStatus;
  String? receivedTarget, receivedPassword;
  int? receivedPort;
  int inspectCalls = 0;
  Json? currentTarget;
  Json? computer;
  Object? computerError;
  int computerCalls = 0;
  Json identity = {
    'alias': 'jetson',
    'hostname': '192.0.2.10',
    'user': 'tester',
    'port': 22,
    'endpoint': '192.0.2.10',
    'known': true,
    'known_fingerprints': ['SHA256:known'],
    'discovered_fingerprints': ['SHA256:known'],
    'changed': false,
    'discovery': 'ssh-keyscan (unauthenticated)',
  };

  @override
  Future<Json> sshAliases() async => {
        'schema_version': 1,
        'aliases': [
          {'alias': 'jetson', 'saved': currentTarget != null},
          {'alias': 'other', 'saved': false},
        ]
      };
  @override
  Future<Json> sshTarget() async => {
        'schema_version': 1,
        'target': currentTarget,
      };
  @override
  Future<Json> inspectSshAlias(String alias) async => {
        'schema_version': 1,
        'identity': {
          ...identity,
          'known': known,
          'changed': changed,
          'alias': alias
        },
      };
  @override
  Future<Json> testSshAlias(String alias) async {
    if (failStatus != 0) throw SshConnectionFailure(failStatus);
    return {
      'schema_version': 1,
      'test': {'ok': true, 'code': 'SSH_OK', 'elapsed_ms': 20.0},
      'identity': {...identity, 'known': known, 'changed': changed},
    };
  }

  @override
  Future<Json> saveSshTarget(String alias, {String displayName = ''}) async {
    currentTarget = {
      'alias': alias,
      'host_id': sshHostId,
      'display_name': alias,
      'monitoring': true,
      'config': '',
    };
    return {
      'schema_version': 1,
      'target': currentTarget,
      'test': {'ok': true}
    };
  }

  @override
  Future<Json> removeSshTarget() async {
    currentTarget = null;
    return {
      'schema_version': 1,
      'removed': true,
      'message': 'Removed from Odessy. This did not revoke your SSH key.'
    };
  }

  @override
  Future<Json> sshComputer() async {
    computerCalls++;
    if (computerError != null) throw computerError!;
    return computer ??
        {
          'schema_version': 1,
          'computer': {
            'method': 'ssh',
            'readiness': 'ready',
            'status': {
              'connectivity': 'online',
              'observed_at': '2026-11-11T12:00:00Z'
            },
            'capabilities': {
              'transport': true,
              'monitoring': true,
              'execution': false,
              'workspace': false
            },
          }
        };
  }
}

class _SshRuntimeApi extends DemoApi
    implements SshConnectionApi, SshExecutionApi {
  _SshRuntimeApi(this.engineDefault) : super(delay: Duration.zero);

  final String engineDefault;
  int enables = 0;
  final _ssh = FakeSsh()
    ..currentTarget = {'alias': 'jetson', 'host_id': sshHostId};

  @override
  Future<Json> runtimeEngines() async => {
        'default': engineDefault,
        'engines': [engineDefault],
      };
  @override
  Future<Json> sshAliases() => _ssh.sshAliases();
  @override
  Future<Json> sshTarget() => _ssh.sshTarget();
  @override
  Future<Json> inspectSshAlias(String alias) => _ssh.inspectSshAlias(alias);
  @override
  Future<Json> testSshAlias(String alias) => _ssh.testSshAlias(alias);
  @override
  Future<Json> saveSshTarget(String alias, {String displayName = ''}) =>
      _ssh.saveSshTarget(alias, displayName: displayName);
  @override
  Future<Json> removeSshTarget() => _ssh.removeSshTarget();
  @override
  Future<Json> sshComputer() => _ssh.sshComputer();
  @override
  Future<Json> sshExecutionStatus() async => {};
  @override
  Future<Json> enableSshExecution() async {
    enables++;
    return {
      'execution': {'target': 'jetson'}
    };
  }

  @override
  Future<Json> disableSshExecution() async => {};
}

void main() {
  test(
      'enabling from Devices refreshes fleet state and revokes only that device',
      () async {
    final api = _FleetChatApi();
    final controller = SshConnectionController(api);
    addTearDown(controller.dispose);
    await controller.connect('jetson');
    await controller.setSelectedExecution(true);
    expect(controller.multiHost, isTrue);
    expect(controller.selectedExecution?['target'], 'jetson');
    await controller.connect('other');
    expect(controller.selectedExecution, isNull);
    await controller.setSelectedExecution(true);
    expect(controller.connections, hasLength(2));
    await controller.setSelectedExecution(false);
    expect(controller.connections.single['target'], 'jetson');
    expect(controller.selectedExecution, isNull);
  });

  for (final width in [420.0, 1200.0]) {
    testWidgets('fleet devices retain the same chat and history at $width',
        (tester) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = _FleetChatApi();
      await tester.pumpWidget(OdessyApp(api: api));
      await tester.pumpAndSettle();
      await tester.tap(find.text('This computer').hitTestable().last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect jetson'));
      await tester.pumpAndSettle();
      expect(api.grants.map((g) => g['target']), ['jetson']);
      expect(api.creates, 1);
      expect(api.deletes, 0);
      expect(find.text('Kept conversation'), findsOneWidget);
      await tester.tap(find.text('1 SSH devices'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect other'));
      await tester.pumpAndSettle();
      expect(api.grants, hasLength(2));
      expect(api.creates, 1);
      expect(find.text('2 SSH devices'), findsOneWidget);
      await tester.tap(find.text('2 SSH devices'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Disconnect').first);
      await tester.pumpAndSettle();
      expect(api.grants.single['target'], 'other');
      expect(api.creates, 1);
      expect(api.deletes, 0);
      expect(find.text('Kept conversation'), findsOneWidget);
      api.failConnect = true;
      await tester.tap(find.text('1 SSH devices'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect jetson'));
      await tester.pumpAndSettle();
      expect(api.grants.single['target'], 'other');
      expect(find.text('SSH device unavailable'), findsOneWidget);
      expect(api.creates, 1);
      await tester.pumpWidget(const SizedBox());
    });
  }

  test('A new chat captures the new SSH grant and retains the old chat',
      () async {
    final api = _ChatSshApi();
    final desktop = DesktopSession(api);
    addTearDown(desktop.dispose);
    await desktop.start();
    final oldId = desktop.session!.id;
    await desktop.refresh();
    expect(desktop.session!.reportsSshCommandTarget, isTrue);
    expect(desktop.session!.sshCommandTarget, isNull);
    desktop.beginSshTargetChange();
    await api.connectSsh('other');
    await api.enableSshExecution();
    desktop.endSshTargetChange();
    expect(desktop.promptBlocked, isTrue);
    expect(await desktop.send('Do not replay this on a different target'),
        isFalse);
    await desktop.newSession(retainCurrent: true);
    expect(desktop.session!.id, isNot(oldId));
    await desktop.refresh();
    expect(desktop.session!.reportsSshCommandTarget, isTrue);
    expect(desktop.session!.sshCommandTarget?['target'], 'other');
    expect(desktop.promptBlocked, isFalse);
    expect(api.deletes, 0);
    expect(await desktop.resumeSession(oldId), isTrue);
    expect(desktop.promptBlocked, isTrue);
  });
  for (final width in [420.0, 1200.0]) {
    testWidgets('Chat switches SSH target and preserves the old chat at $width',
        (tester) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = _ChatSshApi();
      await tester.pumpWidget(OdessyApp(api: api));
      await tester.pumpAndSettle();
      await tester.tap(find.text('This laptop'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect to other'));
      await tester.pumpAndSettle();
      expect(find.text('Start a new chat on other?'), findsOneWidget);
      await tester.tap(find.text('Later'));
      await tester.pumpAndSettle();
      expect(find.text('Chat target changed'), findsOneWidget);
      expect(api.creates, 1);
      expect(api.deletes, 0);

      api.failConnect = true;
      await tester.tap(find.text('Chat target changed'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect to jetson'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Host key changed'), findsOneWidget);
      expect(find.text('Chat target changed'), findsOneWidget);
      expect(api.grant, isNull);
      expect(api.deletes, 0);
      await tester.pumpWidget(const SizedBox());
    });
  }
  for (final engine in ['custom', 'legacy', 'harness']) {
    testWidgets('SSH command selection with service default $engine',
        (tester) async {
      tester.view.physicalSize = const Size(1200, 1500);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = _SshRuntimeApi(engine);
      await tester.pumpWidget(OdessyApp(api: api));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
      await tester.pumpAndSettle();
      await tester.tap(find.text('Connect a device'));
      await tester.pumpAndSettle();
      final button = find.byKey(const Key('ssh-execution'));
      await tester.tap(button.hitTestable());
      await tester.pump();
      expect(api.enables, engine == 'harness' ? 0 : 1);
      if (engine == 'harness') {
        expect(
            find.textContaining('Select Custom for new chats'), findsOneWidget);
      } else {
        expect(find.text('SSH command target: jetson'), findsOneWidget);
      }
      await tester.pumpWidget(const SizedBox());
    });
  }
  test('structured Git-only explanation remains visible', () async {
    final c = SshConnectionController(_GitOnlySsh());
    await c.load();
    await c.select('github.com');
    await c.testConnection();
    expect(c.message, contains('Git only'));
    expect(c.test?['ok'], isFalse);
    c.dispose();
  });
  test('load owns busy until the saved target status finishes', () async {
    final gate = Completer<Json>();
    final api = _DelayedComputerSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    api.nextComputer = gate.future;
    final controller = SshConnectionController(api);
    final pending = controller.load();
    await Future<void>.delayed(Duration.zero);
    expect(controller.busy, isTrue);
    gate.complete({
      'computer': {'readiness': 'ready'}
    });
    await pending;
    expect(controller.busy, isFalse);
    controller.dispose();
  });

  test('new target clears the previous successful observation', () async {
    final gate = Completer<Json>();
    final api = _SlowSaveSsh(gate);
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(api);
    await controller.load();
    expect(controller.status, isNotNull);
    await controller.select('other');
    api.computerError = SshConnectionFailure(503);
    await controller.select(controller.selected ?? 'jetson');
    final pending = controller.save();
    gate.complete({
      'target': {'alias': 'other', 'host_id': 'different-host'}
    });
    await pending;
    expect(controller.status, isNull);
    controller.dispose();
  });

  test('load clears another alias identity before failed inspection', () async {
    final api = _FailInspectSsh();
    final controller = SshConnectionController(api);
    await controller.load();
    await controller.select('other');
    expect(controller.known, isTrue);
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    api.failInspect = true;
    await controller.load();
    expect(controller.identity, isNull);
    expect(controller.test, isNull);
    controller.dispose();
  });

  test('cancel ignores delayed loading failure', () async {
    final gate = Completer<Json>();
    final controller = SshConnectionController(_SlowLoadSsh(gate));
    final pending = controller.load();
    controller.cancel();
    final message = controller.message;
    gate.completeError(SshConnectionFailure(503));
    await pending;
    expect(controller.message, message);
    expect(controller.error, isEmpty);
    controller.dispose();
  });

  testWidgets('stale status shows last update and never claims online',
      (tester) async {
    final api = FakeSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    api.computer = {
      'schema_version': 1,
      'computer': {
        'method': 'ssh',
        'readiness': 'degraded',
        'status': {
          'connectivity': 'stale',
          'observed_at': '2026-11-11T12:00:00Z',
          'stale_groups': ['cpu']
        },
        'capabilities': {
          'transport': true,
          'monitoring': true,
          'execution': false,
          'workspace': false
        },
      }
    };
    final controller = SshConnectionController(api);
    final page = ExecutionHostsPage(
        controller: ExecutionHostsController(FakeExecutionHosts()),
        ssh: controller);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: page)));
    await tester.pumpAndSettle();
    expect(find.textContaining('stale · degraded'), findsOneWidget);
    expect(find.textContaining('Last status: 2026-11-11T12:00:00Z'),
        findsOneWidget);
    expect(find.textContaining('Stale groups: cpu'), findsOneWidget);
    api.computer = {
      'schema_version': 1,
      'computer': {
        'method': 'ssh',
        'readiness': 'ready',
        'status': {
          'connectivity': 'online',
          'observed_at': '2026-11-11T12:00:10Z',
          'stale_groups': []
        },
        'capabilities': {
          'transport': true,
          'monitoring': true,
          'execution': false,
          'workspace': false
        },
      }
    };
    await tester.ensureVisible(find.text('Refresh status'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Refresh status'));
    await tester.pumpAndSettle();
    expect(find.textContaining('online · ready'), findsOneWidget);
    controller.dispose();
  });
  testWidgets('saved target removal explains OS access remains',
      (tester) async {
    final api = FakeSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(api);
    final page = ExecutionHostsPage(
        controller: ExecutionHostsController(FakeExecutionHosts()),
        ssh: controller);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: page)));
    await tester.pumpAndSettle();
    expect(find.text('Remove SSH computer'), findsOneWidget);
    await tester.ensureVisible(find.text('Remove SSH computer'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Remove SSH computer'));
    await tester.pumpAndSettle();
    expect(find.text('Remove SSH computer?'), findsOneWidget);
    await tester.tap(find.text('Remove'));
    await tester.pumpAndSettle();
    expect(find.textContaining('did not revoke your SSH key'), findsOneWidget);
    controller.dispose();
  });
  test('service failures become one actionable recovery message', () async {
    final controller = SshConnectionController(FakeSsh(failStatus: 503));
    await controller.load();
    await controller.select('jetson');
    expect(controller.selected, isNotNull);
    await controller.testConnection();
    expect(controller.error, contains('SSH service is unavailable'));
    controller.dispose();
  });

  test('cancel stops waiting without claiming the remote check ended',
      () async {
    final gate = Completer<Json>();
    final api = _SlowSsh(gate);
    final controller = SshConnectionController(api);
    await controller.load();
    await controller.select('jetson');
    final pending = controller.testConnection();
    expect(controller.busy, isTrue);
    controller.cancel();
    expect(controller.busy, isFalse);
    expect(controller.message, contains('bounded check'));
    gate.complete({
      'schema_version': 1,
      'test': {'ok': true}
    });
    await pending;
    controller.dispose();
  });
  test('status failure marks old observation unavailable and keeps last update',
      () async {
    final api = FakeSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(api);
    await controller.load();
    expect(controller.status?['readiness'], 'ready');
    api.computerError = SshConnectionFailure(503);
    await controller.refreshStatus();
    expect(
        controller.statusError, contains('monitoring service is not running'));
    expect(controller.status?['readiness'], 'unavailable');
    expect(controller.status?['status']?['connectivity'], 'unknown');
    expect(
        controller.status?['status']?['observed_at'], '2026-11-11T12:00:00Z');
    controller.dispose();
  });

  test('failed refresh does not repopulate after removal', () async {
    final gate = Completer<Json>();
    final api = _DelayedComputerSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(api);
    await controller.load();
    api.nextComputer = gate.future;
    final pending = controller.refreshStatus();
    await Future<void>.delayed(Duration.zero);
    await controller.remove();
    gate.complete({
      'schema_version': 1,
      'computer': {
        'readiness': 'ready',
        'status': {
          'connectivity': 'online',
          'observed_at': '2026-11-11T12:00:00Z'
        }
      }
    });
    await pending;
    expect(controller.target, isNull);
    expect(controller.status, isNull);
    controller.dispose();
  });

  test('overlapping status refreshes share one request', () async {
    final gate = Completer<Json>();
    final api = _DelayedComputerSsh();
    api.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(api);
    await controller.load();
    final before = api.computerCalls;
    api.nextComputer = gate.future;
    final first = controller.refreshStatus();
    final second = controller.refreshStatus();
    await Future<void>.delayed(Duration.zero);
    expect(api.computerCalls - before, 1);
    gate.complete({
      'schema_version': 1,
      'computer': {
        'readiness': 'ready',
        'status': {
          'connectivity': 'online',
          'observed_at': '2026-11-11T12:00:00Z'
        }
      }
    });
    await Future.wait([first, second]);
    controller.dispose();
  });

  test('rebind ignores a delayed response from the previous service', () async {
    final old = _DelayedComputerSsh();
    old.currentTarget = {'alias': 'jetson', 'host_id': sshHostId};
    final controller = SshConnectionController(old);
    await controller.load();
    final gate = Completer<Json>();
    old.nextComputer = gate.future;
    final pending = controller.refreshStatus();
    await Future<void>.delayed(Duration.zero);
    final replacement = FakeSsh();
    final otherId = 'host_${String.fromCharCodes(List.filled(64, 98))}';
    replacement.currentTarget = {'alias': 'other', 'host_id': otherId};
    replacement.computer = {
      'schema_version': 1,
      'computer': {
        'readiness': 'ready',
        'status': {
          'connectivity': 'online',
          'observed_at': '2026-11-11T12:00:09Z',
        },
      }
    };
    controller.bind(replacement);
    await Future<void>.delayed(const Duration(milliseconds: 10));
    gate.complete({
      'schema_version': 1,
      'computer': {
        'readiness': 'ready',
        'status': {
          'connectivity': 'online',
          'observed_at': '2026-11-11T12:00:00Z'
        }
      }
    });
    await pending;
    expect(controller.target?['target']?['alias'], 'other');
    expect(
        controller.status?['status']?['observed_at'], '2026-11-11T12:00:09Z');
    controller.dispose();
  });

  test('cancel during save says the service may still finish saving', () async {
    final gate = Completer<Json>();
    final api = _SlowSaveSsh(gate);
    final controller = SshConnectionController(api);
    await controller.load();
    await controller.select(controller.selected ?? 'jetson');
    final pending = controller.save();
    await Future<void>.delayed(Duration.zero);
    controller.cancel();
    expect(controller.message, contains('may still finish saving'));
    gate.complete({
      'schema_version': 1,
      'target': {'alias': 'jetson', 'host_id': sshHostId}
    });
    await pending;
    expect(controller.hasTarget, isFalse);
    controller.dispose();
  });

  for (final narrow in [false, true]) {
    testWidgets(
        'HTTP 503 keeps the verified SSH login and the read-only retry '
        '${narrow ? 'narrow' : 'wide'}', (tester) async {
      tester.view.physicalSize =
          narrow ? const Size(480, 1000) : const Size(1200, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final host = MonitoringHost.fromJson({
        'host_id': 'host_ssh_fixture',
        'display_name': 'ubuntu-jetson',
        'trust': {'state': 'unknown'},
        'connectivity': {'state': 'online'},
        'monitoring_access': 'allowed',
        'connection': {'method': 'ssh', 'alias': 'jaimef@10.1.1.2'},
        'sample': {
          'observed_at': '2026-11-11T12:00:00Z',
          'cpu': {'status': 'ok', 'utilization_percent': 12.5},
        },
      });
      var refreshes = 0;
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: MonitoringDetails(
                  host: host,
                  error: 'Monitoring unavailable (HTTP 503).',
                  clock: () => DateTime.utc(2026, 11, 11, 12, 30),
                  onRefresh: () => refreshes++))));
      await tester.pumpAndSettle();
      expect(find.text('SSH sign-in succeeded · metrics unavailable'),
          findsOneWidget);
      expect(find.text('SSH sign-in'), findsOneWidget);
      expect(find.text('Succeeded'), findsOneWidget);
      expect(find.textContaining('Monitoring unavailable (HTTP 503).'),
          findsOneWidget);
      expect(find.textContaining('Signing in again is not required'),
          findsOneWidget);
      expect(find.text('SSH · read-only monitoring'), findsOneWidget);
      // A stale reading keeps the time it was observed at.
      expect(find.text('2026-11-11T12:00:00.000Z'), findsWidgets);
      expect(find.textContaining('Historical / stale reading'), findsWidgets);
      // Monitoring never becomes an execution or workspace grant.
      expect(find.textContaining('Not granted by monitoring'), findsOneWidget);
      final retry = find.text('Refresh monitoring');
      await tester.ensureVisible(retry);
      await tester.pumpAndSettle();
      await tester.tap(retry);
      await tester.pumpAndSettle();
      expect(refreshes, 1);
      expect(tester.takeException(), isNull);
    });
  }
}

class _SlowSsh extends FakeSsh {
  _SlowSsh(this.gate);
  final Completer<Json> gate;
  @override
  Future<Json> testSshAlias(String alias) => gate.future;
}

class _DelayedComputerSsh extends FakeSsh {
  Future<Json>? nextComputer;

  @override
  Future<Json> sshComputer() {
    final pending = nextComputer;
    if (pending != null) {
      computerCalls++;
      return pending;
    }
    return super.sshComputer();
  }
}

class _SlowSaveSsh extends FakeSsh {
  _SlowSaveSsh(this.gate);
  final Completer<Json> gate;

  @override
  Future<Json> saveSshTarget(String alias, {String displayName = ''}) async {
    final result = await gate.future;
    currentTarget = result['target'];
    return result;
  }
}

class _FailInspectSsh extends FakeSsh {
  bool failInspect = false;
  @override
  Future<Json> inspectSshAlias(String alias) {
    if (failInspect) return Future.error(SshConnectionFailure(503));
    return super.inspectSshAlias(alias);
  }
}

class _SlowLoadSsh extends FakeSsh {
  _SlowLoadSsh(this.gate);
  final Completer<Json> gate;
  @override
  Future<Json> sshTarget() => gate.future;
}

class PasswordSsh extends FakeSsh implements SshPasswordConnectionApi {
  @override
  Future<Json> inspectSshAlias(String alias) async {
    final result = await super.inspectSshAlias(alias);
    if (alias.contains('@')) {
      final parts = alias.split('@');
      return {
        ...result,
        'identity': {
          ...result['identity'] as Map,
          'user': parts.first,
          'hostname': parts.last,
          'endpoint': parts.last
        }
      };
    }
    return result;
  }

  @override
  Future<Json> testSshPassword(String target, String password) async {
    receivedTarget = target;
    receivedPassword = password;
    return {
      'test': {'ok': true, 'code': 'SSH_OK'}
    };
  }

  @override
  Future<Json> saveSshPassword(String target, String password) =>
      testSshPassword(target, password);
}

class _GitOnlySsh extends FakeSsh {
  @override
  Future<Json> sshAliases() async => {
        'aliases': [
          {'alias': 'github.com'}
        ]
      };
  @override
  Future<Json> inspectSshAlias(String alias) async => {
        'identity': {
          ...identity,
          'alias': alias,
          'hostname': 'ssh.github.com',
          'user': 'git',
          'port': 443,
          'endpoint': 'ssh.github.com:443'
        }
      };
  @override
  Future<Json> testSshAlias(String target) async => {
        'test': {
          'ok': false,
          'authenticated': true,
          'code': 'SSH_NO_SHELL',
          'message': 'Git only, no shell for monitoring.'
        }
      };
}

class _ChatSshApi extends _SshRuntimeApi
    implements TemporarySshConnectionApi, SessionDirectoryApi {
  _ChatSshApi() : super('custom');

  @override
  Future<List<String>> profiles() => SynchronousFuture(['auto']);

  @override
  Future<Json> runtimeEngines() => SynchronousFuture({
        'default': 'custom',
        'engines': ['custom']
      });

  bool failConnect = false;
  Json? grant;
  int creates = 0, deletes = 0;
  final snapshots = <String, Session>{};

  @override
  Future<Session> snapshot(String sid) async => snapshots[sid]!;

  @override
  Future<Json> connectSsh(String target,
      {int? port, String password = ''}) async {
    grant = null;
    _ssh.changed = failConnect;
    _ssh.computerError = SshConnectionFailure(503, 'Metrics unavailable');
    return _ssh.connectSsh(target, port: port, password: password);
  }

  @override
  Future<Json> sshExecutionStatus() async => {'execution': grant};

  @override
  Future<Json> enableSshExecution() async {
    final alias = _ssh.receivedTarget!;
    grant = {'target': alias, 'connection_id': alias, 'execution': true};
    return {'execution': grant};
  }

  @override
  Future<Session> createSessionOn({String? runtime}) => createSession();

  @override
  Future<Session> createSession() {
    final id = 'chat-${++creates}';
    return SynchronousFuture(snapshots[id] =
        Session(id, sshCommandTarget: grant, reportsSshCommandTarget: true));
  }

  @override
  Future<void> deleteSession(String sid) async {
    deletes++;
  }

  @override
  Future<SessionDirectoryPage> listSessions(
          {int limit = 50, int offset = 0}) async =>
      SessionDirectoryPage.fromJson(
          {'service_instance_id': 'test', 'sessions': []});
}

class _FleetChatApi extends _ChatSshApi implements MultiHostSshApi {
  final grants = <Json>[];
  @override
  Future<Json> sshExecutionStatus() async => {
        'execution': grants.lastOrNull,
        'connections': grants,
        'multi_host': true
      };
  @override
  Future<Json> enableSshExecution() async {
    final alias = _ssh.receivedTarget!;
    grants.add({
      'target': alias,
      'name': alias,
      'connection_id': alias,
      'execution': true
    });
    return sshExecutionStatus();
  }

  @override
  Future<Json> disconnectSshDevice(String connectionId) async {
    grants.removeWhere((g) => g['connection_id'] == connectionId);
    return sshExecutionStatus();
  }

  @override
  Future<Session> createSession() {
    final id = 'chat-${++creates}';
    return SynchronousFuture(snapshots[id] =
        Session(id, sshCommandTargets: [], reportsSshCommandTarget: true));
  }

  @override
  Future<Session> snapshot(String sid) async => Session(sid,
      sshCommandTargets: grants,
      reportsSshCommandTarget: true,
      messages: const [ChatMessage('assistant', 'Kept conversation')]);
}
