// Opt-in paid smoke test. The loopback fixture supplies a single synthetic
// thread over adb reverse. No cloud key or real account goes into this APK.
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/live_talk.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/live_talk_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

class _NoLogin extends TokenStorage {
  const _NoLogin();
  @override
  Future<String?> get access async => null;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  const port = int.fromEnvironment('LIVE_TALK_TEST_PORT');
  testWidgets('native LiveTalk joins, receives a board note and hangs up',
      (tester) async {
    final client =
        ApiClient(baseUrl: 'http://127.0.0.1:$port', tokens: const _NoLogin());
    final api = LiveTalkApi(client, 'synthetic');
    Future<void> waitFor(Finder target, {int seconds = 30}) async {
      for (var i = 0; i < 4 * seconds; i++) {
        await tester.pump(const Duration(milliseconds: 250));
        if (target.evaluate().isNotEmpty) return;
      }
      fail('Timed out waiting for $target');
    }

    await tester.pumpWidget(
        MaterialApp(initialRoute: '/', home: LiveTalkPage(api: api)));
    await waitFor(find.byType(EditableText));
    try {
      await tester.enterText(
          find.byType(TextField), '做一次中文模拟面试，等我先发言，把题目写到面板，语音只做简短提示。');
      await tester.pump();
      await tester.ensureVisible(find.text('预览安排'));
      await tester.tap(find.text('预览安排'));
      await tester.scrollUntilVisible(find.text('开始对谈'), 160,
          scrollable: find.byType(Scrollable).first,
          maxScrolls: 240,
          duration: const Duration(milliseconds: 250));
      await tester.tap(find.text('开始对谈'));
      await waitFor(find.text('正在对谈'));
      await tester.tap(find.byTooltip('静音'));
      await waitFor(find.byTooltip('开麦'));
      await tester.enterText(
          find.byType(TextField), '在面板上写出两道项目管理面试问题，语音只说请看面板。');
      await tester.pump();
      await tester.tap(find.byIcon(Icons.send));
      await waitFor(find.byWidgetPredicate(
          (w) => w is SelectableText && (w.data?.startsWith('AI　') ?? false)));
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      await tester.ensureVisible(find.byTooltip('扬声器'));
      await tester.tap(find.byTooltip('扬声器'));
      await waitFor(find.byIcon(Icons.volume_up), seconds: 5);
      await tester.tap(find.byTooltip('扬声器'));
      await waitFor(find.byIcon(Icons.hearing), seconds: 5);
      await tester.tap(find.text('手动控制发言'));
      await waitFor(find.text('开始发言'), seconds: 7);
      expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
          isNull);
      await tester.pump(const Duration(seconds: 4));
      await tester.ensureVisible(find.byTooltip('挂断'));
      await tester.tap(find.byTooltip('挂断'));
      await waitFor(find.text('对谈已结束'));
    } finally {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump(const Duration(seconds: 1));
      client.dio.close();
    }
  }, skip: port == 0);
}
