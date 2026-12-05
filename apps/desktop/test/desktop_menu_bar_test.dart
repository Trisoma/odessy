import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_desktop/features/shell/presentation/app_icon_rail.dart';
import 'package:odessy_desktop/features/shell/presentation/desktop_menu_bar.dart';
import 'package:odessy_desktop/features/shell/presentation/device_sidebar.dart';

void main() {
  testWidgets('rail shows five labels and uses a gear for Settings',
      (tester) async {
    var opened = false;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: AppIconRail(
      destinations: const [
        SidebarDestination(
            label: 'Assistant', icon: Icons.chat_bubble_outline, onTap: null),
        SidebarDestination(
            label: 'Workspaces', icon: Icons.folder_open_outlined, onTap: null),
        SidebarDestination(
            label: 'Devices', icon: Icons.devices_outlined, onTap: null),
        SidebarDestination(
            label: 'Plugins', icon: Icons.extension_outlined, onTap: null),
      ],
      onSettings: () => opened = true,
    ))));
    for (final label in [
      'Chat',
      'Workspaces',
      'Devices',
      'Plugins',
      'Settings'
    ]) {
      expect(find.text(label), findsOneWidget);
    }
    expect(find.byType(TextButton), findsNWidgets(5));
    expect(find.byIcon(Icons.settings_outlined), findsOneWidget);
    await tester.tap(find.text('Settings'));
    expect(opened, isTrue);
  });

  testWidgets('View opens moved screens and Help opens public links',
      (tester) async {
    final destinations = <String>[];
    final links = <Uri>[];
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Align(
      alignment: Alignment.topLeft,
      child: DesktopMenuBar(
        onSidebar: null,
        sidebarLabel: 'Expand sidebar',
        onNavigate: destinations.add,
        openLink: (uri) async {
          links.add(uri);
          return true;
        },
      ),
    ))));
    Future<void> choose(String menu, String item) async {
      await tester.tap(find.widgetWithText(SubmenuButton, menu));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(ValueKey('menu-$item')));
      await tester.pumpAndSettle();
    }

    for (final route in ['Activity & usage', 'Jobs', 'Handoffs']) {
      await choose('View', route);
    }
    expect(destinations, ['Activity & usage', 'Jobs', 'Handoffs']);
    await choose('Help', 'Tutorial');
    await choose('Help', 'Online documentation');
    await choose('Help', 'GitHub issues');
    expect(links,
        [desktopTutorial, desktopDocumentation, desktopIssues].map(Uri.parse));
    expect(tester.takeException(), isNull);
  });
}
