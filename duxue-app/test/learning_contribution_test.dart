import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/learning_contribution.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  String? timing;
  int version = 0;
  @override
  Future<Map<String, dynamic>> feedbackPreference() async =>
      {'timing': timing, 'version': version};
  @override
  Future<void> setFeedbackPreference(String? value, int expected) async {
    expect(expected, version);
    version++;
    timing = value;
  }
}

void main() {
  testWidgets('a contribution is distinct from a confirmed oral preference',
      (tester) async {
    final api = _Api();
    String? action;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ContributionMenu(
      api: api,
      value: null,
      onChanged: (value) => action = value,
    ))));
    Future<void> tap(String label) async {
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    await tap('本次表达 ▾');
    await tap('我的预测');
    expect(action, 'prediction');
    expect(api.version, 0);
    for (final choice in ['说完再纠正', '即时纠正', '撤回偏好']) {
      await tap('本次表达 ▾');
      await tap('口语纠正偏好');
      await tap(choice);
    }
    expect(api.version, 3);
    expect(api.timing, isNull);
    expect(action, 'prediction');
  });

  test('verification never claims mastery', () {
    expect(verificationLabel('verified_step'), '仅部分步骤已核验');
    expect(verificationLabel('source_unavailable'), '学习记录暂不可用');
    expect(verificationLabel(null), '核验状态未知');
  });
}
