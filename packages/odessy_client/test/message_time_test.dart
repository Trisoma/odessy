import 'dart:convert';
import 'dart:io';
import 'package:odessy_client/odessy_client.dart';
import 'package:test/test.dart';

void main() {
  Json event(int id, String role, String text, Object? time) => {
        'id': id,
        'type': 'transcript',
        'time': time,
        'data': {'role': role, 'text': text}
      };
  test(
      'HTTP snapshot preserves service event time with authenticated transport',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final api = LocalApi(
        Uri.parse('http://127.0.0.1:${server.port}'), 'timestamp-fixture');
    server.listen((request) async {
      expect(
          request.headers.value('authorization'), 'Bearer timestamp-fixture');
      request.response.headers.contentType = ContentType.json;
      request.response.write(jsonEncode({
        'id': 'a',
        'selected_profile': 'auto',
        'events': [event(1, 'user', 'hello', 1700000000)]
      }));
      await request.response.close();
    });
    try {
      final session = await api.snapshot('a');
      expect(session.messages.single.sentAt,
          DateTime.fromMillisecondsSinceEpoch(1700000000000, isUtc: true));
    } finally {
      api.close();
      await server.close(force: true);
    }
  });
  test('recorded times survive parsing, snapshot refresh and reopening', () {
    final input = <String, dynamic>{
      'id': 'a',
      'selected_profile': 'auto',
      'history': [
        {'user': 'hello', 'assistant': 'answer'}
      ],
      'events': [
        event(1, 'user', 'hello', 1700000000.25),
        event(2, 'assistant', 'answer', 1700000060)
      ]
    };
    final first = Session.fromJson(input);
    final reopened = Session.fromJson(input);
    expect(first.messages.first.sentAt,
        DateTime.fromMillisecondsSinceEpoch(1700000000250, isUtc: true));
    expect(reopened.messages.last.sentAt, first.messages.last.sentAt);
    expect(first.messages.first.sentAt!.isUtc, isTrue);
  });
  test('repeated messages and in-flight user use distinct original times', () {
    final parsed = Session.fromJson({
      'id': 'a',
      'selected_profile': 'auto',
      'running': true,
      'history': [
        {'user': 'same', 'assistant': 'answer'}
      ],
      'events': [
        event(1, 'user', 'same', 1000),
        event(2, 'assistant', 'answer', 1010),
        event(3, 'user', 'same', 1020)
      ]
    });
    expect(parsed.messages.map((m) => m.sentAt!.millisecondsSinceEpoch),
        [1000000, 1010000, 1020000]);
  });
  test('bounded event window does not fabricate times for older history', () {
    final parsed = Session.fromJson({
      'id': 'a',
      'selected_profile': 'auto',
      'history': [
        {'user': 'old', 'assistant': 'old answer'},
        {'user': 'same', 'assistant': 'answer'}
      ],
      'events': [
        event(5, 'user', 'same', 2000),
        event(6, 'assistant', 'answer', 2010)
      ]
    });
    expect(parsed.messages.take(2).every((m) => m.sentAt == null), isTrue);
    expect(parsed.messages.last.sentAt!.millisecondsSinceEpoch, 2010000);
  });
  for (final invalid in [
    null,
    'yesterday',
    {},
    double.nan,
    double.infinity,
    -1,
    1e20
  ]) {
    test('invalid optional time does not hide message: $invalid', () {
      final parsed = Session.fromJson({
        'id': 'a',
        'selected_profile': 'auto',
        'events': [event(1, 'user', 'visible', invalid)]
      });
      expect(parsed.messages.single.text, 'visible');
      expect(parsed.messages.single.sentAt, isNull);
    });
  }
}
