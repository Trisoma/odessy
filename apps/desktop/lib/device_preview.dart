import 'dart:io';
import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';
import 'app/app.dart';
import 'app/preferences/local_preferences_store.dart';
import 'app/preferences/shell_layout_store.dart';
import 'app/workspaces/local_project_store.dart';

/// Explicit source-only entry point; never attaches to the installed application.
void main(List<String> arguments) {
  WidgetsFlutterBinding.ensureInitialized();
  const endpoint = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_URL');
  const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
  if (endpoint.isEmpty || token.isEmpty) {
    throw StateError(
        'Set the source preview URL and ephemeral token at launch.');
  }
  final state =
      Directory('${Directory.systemTemp.path}/odessy-device-status-preview');
  runApp(OdessyApp(
    api: LocalApi(Uri.parse(endpoint), token),
    preferencesStore: LocalPreferencesStore(state),
    projectStore: LocalProjectStore(state),
    shellLayoutStore: LocalShellLayoutStore(state),
  ));
}
