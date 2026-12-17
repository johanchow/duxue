import 'package:duxue_app/core/api/models/artifact_delivery.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/ward_creative_work.dart';
import 'package:duxue_app/providers.dart';
import 'package:duxue_app/shared/voice_composer.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  int version = 1, revision = 1;
  final deliveries = <int>[];
  final commands = <String>[];
  Map<String, dynamic> get doc => {
        'title': '地轴朝向',
        'artifact_type': 'interactive_courseware',
        'artifact_id': 'stage',
        'active_version': version,
        'version': version,
        'state_revision': revision,
        'saved': true,
        'can_undo': version == 2,
        'can_redo': version == 1 && revision > 1,
      };
  @override
  Future<List<Map<String, dynamic>>> savedWorks() async => [doc];
  @override
  Future<Map<String, dynamic>> wardArtifact(String id) async => doc;
  @override
  Future<DeliveryView> delivery(DeliveryRequest request) async {
    expect(request.params,
        {'mode': 'study', 'audience': 'student', 'stage': 'study'});
    deliveries.add(request.version);
    return const DeliveryView('原理示意模型', [], [], [], html: '<svg/>');
  }

  @override
  Future<Map<String, dynamic>> changeWardArtifact(
      String id, Map<String, dynamic> command) async {
    expect(command['expected_revision'], revision++);
    commands.add(command['action']);
    if (command['action'] == 'revise') expect(command['instruction'], '地球放大一点');
    version = command['action'] == 'undo' ? 1 : 2;
    return doc;
  }
}

void main() {
  testWidgets('学生从作品库打开互动、语音修改、撤销和重做均只用自学交付', (tester) async {
    final api = _Api();
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: WardWorksLibrary())));
    await tester.pumpAndSettle();
    await tester.tap(find.text('地轴朝向'));
    await tester.pumpAndSettle();
    expect(find.text('原理示意模型'), findsOneWidget);
    await tester.tap(find.text('改一改'));
    await tester.pumpAndSettle();
    await tester
        .widget<VoiceComposer>(find.byType(VoiceComposer))
        .onVoiceFinal('地球放大一点');
    await tester.pumpAndSettle();
    for (final operation in ['撤销', '重做']) {
      await tester.tap(find.byTooltip(operation));
      await tester.pumpAndSettle();
    }
    expect(api.commands, ['revise', 'undo', 'redo']);
    expect(api.deliveries, [1, 2, 1, 2]);
    await tester.pumpWidget(const SizedBox());
  });
}
