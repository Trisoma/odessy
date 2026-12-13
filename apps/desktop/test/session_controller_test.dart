import 'dart:async';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';

void main() {
  test('sidebar labels survive chat switches and reset on service replacement',
      () async {
    final api = LabelApi();
    final c = DesktopSession(api);
    await c.start();
    expect(c.sessionLabel('owned'), 'New chat');
    expect(c.sessionLabel('undiscovered'), 'Chat');
    api.prompted = true;
    await c.refresh();
    await c.newSession(retainCurrent: true);
    expect(c.sessionLabel('owned'), 'Check the lab');
    expect(c.savedConversationFor('owned'), 'saved-chat');
    expect(c.sessionLabel('owned2'), 'New chat');
    await c.replace(ResumeApi());
    expect(c.savedConversationFor('owned'), isNull);
    expect(c.sessionLabel('owned2'), 'Chat');
    await c.shutdown();
    c.dispose();
  });
  test('resume selects a live session without create delete or replay',
      () async {
    final api = ResumeApi();
    final c = DesktopSession(api);
    await c.start();
    expect(await c.resumeSession('other'), isTrue);
    expect(c.session!.id, 'other');
    expect(api.creates, 1);
    expect(api.deletes, 0);
    api.fail = true;
    expect(await c.resumeSession('missing'), isFalse);
    expect(c.session!.id, 'other');
    await c.shutdown();
    expect(api.deleted, ['owned']);
    c.dispose();
  });
  test('grouped new sessions retain their prior runtime owner until shutdown',
      () async {
    final api = ResumeApi();
    final c = DesktopSession(api);
    await c.start();
    await c.newSession(retainCurrent: true);
    expect(api.deletes, 0);
    expect(api.creates, 2);
    await c.shutdown();
    expect(api.deleted.toSet(), {'owned', 'owned2'});
    c.dispose();
  });

  test(
      'explicit new session closes the previous session without closing transport',
      () async {
    final api = LifecycleApi();
    final controller = DesktopSession(api);
    await controller.start();
    await controller.newSession();
    expect(api.deletes, 1);
    expect(api.closes, 0);
    expect(controller.connected, isTrue);
    expect(controller.session, isNotNull);
    await controller.shutdown();
    expect(api.deletes, 2);
    controller.dispose();
  });
  test('session profile list is parsed and preserved by snapshot reduction',
      () {
    final parsed = Session.fromJson({
      'id': 'session',
      'selected_profile': 'current',
      'available_profiles': ['current', 'local'],
    });
    expect(reduceSessionSnapshot(null, parsed).availableProfiles,
        ['current', 'local']);
    expect(
        Session.fromJson({'id': 'old', 'selected_profile': 'current'})
            .availableProfiles,
        isNull);
    expect(
        () => Session.fromJson({
              'id': 'invalid',
              'selected_profile': 'current',
              'available_profiles': ['current', 42]
            }),
        throwsA(isA<TypeError>()));
  });
  test('session model choices come from its own snapshot', () async {
    final c = DesktopSession(SessionProfilesApi());
    await c.start();
    expect(c.profiles, ['current', 'session-model']);
    await c.refresh();
    expect(c.profiles, ['current', 'session-model']);
    c.dispose();
  });

  test('provider failure is shown from sanitized backend error event',
      () async {
    final api = ReconnectApi();
    final c = DesktopSession(api);
    await c.start();
    api.first.add(SessionEvent(1, 'error', {
      'message': 'deepseek API call failed (400): invalid model identifier'
    }));
    await Future<void>.delayed(Duration.zero);
    expect(c.error, contains('invalid model identifier'));
    expect(c.status, 'Failed');
    c.dispose();
  });

  test('a new voice turn clears the previous turn failure', () async {
    final api = ReconnectApi();
    final c = DesktopSession(api);
    addTearDown(c.dispose);
    await c.start();
    api.first.add(SessionEvent(1, 'error', {'message': 'Command blocked.'}));
    await Future<void>.delayed(Duration.zero);
    expect(c.status, 'Failed');

    api.first.add(SessionEvent(2, 'transcript', {
      'role': 'user',
      'text': 'Check the status of the lab server',
    }));
    await Future<void>.delayed(Duration.zero);
    expect(c.error, isEmpty);
    expect(c.status, 'Ready');
  });

  test('picker labels use actual provider and model metadata', () async {
    final c = DesktopSession(MetadataApi());
    await c.start();
    expect(c.profileLabel('current'), contains('deepseek-flash'));
    expect(c.profileLabel('current'), contains('deepseek'));
    expect(c.profiles, contains('current'));
    c.dispose();
  });
  test('shutdown is awaitable and idempotent', () async {
    final api = LifecycleApi();
    final c = DesktopSession(api);
    await c.start();
    await Future.wait([c.shutdown(), c.shutdown()]);
    expect(api.deletes, 1);
    expect(api.closes, 1);
    expect(c.connected, false);
    expect(await c.send('after shutdown'), false);
    c.dispose();
  });
  test('memory credentials are isolated and explicitly ephemeral', () async {
    final store = MemoryCredentialStore();
    await store.write('local', 'secret');
    expect(store.persistsAcrossRestarts, false);
    expect(await store.read('remote'), isNull);
    expect(await MemoryCredentialStore().read('local'), isNull);
    await store.remove('local');
    expect(await store.read('local'), isNull);
  });
  test('reconnect restores the same session without resubmitting', () async {
    final api = ReconnectApi();
    final c = DesktopSession(api);
    await c.start();
    await c.send('hello');
    api.first.addError(const ApiFailure(500));
    await Future<void>.delayed(const Duration(milliseconds: 2200));
    expect(c.connected, true);
    expect(api.sends, 1);
    expect(api.creates, 1);
    expect(c.session!.messages.where((m) => m.role == 'assistant').length, 1);
    c.dispose();
  });
  test('failed Stop does not claim cancellation', () async {
    final c = DesktopSession(FailedStopApi());
    await c.start();
    await c.send('hello');
    await c.stop();
    expect(c.session!.running, true);
    expect(c.status.startsWith('Stopped'), false);
    expect(c.error, isNotEmpty);
    c.dispose();
  });
  test('settings transaction cannot follow a connection replacement', () async {
    final first = DelayedSettingsApi();
    final second = DelayedSettingsApi();
    final c = DesktopSession(first);
    await c.start();
    final save = c.updateConsultationLimit(2);
    final outcome = expectLater(save, throwsStateError);
    await c.replace(second);
    first.gate.complete({
      'settings': {'max_consultations': 1},
      'participants': {}
    });
    await outcome;
    expect(first.writes, 0);
    expect(second.writes, 0);
    c.dispose();
  });
  test('non-demo service without guarded settings cannot perform legacy save',
      () async {
    final api = LegacySettingsApi();
    final c = DesktopSession(api);
    await c.start();
    await expectLater(c.loadSettings(), throwsStateError);
    await expectLater(c.updateConsultationLimit(4), throwsStateError);
    expect(api.writes, 0);
    c.dispose();
  });
  test('one foreground turn, pinned model and stale response protection',
      () async {
    final c = DesktopSession(DemoApi(delay: const Duration(milliseconds: 30)));
    await c.start();
    expect(await c.send('hello'), true);
    expect(await c.send('must not run'), false);
    await c.select('local');
    expect(c.session!.activeProfile, 'auto');
    expect(c.session!.selectedProfile, 'local');
    await c.stop();
    await c.resolve({'id': 'obsolete'}, approved: true);
    expect(c.error, contains('no longer pending'));
    c.dispose();
  });
  test('switching connection during an active turn is refused', () async {
    final c = DesktopSession(DemoApi());
    await c.start();
    await c.send('hello');
    final original = c.api;
    await c.replace(DemoApi());
    expect(identical(c.api, original), true);
    expect(c.error, contains('Stop'));
    c.dispose();
  });
}

