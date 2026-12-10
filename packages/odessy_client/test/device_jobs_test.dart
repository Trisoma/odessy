import 'dart:convert';
import 'dart:io';
import 'package:test/test.dart';
import 'package:odessy_client/odessy_client.dart';

Map<String, dynamic> jobJson(
        {String sid = 'chat-a', String state = 'completed'}) =>
    {
      'id': 'job-a',
      'session_id': sid,
      'device_id': 'sim-nova-002',
      'alias': 'nova',
      'generation': 1,
      'operation': 'device.image',
      'state': state,
      'result': {'simulated': true},
      'reason': null,
      'cancel_requested': false,
      'dispatched': true,
      'artifact': state == 'completed'
          ? {
              'artifact_id': 'image-a',
              'job_id': 'job-a',
              'media_type': 'image/png',
              'byte_size': 70,
            }
          : null,
    };
final png = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNQmXbnPwAFDgKWks+QpwAAAABJRU5ErkJggg==');

void main() {
  test('metadata rejects invalid state, resource IDs and mismatched image', () {
    for (final change in [
      {'state': 'success'},
      {'id': '../job'},
      {'session_id': 'a/b'},
      {'cancel_requested': 'true'},
      {'generation': -1},
      {'conversation_id': 7},
      {'conversation_id': '../foreign'},
      {'conversation_id': ''},
      {'turn_id': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'},
      {'conversation_id': 'saved-a', 'turn_id': '../turn'},
      {
        'result': {'text': 'x' * 32769}
      },
      {
        'artifact': {
          'artifact_id': 'a',
          'job_id': 'other',
          'media_type': 'image/png',
          'byte_size': 70
        }
      },
      {'state': 'unconfirmed'},
    ]) {
      expect(() => DeviceJob.fromJson({...jobJson(), ...change}),
          throwsFormatException);
    }
    final unconfirmed = DeviceJob.fromJson({
      ...jobJson(state: 'unconfirmed'),
      'cancel_requested': true,
      'reason': 'connection lost'
    });
    expect(unconfirmed.stateLabel, 'Unconfirmed');
    expect(unconfirmed.reason, 'connection lost');
  });

  test('job and PNG reads use exact owning paths, bearer auth and no mutations',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final paths = <String>[];
    server.listen((request) async {
      expect(request.method, 'GET');
      expect(request.headers.value('authorization'), 'Bearer fixture-token');
      paths.add(request.uri.path);
      if (request.uri.path.endsWith('/image-a')) {
        request.response.headers.contentType = ContentType('image', 'png');
        request.response.add(png);
      } else {
        request.response.headers.contentType = ContentType.json;
        request.response.write(jsonEncode(jobJson()));
      }
      await request.response.close();
    });
    final api =
        LocalApi(Uri.parse('http://127.0.0.1:${server.port}'), 'fixture-token');
    try {
      final job = await api.deviceJob('chat-a', 'job-a');
      expect(await api.deviceArtifact(job), png);
      expect(paths, [
        '/v1/sessions/chat-a/device-jobs/job-a',
        '/v1/sessions/chat-a/device-jobs/job-a/artifacts/image-a'
      ]);
      await expectLater(
          api.deviceJob('other-chat', 'job-a'), throwsFormatException);
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('conversation reads retain the original session and reject foreign rows',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final paths = <String>[];
    var foreign = false;
    server.listen((request) async {
      expect(request.method, 'GET');
      expect(request.headers.value('authorization'), 'Bearer fixture-token');
      paths.add(request.uri.path);
      if (request.uri.path.endsWith('/image-a')) {
        request.response.headers.contentType = ContentType('image', 'png');
        request.response.add(png);
      } else {
        request.response.headers.contentType = ContentType.json;
        request.response.write(jsonEncode({
          'jobs': [
            {
              ...jobJson(),
              'conversation_id': foreign ? 'other' : 'saved-a',
              'turn_id': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
            }
          ]
        }));
      }
      await request.response.close();
    });
    final api =
        LocalApi(Uri.parse('http://127.0.0.1:${server.port}'), 'fixture-token');
    try {
      final jobs = await api.conversationDeviceJobs('saved-a');
      expect(jobs.single.sessionId, 'chat-a');
      expect(jobs.single.turnId, 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
      expect(await api.conversationDeviceArtifact('saved-a', jobs.single), png);
      expect(paths, [
        '/v1/conversations/saved-a/device-jobs',
        '/v1/conversations/saved-a/device-jobs/job-a/artifacts/image-a',
      ]);
      expect(() => api.conversationDeviceArtifact('other', jobs.single),
          throwsFormatException);
      expect(paths.length, 2, reason: 'Foreign reads fail before HTTP');
      foreign = true;
      await expectLater(
          api.conversationDeviceJobs('saved-a'), throwsFormatException);
      await expectLater(api.deviceJobs('wrong-session'), throwsFormatException);
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  for (final scenario in [
    'redirect',
    'wrong-type',
    'oversized',
    'bad-png',
    'denied'
  ]) {
    test('artifact refuses $scenario without following a redirect', () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      var requests = 0;
      server.listen((request) async {
        requests++;
        if (scenario == 'redirect') {
          request.response.statusCode = 302;
          request.response.headers.set('location', '/leak');
        } else if (scenario == 'denied') {
          request.response.statusCode = 404;
        } else {
          request.response.headers.contentType = scenario == 'wrong-type'
              ? ContentType.json
              : ContentType('image', 'png');
          request.response.add(scenario == 'oversized'
              ? [...png, 0]
              : scenario == 'bad-png'
                  ? List.filled(70, 0)
                  : png);
        }
        await request.response.close();
      });
      final api = LocalApi(
          Uri.parse('http://127.0.0.1:${server.port}'), 'fixture-token');
      try {
        await expectLater(api.deviceArtifact(DeviceJob.fromJson(jobJson())),
            throwsA(anything));
        expect(requests, 1);
      } finally {
        api.close();
        await server.close(force: true);
      }
    });
  }
}
