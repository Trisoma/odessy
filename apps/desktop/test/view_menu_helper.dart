import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> openViewDestination(WidgetTester tester, String label) async {
  await tester.tap(find.widgetWithText(SubmenuButton, 'View'));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(ValueKey('menu-$label')).hitTestable());
}
