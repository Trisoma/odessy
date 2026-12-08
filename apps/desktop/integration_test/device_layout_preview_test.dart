import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/device_layout_preview.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized().framePolicy =
      LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;
  const endpoint = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_URL');
  const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
  const output = String.fromEnvironment('ODESSY_DEVICE_CAPTURE_DIR');

  testWidgets(
      'Windows device monitor displays real Go API telemetry from two fixture hosts',
      (tester) async {
    expect(endpoint, startsWith('http://127.0.0.1:'));
    expect(token, isNotEmpty);
    expect(output, isNotEmpty);
    HttpOverrides.global = null;
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1200, 850);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);

    final capture = GlobalKey();
    final api = LocalApi(Uri.parse(endpoint), token);
    Future<void> until(bool Function() ready, String reason) async {
      final watch = Stopwatch()..start();
      while (!ready() && watch.elapsed < const Duration(seconds: 40)) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 25)));
        await tester.pump(const Duration(milliseconds: 30));
      }
      expect(ready(), isTrue, reason: reason);
    }

    Future<void> screenshot(String label) async {
      final boundary =
          capture.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      ui.Image? image;
      ByteData? png;
      Object? failure;
      boundary.toImage().then<void>((value) => image = value,
          onError: (Object error) => failure = error);
      await until(() => image != null || failure != null, 'Read native image');
      if (failure != null) throw failure!;
      image!.toByteData(format: ui.ImageByteFormat.png).then<void>(
          (value) => png = value,
          onError: (Object error) => failure = error);
      await until(() => png != null || failure != null, 'Encode native image');
      if (failure != null) throw failure!;
      try {
        await tester.runAsync(() async {
          await Directory(output).create(recursive: true);
          await File('$output/$label.png')
              .writeAsBytes(png!.buffer.asUint8List());
        });
      } finally {
        image!.dispose();
      }
    }

    Future<void> noScroll() async {
      final f = find
          .descendant(
              of: find.byKey(const Key('device-prototype-scroll')),
              matching: find.byType(Scrollable))
          .first;
      for (final size in [const Size(1200, 850), const Size(1000, 720)]) {
        tester.view.physicalSize = size;
        await tester.pump();
        expect(tester.state<ScrollableState>(f).position.maxScrollExtent, 0,
            reason: '$size');
      }
      tester.view.physicalSize = const Size(1200, 850);
      await tester.pump();
    }

    await tester.pumpWidget(RepaintBoundary(
        key: capture,
        child: DeviceLayoutPreviewApp(
            api: api,
            previewEndpoint: Uri.parse(endpoint),
            previewToken: token)));
    final client = api.createMonitoringClient();
    addTearDown(client.close);
    await until(
        () =>
            find.text('2 devices online').evaluate().isNotEmpty &&
            find.text('29%').evaluate().isNotEmpty &&
            find.text('73%').evaluate().isNotEmpty &&
            find.text('Disconnect').evaluate().length == 2,
        'Monitor reports both independent host readings');
    final snapshot = await client.listHosts();
    expect(snapshot.hosts.length, 2);
    for (final host in snapshot.hosts) {
      final card = find.byKey(ValueKey('monitor-card-${host.id}'));
      final cpu = (host.sample!['cpu'] as Map)['utilization_percent'] as num;
      final memory =
          (host.sample!['memory'] as Map)['utilization_percent'] as num;
      expect(
          find.descendant(
              of: card, matching: find.text('${cpu.toStringAsFixed(0)}%')),
          findsOneWidget);
      expect(
          find.descendant(
              of: card, matching: find.text('${memory.toStringAsFixed(0)}%')),
          findsOneWidget);
    }
    expect(find.text('Approve once'), findsNothing);
    expect(find.text('Run status check'), findsNothing);
    await noScroll();
    await screenshot('monitor-dark');
    await tester.tap(find.byTooltip('Switch to light theme'));
    await tester.pump();
    await noScroll();
    tester.view.physicalSize = const Size(1000, 720);
    await tester.pump();
    await screenshot('monitor-light');
    await tester.tap(find.text('Details').last);
    await until(() => find.text('Telemetry access').evaluate().isNotEmpty,
        'Read verified host details');
    expect(find.byType(AlertDialog), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();
    final atlasHost =
        snapshot.hosts.singleWhere((host) => host.name.contains('Atlas'));
    final novaHost = snapshot.hosts.singleWhere((host) => host.name == 'Nova');
    Finder inCard(MonitoringHost host, String label) => find.descendant(
        of: find.byKey(ValueKey('monitor-card-${host.id}')),
        matching: find.text(label));
    await tester.tap(inCard(atlasHost, 'Disconnect'));
    await until(() => inCard(atlasHost, 'Disconnected').evaluate().isNotEmpty,
        'Disconnect only Atlas');
    expect(find.text('1 device online'), findsOneWidget);
    expect(inCard(atlasHost, '29%'), findsNothing);
    expect(inCard(atlasHost, '46%'), findsNothing);
    expect(inCard(novaHost, 'Online'), findsOneWidget);
    expect(inCard(novaHost, '73%'), findsOneWidget);
    await noScroll();
    await screenshot('monitor-disconnected-light');
    await until(
        () => find
            .ancestor(
                of: inCard(atlasHost, 'Connect'),
                matching: find.byWidgetPredicate(
                    (widget) => widget is OutlinedButton && widget.enabled))
            .evaluate()
            .isNotEmpty,
        'Wait for the disconnect request to settle');
    await tester.tap(inCard(atlasHost, 'Connect'));
    await until(
        () =>
            find.text('2 devices online').evaluate().isNotEmpty &&
            inCard(atlasHost, '29%').evaluate().isNotEmpty,
        'Reconnect Atlas with a fresh Go sample');
    final after = (await client.listHosts())
        .hosts
        .singleWhere((host) => host.id == atlasHost.id);
    expect(
        DateTime.parse(after.sample!['observed_at'] as String).isAfter(
            DateTime.parse(atlasHost.sample!['observed_at'] as String)),
        isTrue);
    expect(inCard(novaHost, 'Online'), findsOneWidget);
    tester.view.physicalSize = const Size(450, 700);
    await tester.pump();
    final cards = snapshot.hosts
        .map((host) => find.byKey(ValueKey('monitor-card-${host.id}')))
        .toList();
    expect(tester.getTopLeft(cards.last).dy,
        greaterThan(tester.getTopLeft(cards.first).dy));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
  });
}
