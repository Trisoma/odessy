import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';

class _RealHttp extends HttpOverrides {}

void main() {
  Future<void> verifyDevices(WidgetTester tester, String engine) async {
    await (FontLoader('OdessySans')
          ..addFont(rootBundle.load('assets/fonts/roboto-regular.ttf'))
          ..addFont(rootBundle.load('assets/fonts/roboto-bold.ttf')))
        .load();
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
    final captureDirectory = Platform.environment['ODESSY_FIX_CAPTURE_DIR'];
    if (captureDirectory != null) {
      for (final (family, asset) in const [
        ('OdessyJakarta', 'assets/fonts/plus-jakarta-sans.ttf'),
        ('OdessyCormorant', 'assets/fonts/cormorant-garamond.ttf'),
      ]) {
        await (FontLoader(family)..addFont(rootBundle.load(asset))).load();
      }
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.light;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
    }
    tester.view.physicalSize = const Size(1600, 1050);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await HttpOverrides.runZoned(() async {
      final server = (await tester
          .runAsync(() => HttpServer.bind(InternetAddress.loopbackIPv4, 0)))!;
      final api = LocalApi(
          Uri.parse('http://127.0.0.1:${server.port}'), 'fixture-auth');
      final calls = <String>[];
      final queries = <Uri>[];
      var monitoringDown = false, denied = false;
      var sshDisconnected = false,
          newSshConnected = false,
          executionEnabled = false;
      const newTarget = 'tester@new.test';
      const newName = 'Desk Camera';
      const newHostId = 'host_second';
      final captureKey = GlobalKey();
      final host = {
        'host_id': 'host_fixture',
        'display_name': 'Server A',
        'trust': {'state': 'unknown'},
        'connection': {'method': 'ssh', 'alias': 'user@test.invalid'},
        'connectivity': {'state': 'online'},
        'monitoring_access': 'allowed',
        'sample': {
          'cpu': {'status': 'ok', 'utilization_percent': 33.3},
        },
        'stale_groups': [],
      };
      final newHost = {
        ...host,
        'host_id': newHostId,
        'display_name': newName,
        'connection': {'method': 'ssh', 'alias': newTarget},
      };
      Map<String, Object> target(String hostId, String address) => {
            'connected': true,
            'target': {
              'alias': address,
              'host_id': hostId,
              'port': 22,
              'temporary': true,
              'connected': true,
            },
          };
      final session = {
        'id': 'fixture-session',
        'selected_profile': 'auto',
        'running': false,
        'history': [],
        'events': [],
        'pending_approvals': [],
        'pending_questions': []
      };
      server.listen((request) async {
        expect(request.headers.value('authorization'), 'Bearer fixture-auth');
        final path = request.uri.path;
        if ((monitoringDown || denied) && path.startsWith('/v1/monitoring')) {
          request.response.statusCode = denied ? 403 : 503;
          request.response.write(
              '{"schema_version":1,"error":{"code":"MONITOR_UNAVAILABLE"}}');
          await request.response.close();
          return;
        }
        calls.add('${request.method} $path');
        if (path.endsWith('/events')) {
          request.response.bufferOutput = false;
          request.response.headers.contentType =
              ContentType('text', 'event-stream');
          request.response.write(': fixture\n\n');
          await request.response.flush();
          return;
        }
        Object response;
        if (path == '/v1/ssh/target/host_fixture' &&
            request.method == 'DELETE') {
          sshDisconnected = true;
          response = {'removed': true, 'message': 'Disconnected.'};
        } else if (path == '/v1/ssh/connect' && request.method == 'POST') {
          final body =
              jsonDecode(await utf8.decoder.bind(request).join()) as Map;
          if (body['target'] == 'tester@wrong.test') {
            response = {
              'connected': false,
              'test': {'message': 'Check the address and SSH credentials.'},
            };
          } else {
            expect(body['target'], newTarget);
            expect(body['display_name'], newName);
            newSshConnected = true;
            response = target(newHostId, newTarget);
          }
        } else if (path == '/v1/ssh/target') {
          response = newSshConnected
              ? target(newHostId, newTarget)
              : target('host_fixture', 'user@test.invalid');
        } else if (path == '/v1/ssh/hardware') {
          response = {'devices': []};
        } else if (path == '/v1/ssh/aliases') {
          response = {'aliases': []};
        } else if (path == '/v1/ssh/execution') {
          if (request.method == 'POST') executionEnabled = true;
          response = {
            'execution': executionEnabled ? {'target': newTarget} : null
          };
        } else if (path == '/v1/capabilities') {
          response = {
            'runtime': {
              'default': engine,
              'engines': [engine]
            }
          };
        } else if (path == '/v1/ssh/computer') {
          response = {'computer': {}};
        } else if (path == '/v1/profiles') {
          response = {
            'profiles': {'auto': {}}
          };
        } else if (path.startsWith('/v1/sessions')) {
          response = session;
        } else if (path == '/v1/monitoring') {
          response = {'schema_version': 1, 'history_degrade': ''};
        } else if (path == '/v1/monitoring/hosts') {
          response = {
            'schema_version': 1,
            'hosts': [if (!sshDisconnected) host, if (newSshConnected) newHost],
            'event_cursor': 'fixture:0',
            'next_cursor': null
          };
        } else if (path.endsWith('/metrics')) {
          response = {
            'schema_version': 1,
            'host_id': request.uri.pathSegments[3],
            'sample': {
              'observed_at': '2026-10-26T12:00:00Z',
              'cpu': {'status': 'ok', 'utilization_percent': 33.3},
              'memory': {'status': 'unsupported'},
              'gpu': {'status': 'unsupported', 'devices': []}
            },
            'stale_groups': [],
            'services': []
          };
        } else if (path.endsWith('/history')) {
          queries.add(request.uri);
          expect(request.uri.queryParametersAll['series']!.length, 6);
          response = {
            'schema_version': 1,
            'host_id': 'host_fixture',
            'from': request.uri.queryParameters['from'],
            'to': request.uri.queryParameters['to'],
            'step_seconds': int.parse(request.uri.queryParameters['step']!),
            'series': [
              {'name': 'cpu.utilization_percent', 'points': null}
            ]
          };
        } else if (path == '/v1/monitoring/hosts/host_second') {
          response = {'schema_version': 1, 'host': newHost};
        } else if (path == '/v1/monitoring/hosts/host_fixture') {
          response = {'schema_version': 1, 'host': host};
        } else {
          request.response.statusCode = 404;
          response = {'error': 'fixture route unavailable'};
        }
        request.response.headers.contentType = ContentType.json;
        request.response.write(jsonEncode(response));
        await request.response.close();
      });
      Future<void> ready(bool Function() condition) async {
        for (var i = 0; i < 100; i++) {
          await tester.runAsync(
              () => Future<void>.delayed(const Duration(milliseconds: 10)));
          await tester.pump();
          if (condition()) return;
        }
        fail(
            'App monitoring did not settle. Recent requests: ${calls.skip(calls.length > 25 ? calls.length - 25 : 0).toList()}. Visible text: ${tester.widgetList<Text>(find.byType(Text).hitTestable()).map((text) => text.data).whereType<String>().toList()}');
      }

      try {
        await tester.pumpWidget(
            RepaintBoundary(key: captureKey, child: OdessyApp(api: api)));
        await tester.pump();
        await tester
            .tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
        await ready(() => find.text('Server A').evaluate().isNotEmpty);
        expect(find.text('DEMO'), findsNothing);
        expect(find.text('Jetson'), findsNothing);
        expect(find.text('Device monitor'), findsOneWidget);
        expect(find.text('Simulated fleet'), findsNothing);
        expect(find.text('Connect a device'), findsOneWidget);
        final disconnect =
            find.byKey(const ValueKey('disconnect-host_fixture'));
        expect(disconnect, findsOneWidget);
        if (captureDirectory != null) {
          await tester.pumpAndSettle();
          await tester.runAsync(() async {
            final boundary = captureKey.currentContext!.findRenderObject()!
                as RenderRepaintBoundary;
            final frame = await boundary.toImage();
            try {
              final bytes =
                  await frame.toByteData(format: ui.ImageByteFormat.png);
              final dir =
                  await Directory(captureDirectory).create(recursive: true);
              await File('${dir.path}/12-devices-ssh-controls.png')
                  .writeAsBytes(bytes!.buffer.asUint8List());
            } finally {
              frame.dispose();
            }
          });
        }
        await tester.tap(disconnect);
        await tester.pumpAndSettle();
        expect(find.text('Disconnect Server A?'), findsOneWidget);
        await tester.tap(find.text('Cancel'));
        await tester.pumpAndSettle();
        expect(calls.where((call) => call.startsWith('DELETE ')), isEmpty);
        expect(find.text('1 of 1 reporting'), findsOneWidget);
        expect(find.text('33%'), findsOneWidget);
        await tester.tap(find.text('Server A'));
        await tester.pump();
        await ready(() => find.text('33.3%').evaluate().isNotEmpty);
        expect(find.text('host_fixture'), findsOneWidget);
        await tester.tap(find.widgetWithText(OutlinedButton, 'History'));
        await tester.pump();
        await ready(() =>
            find.text('Monitoring history').evaluate().isNotEmpty &&
            !find.text('Loading history').evaluate().isNotEmpty);
        expect(find.text('No returned buckets'), findsOneWidget);
        await tester.tap(find.byKey(const Key('monitoring-history-window')));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Last 7 days').last);
        await tester.pump();
        await ready(() =>
            queries.isNotEmpty &&
            queries.last.queryParameters['step'] == '900');
        await ready(
            () => find.text('900 seconds per bucket').evaluate().isNotEmpty);
        expect(
            calls.where(
                (c) => c.contains('/v1/monitoring') && !c.startsWith('GET ')),
            isEmpty);
        monitoringDown = true;
        await tester
            .tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
        await tester.pump();
        if (find.text('All computers').evaluate().isNotEmpty) {
          await tester.tap(find.text('All computers'));
          await tester.pumpAndSettle();
        }
        await tester.tap(find.byTooltip('Refresh inventory'));
        await ready(
            () => find.textContaining('HTTP 503').evaluate().isNotEmpty);
        expect(find.text('Monitoring unavailable'), findsOneWidget);
        expect(find.text('33%'), findsNothing);
        await tester
            .tap(find.byKey(const ValueKey('nav-Assistant')).hitTestable());
        await tester.pumpAndSettle();
        expect(find.text('Ready'), findsOneWidget);
        expect(find.text('DEMO'), findsNothing);
        expect(find.text('Jetson'), findsNothing);

        monitoringDown = false;
        denied = true;
        await tester
            .tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
        await tester.pumpAndSettle();
        if (find.text('All computers').evaluate().isNotEmpty) {
          await tester.tap(find.text('All computers'));
          await tester.pumpAndSettle();
        }
        await tester.tap(find.byTooltip('Refresh inventory'));
        await ready(
            () => find.textContaining('HTTP 403').evaluate().isNotEmpty);
        await tester.ensureVisible(
            find.byKey(const ValueKey('nav-Devices')).hitTestable());
        await tester
            .tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
        await tester.pumpAndSettle();
        expect(find.text('33.3%'), findsNothing);
        expect(find.text('Server A'), findsNothing);
        expect(find.text('DEMO'), findsNothing);
        expect(tester.takeException(), isNull);
        if (const bool.fromEnvironment('CAPTURE_WIRED')) {
          tester
              .state<ScrollableState>(find
                  .descendant(
                      of: find.byKey(const Key('device-sidebar-scroll')),
                      matching: find.byType(Scrollable))
                  .first)
              .position
              .jumpTo(0);
          await tester.pumpAndSettle();
          await tester.runAsync(() async {
            final boundary = captureKey.currentContext!.findRenderObject()!
                as RenderRepaintBoundary;
            final frame = await boundary.toImage(pixelRatio: 1);
            final bytes =
                await frame.toByteData(format: ui.ImageByteFormat.png);
            final dir = Directory('../../docs/view');
            await dir.create(recursive: true);
            await File('${dir.path}/11-devices-permission-denied.png')
                .writeAsBytes(bytes!.buffer.asUint8List());
            frame.dispose();
          });
        }
        denied = false;
        await tester.tap(find.byTooltip('Refresh inventory'));
        await ready(() =>
            disconnect.evaluate().isNotEmpty &&
            tester.widget<OutlinedButton>(disconnect).onPressed != null);
        await tester.tap(find.text('Connect a device'));
        await tester.pumpAndSettle();
        final connect = find.byKey(const Key('ssh-connect'));
        final address = find.byKey(const Key('ssh-target'));
        final name = find.byKey(const Key('ssh-display-name'));
        await ready(
            () => tester.widget<FilledButton>(connect).onPressed != null);
        for (final field in [
          address,
          name,
          find.byKey(const Key('ssh-port'))
        ]) {
          expect(tester.widget<TextField>(field).controller!.text, isEmpty);
        }
        expect(find.text('Camera and mount'), findsNothing);
        expect(find.text('Use for agent commands'), findsNothing);
        await tester.enterText(address, 'tester@wrong.test');
        await tester.ensureVisible(connect);
        await tester.tap(connect);
        await ready(() => find
            .text('Check the address and SSH credentials.')
            .evaluate()
            .isNotEmpty);
        expect(find.byKey(const Key('ssh-target')), findsOneWidget);
        await tester.enterText(address, newTarget);
        await tester.enterText(name, newName);
        await tester.ensureVisible(connect);
        await tester.tap(connect);
        await ready(
            () => find.text(newName).hitTestable().evaluate().isNotEmpty);
        expect(find.byKey(const Key('ssh-target')), findsNothing);
        expect(find.text('Server A').hitTestable(), findsWidgets);
        final refresh = find.byWidgetPredicate((widget) =>
            widget is IconButton && widget.tooltip == 'Refresh inventory');
        await ready(() => tester.widget<IconButton>(refresh).onPressed != null);
        final callsBeforeRefresh =
            calls.where((call) => call == 'GET /v1/monitoring/hosts').length;
        await tester.tap(refresh);
        await ready(() =>
            calls.where((call) => call == 'GET /v1/monitoring/hosts').length >
            callsBeforeRefresh);
        expect(find.text('Server A').hitTestable(), findsWidgets);
        expect(find.text(newName).hitTestable(), findsWidgets);
        await ready(() =>
            disconnect.evaluate().isNotEmpty &&
            tester.widget<OutlinedButton>(disconnect).onPressed != null);
        await tester.tap(disconnect);
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(FilledButton, 'Disconnect'));
        await ready(() =>
            find.text('Disconnected.').evaluate().isNotEmpty &&
            disconnect.evaluate().isEmpty);
        expect(calls.where((call) => call.startsWith('DELETE ')),
            ['DELETE /v1/ssh/target/host_fixture']);
        expect(find.text(newName).hitTestable(), findsWidgets);
        await tester.tap(find.text(newName).hitTestable().first);
        await ready(
            () => find.text('Enable camera and mount').evaluate().isNotEmpty);
        final command = find.byKey(const Key('ssh-execution'));
        await ready(() =>
            command.evaluate().isNotEmpty &&
            tester.widget<FilledButton>(command).onPressed != null);
        await tester.ensureVisible(command);
        await tester.tap(command);
        if (engine == 'harness') {
          await ready(() => find
              .textContaining('Select Custom for new chats')
              .evaluate()
              .isNotEmpty);
          expect(executionEnabled, isFalse);
        } else {
          await ready(() => find
              .text('SSH command target: $newTarget')
              .evaluate()
              .isNotEmpty);
          expect(executionEnabled, isTrue);
        }
        api.close();
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 20)));
        await tester.pumpAndSettle();
      } finally {
        api.close();
        await tester.runAsync(() => server.close(force: true));
      }
    }, createHttpClient: (context) => _RealHttp().createHttpClient(context));
  }

  for (final engine in ['legacy', 'harness']) {
    testWidgets('Devices connect and scope SSH controls with default $engine',
        (tester) => verifyDevices(tester, engine));
  }
}
