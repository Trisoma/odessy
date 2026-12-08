import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/features/conversation/presentation/chat_device_status.dart';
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
        var workspaceOpened = false;
        await tester.pumpWidget(MaterialApp(
          theme: odessyTheme(brightness),
          home: Scaffold(
              body: MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(1.6)),
            child: ComposerContextBar(
              workspacePath: r'C:\projects\a-very-long-project-directory-name',
              onOpenWorkspace: () => workspaceOpened = true,
              deviceControl: const ChatDeviceStatus(connected: true, devices: [
                ChatDevice(
                    id: 'local',
                    name: 'This laptop',
                    connected: true,
                    kind: 'local',
                    simulated: false),
              ]),
            ),
          )),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text('a-very-long-project-directory-name'), findsOneWidget);
        expect(find.text(r'C:\projects\a-very-long-project-directory-name'),
            findsNothing);
        await tester.tap(find.text('1 device connected'));
        await tester.tap(find.byKey(const Key('composer-workspace')));
        expect(find.byKey(const Key('chat-devices-menu')), findsNothing);
        expect(workspaceOpened, isTrue);
        expect(find.byKey(const Key('composer-branch')), findsNothing);
        expect(find.text('Branch unavailable'), findsNothing);
        final device = tester.getTopLeft(find.text('1 device connected'));
        final workspace =
            tester.getTopLeft(find.byKey(const Key('composer-workspace')));
        expect(workspace.dy > device.dy || workspace.dx > device.dx, isTrue);
      });
    }
  }
}
