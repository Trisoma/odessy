import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import 'app/theme.dart';
import 'features/devices/controllers/device_monitoring_controller.dart';
import 'features/devices/presentation/device_layout_prototype.dart';
import 'features/devices/presentation/device_monitor_inventory.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  const endpoint = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_URL');
  const token = String.fromEnvironment('ODESSY_DEVICE_PREVIEW_TOKEN');
  final uri = Uri.tryParse(endpoint);
  if (uri == null ||
      uri.scheme != 'http' ||
      uri.host != '127.0.0.1' ||
      uri.userInfo.isNotEmpty ||
      token.isEmpty) {
    throw StateError('Set the loopback preview URL and its ephemeral token.');
  }
  runApp(DeviceLayoutPreviewApp(
      api: LocalApi(uri, token), previewEndpoint: uri, previewToken: token));
}

class DeviceLayoutPreviewApp extends StatefulWidget {
  const DeviceLayoutPreviewApp(
      {super.key,
      required this.api,
      this.initialDark = true,
      this.previewEndpoint,
      this.previewToken});

  final OdessyApi api;
  final bool initialDark;
  final Uri? previewEndpoint;
  final String? previewToken;

  @override
  State<DeviceLayoutPreviewApp> createState() => _DeviceLayoutPreviewAppState();
}

class _DeviceLayoutPreviewAppState extends State<DeviceLayoutPreviewApp> {
  late bool _dark = widget.initialDark;
  final _monitor = DeviceMonitoringController();
  final _http = HttpClient()..connectionTimeout = const Duration(seconds: 5);
  Map<String, DeviceMonitorConnection> _connections = {};
  bool _changingConnection = false;
  String? _connectionError;

  Future<void> _readConnections([String? id, bool? connect]) async {
    final endpoint = widget.previewEndpoint;
    final token = widget.previewToken;
    if (endpoint == null ||
        endpoint.host != '127.0.0.1' ||
        endpoint.scheme != 'http' ||
        token == null ||
        _changingConnection) {
      return;
    }
    setState(() {
      _changingConnection = true;
      _connectionError = null;
    });
    try {
      final path = id == null
          ? '/v1/preview/monitor-connections'
          : '/v1/preview/monitor-connections/$id/${connect! ? 'connect' : 'disconnect'}';
      final request = await _http.openUrl(
          id == null ? 'GET' : 'PUT', endpoint.resolve(path));
      request.followRedirects = false;
      request.headers.set(HttpHeaders.authorizationHeader, 'Bearer $token');
      final response =
          await request.close().timeout(const Duration(seconds: 5));
      final body = await response
          .transform(utf8.decoder)
          .join()
          .timeout(const Duration(seconds: 5));
      if (response.statusCode != 200) {
        throw StateError('Connection request failed');
      }
      final data = jsonDecode(body) as Map<String, dynamic>;
      final connections = data.map((id, value) => MapEntry(
          id,
          DeviceMonitorConnection(
              connected: value['connected'] as bool,
              connectedAfter: DateTime.tryParse(
                  value['connected_after'] as String? ?? ''))));
      if (!mounted) return;
      setState(() => _connections = connections);
      if (id != null) await _monitor.refresh();
    } catch (_) {
      if (mounted) {
        setState(() {
          _connections = {};
          _connectionError =
              'Connection state unavailable. Refresh to check again.';
        });
      }
    } finally {
      if (mounted) setState(() => _changingConnection = false);
    }
  }

  @override
  void initState() {
    super.initState();
    _monitor.bind(widget.api);
    _readConnections();
  }

  @override
  void dispose() {
    _http.close(force: true);
    _monitor.dispose();
    widget.api.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = odessyTheme(_dark ? Brightness.dark : Brightness.light);
    final colors = theme.colorScheme;
    return MaterialApp(
      title: 'Odessy · Devices Preview',
      debugShowCheckedModeBanner: false,
      theme: theme,
      home: Scaffold(
        body: DecoratedBox(
          decoration: BoxDecoration(
              gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [
              Color.alphaBlend(
                  colors.primary.withValues(alpha: _dark ? .10 : .06),
                  colors.surface),
              colors.surface,
              Color.alphaBlend(
                  colors.secondary.withValues(alpha: _dark ? .04 : .035),
                  colors.surface),
            ],
            stops: const [0, .65, 1],
          )),
          child: DeviceLayoutPrototype(
            monitor: _monitor,
            connections: _connections,
            connectionBusy: _changingConnection,
            connectionError: _connectionError,
            onConnectionChange: (id, connected) =>
                _readConnections(id, connected),
            onRefreshConnections: widget.previewEndpoint == null
                ? null
                : () => _readConnections(),
            themeControl: IconButton(
              tooltip: _dark ? 'Switch to light theme' : 'Switch to dark theme',
              onPressed: () => setState(() => _dark = !_dark),
              icon: Icon(
                  _dark ? Icons.light_mode_outlined : Icons.dark_mode_outlined),
            ),
          ),
        ),
      ),
    );
  }
}
