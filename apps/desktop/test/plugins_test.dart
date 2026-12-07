import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/features/plugins/presentation/plugins_page.dart';
import 'package:odessy_desktop/app/theme.dart';

class PluginApi extends DemoApi implements PluginsApi {
  int mutations = 0;
  bool enabled = false;
  @override
  Future<Json> pluginCatalog(String query) async => {
        'items': [
          {
            'name': '@qqiqiq/dsh-calculator',
            'version': '1.2.0',
            'description': 'Native math tool'
          }
        ]
      };
  @override
  Future<Json> pluginDetails(String name, String version) async => {
        'name': name,
        'version': version,
        'description': 'Native math tool',
        'license': 'MIT',
        'required_runtime': 'Not declared',
        'compatibility': 'Native candidate',
        'installable': true,
      };
  @override
  Future<Json> pluginInventory() async => {
        'runtime': '0.2.1-rc.2',
        'profile': 'acp',
        'items': [
          if (mutations > 0)
            {
              'name': '@qqiqiq/dsh-calculator',
              'version': '1.2.0',
              'enabled': enabled
            }
        ]
      };
  @override
  Future<Json> mutatePlugin(String name, String version, String action) async {
    mutations++;
    enabled = action != 'disable';
    return pluginInventory();
  }
}

void main() {
  testWidgets(
      'browse and details do not install; confirm then disable explicitly',
      (tester) async {
    tester.view.physicalSize = const Size(1200, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final api = PluginApi();
    await tester
        .pumpWidget(MaterialApp(home: Scaffold(body: PluginsPage(api: api))));
    await tester.pumpAndSettle();
    expect(api.mutations, 0);
    expect(find.textContaining('Extend Odessy with third-party plugins'),
        findsOneWidget);
    expect(find.text('Search plugins'), findsOneWidget);
    await tester.tap(find.text('Calculator'));
    await tester.pumpAndSettle();
    expect(api.mutations, 0);
    await tester.ensureVisible(find.text('Install plugin'));
    await tester.tap(find.text('Install plugin'));
    await tester.pumpAndSettle();
    expect(api.mutations, 0);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(api.mutations, 0);
    await tester.tap(find.text('Install plugin'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();
    expect(api.mutations, 1);
    expect(find.text('Enabled for new Harness chats'), findsOneWidget);
    await tester.ensureVisible(find.text('Disable'));
    await tester.tap(find.text('Disable'));
    await tester.pumpAndSettle();
    expect(api.enabled, true);
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();
    expect(api.enabled, false);
    expect(find.text('Disabled for new Harness chats'), findsOneWidget);
  });

  for (final width in [390.0, 760.0, 1280.0]) {
    for (final brightness in Brightness.values) {
      testWidgets('theme $brightness at width $width supports scaled text',
          (tester) async {
        tester.view.physicalSize = Size(width, 1000);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(MaterialApp(
            theme: odessyTheme(brightness),
            home: MediaQuery(
                data: MediaQueryData(
                    size: Size(width, 1000),
                    textScaler: const TextScaler.linear(1.5)),
                child: Scaffold(body: PluginsPage(api: PluginApi())))));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text('Calculator'), findsOneWidget);
        await tester.tap(find.text('Installed'));
        await tester.pumpAndSettle();
        expect(find.text('No plugins installed'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  }
  testWidgets('disconnected surface never invents catalog or install success',
      (tester) async {
    await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: PluginsPage(api: DemoApi()))));
    await tester.pumpAndSettle();
    expect(find.textContaining('Connect to a live local Odessy service'),
        findsOneWidget);
    expect(find.text('Install plugin'), findsNothing);
  });
}
