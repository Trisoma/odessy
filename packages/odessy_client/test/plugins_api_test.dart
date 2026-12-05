import 'dart:convert';
import 'dart:io';
import 'package:test/test.dart';
import 'package:odessy_client/odessy_client.dart';

void main() {
  test('catalog encodes names, authenticates, and mutations are not retried',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final api = LocalApi(
        Uri.parse('http://127.0.0.1:${server.port}'), 'plugin-fixture');
    final requests = <String>[];
    server.listen((request) async {
      expect(request.headers.value('authorization'), 'Bearer plugin-fixture');
      requests.add('${request.method} ${request.uri.path}');
      if (request.uri.path.endsWith('/details')) {
        expect(request.uri.queryParameters['name'], '@qqiqiq/dsh-calculator');
        expect(request.uri.queryParameters['version'], '1.2.0');
      }
      if (request.method == 'POST') {
        final body = jsonDecode(await utf8.decoder.bind(request).join());
        expect(body, {
          'name': '@qqiqiq/dsh-calculator',
          'version': '1.2.0',
          'action': 'install'
        });
        request.response.statusCode = 503;
        request.response.write('{"detail":"unavailable"}');
      } else {
        request.response.write('{"items":[]}');
      }
      await request.response.close();
    });
    try {
      await api.pluginCatalog('calculator');
      await api.pluginDetails('@qqiqiq/dsh-calculator', '1.2.0');
      await api.pluginInventory();
      await expectLater(
          api.mutatePlugin('@qqiqiq/dsh-calculator', '1.2.0', 'install'),
          throwsA(isA<ApiFailure>()));
      expect(requests, [
        'GET /v1/plugins/catalog',
        'GET /v1/plugins/details',
        'GET /v1/plugins',
        'POST /v1/plugins'
      ]);
    } finally {
      api.close();
      await server.close(force: true);
    }
  });
}
