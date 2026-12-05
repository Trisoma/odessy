import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/features/conversation/presentation/composer_context_bar.dart';

void main() {
  for (final brightness in Brightness.values) {
    for (final width in [320.0, 600.0, 1000.0]) {
      testWidgets('composer context at $width in $brightness', (tester) async {
        tester.view.physicalSize = Size(width, 650);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        var devicesOpened = false, workspaceOpened = false;
        await tester.pumpWidget(MaterialApp(
          theme: odessyTheme(brightness),
          home: Scaffold(
              body: MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(1.6)),
            child: ComposerContextBar(
              workspacePath: r'C:\projects\a-very-long-project-directory-name',
              onOpenWorkspace: () => workspaceOpened = true,
              deviceControl: TextButton.icon(
                onPressed: () => devicesOpened = true,
                icon: const Icon(Icons.computer_outlined, size: 16),
                label: const Text('This computer'),
              ),
            ),
          )),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text('a-very-long-project-directory-name'), findsOneWidget);
        expect(find.text(r'C:\projects\a-very-long-project-directory-name'),
            findsNothing);
        await tester.tap(find.text('This computer'));
        await tester.tap(find.byKey(const Key('composer-workspace')));
        expect(devicesOpened, isTrue);
        expect(workspaceOpened, isTrue);
        expect(
            tester
                .widget<TextButton>(find.byKey(const Key('composer-branch')))
                .onPressed,
            isNull);
        final device = tester.getTopLeft(find.text('This computer'));
        final workspace =
            tester.getTopLeft(find.byKey(const Key('composer-workspace')));
        expect(workspace.dy > device.dy || workspace.dx > device.dx, isTrue);
      });
    }
  }
}
