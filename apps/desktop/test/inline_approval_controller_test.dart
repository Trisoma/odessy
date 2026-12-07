import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/session_controller.dart';
import 'package:odessy_desktop/features/conversation/controllers/voice_controller.dart';
import 'conversation_presentation_test.dart' show ConversationFixtureApi, interactionFixture;

class ApprovalAudioApi extends ConversationFixtureApi implements DesktopVoiceApi {
  final actions=<String>[];
  bool modern=true;
  @override
  Future<VoiceSnapshot> voiceState(String sid) async => VoiceSnapshot.fromJson({
    'supported':true,'state':'idle','approval_voice_supported':modern,'output_active':true});
  @override
  Future<VoiceSnapshot> voiceCommand(String sid,String action,{String? captureId,String? interactionId}) async {
    actions.add(action);expect(interactionId,'request-1');return voiceState(sid);
  }
}
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('new approval speaks once; refresh, ordinary dictation and reopening cannot answer',() async {
    final api=ApprovalAudioApi();final c=DesktopSession(api);await c.start();
    final v=VoiceController(c);await v.refresh();
    api.pending=[interactionFixture()];await c.refresh();await Future<void>.delayed(Duration.zero);
    expect(api.actions,['speak_approval']);
    await c.refresh();await Future<void>.delayed(Duration.zero);await v.command('start_capture');
    expect(api.actions,['speak_approval']);expect(api.approvals,0);
    v.dispose();final reopened=VoiceController(c);await reopened.refresh();await c.refresh();
    await Future<void>.delayed(Duration.zero);expect(api.actions,['speak_approval']);
    reopened.dispose();await c.shutdown();c.dispose();
  });
  test('older service leaves approval voice disabled',() async {
    final api=ApprovalAudioApi()..modern=false;final c=DesktopSession(api);await c.start();
    final v=VoiceController(c);await v.refresh();api.pending=[interactionFixture()];await c.refresh();
    await Future<void>.delayed(Duration.zero);expect(v.approvalVoiceAvailable,isFalse);expect(api.actions,isEmpty);
    v.dispose();await c.shutdown();c.dispose();
  });
}