class SessionProfilesApi extends DemoApi {
  @override
  Future<List<String>> profiles() async => ['global-only'];
  @override
  Future<Session> createSession() => snapshot('demo');
  @override
  Future<Session> snapshot(String sid) async => Session(sid,
      selectedProfile: 'current',
      availableProfiles: ['current', 'session-model']);
}

class FailedStopApi extends DemoApi {
  @override
  Future<void> stop(String sid) async => throw const ApiFailure(500);
}

class ReconnectApi extends DemoApi {
  ReconnectApi() : super(delay: const Duration(milliseconds: 20));
  final first = StreamController<SessionEvent>();
  int sends = 0, creates = 0, streams = 0;
  @override
  Future<Session> createSession() {
    creates++;
    return super.createSession();
  }

  @override
  Future<void> send(String sid, String text) {
    sends++;
    return super.send(sid, text);
  }

  @override
  Stream<SessionEvent> events(String sid, int after) =>
      streams++ == 0 ? first.stream : super.events(sid, after);
  @override
  void close() {
    unawaited(first.close());
    super.close();
  }
}

class DelayedSettingsApi extends DemoApi {
  final gate = Completer<Json>();
  int writes = 0;
  @override
  Future<Json> settings() => gate.future;
  @override
  Future<Json> saveSettings(Json value) async {
    writes++;
    return value;
  }
}

class LegacySettingsApi extends DemoApi {
  int writes = 0;
  @override
  bool get isDemo => false;
  @override
  Future<Json> saveSettings(Json value) async {
    writes++;
    return value;
  }
}

class LifecycleApi extends DemoApi {
  int deletes = 0, closes = 0;
  @override
  Future<void> deleteSession(String sid) async {
    deletes++;
  }

  @override
  void close() {
    closes++;
    super.close();
  }
}

class MetadataApi extends DemoApi implements ProfileMetadataApi {
  @override
  Future<List<String>> profiles() async => ['current'];
  @override
  Future<List<Profile>> profileMetadata() async => [
        Profile('current', {'provider': 'deepseek', 'model': 'deepseek-flash'})
      ];
}

class ResumeApi extends LifecycleApi {
  int creates = 0;
  bool fail = false;
  final deleted = <String>[];
  @override
  Future<Session> createSession() async =>
      Session(++creates == 1 ? 'owned' : 'owned2', selectedProfile: 'local');
  @override
  Future<Session> snapshot(String sid) async {
    if (fail) throw const ApiFailure(404);
    return Session(sid, selectedProfile: 'local');
  }

  @override
  Future<void> deleteSession(String sid) async {
    deleted.add(sid);
    await super.deleteSession(sid);
  }
}

class LabelApi extends ResumeApi {
  bool prompted = false;
  @override
  Future<Session> snapshot(String sid) async => Session(sid,
      conversationId: prompted ? 'saved-chat' : null,
      messages: prompted
          ? const [ChatMessage('user', '  Check\n the lab  ')]
          : const []);
}
