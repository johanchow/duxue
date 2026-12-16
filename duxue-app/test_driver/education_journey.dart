// Run with the local journey launcher. Credentials are consumed once from
// the dedicated test package's private directory, never embedded in the APK.
import 'dart:convert';
import 'dart:io';

import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/day_story_pages.dart';
import 'package:duxue_app/l10n/app_localizations.dart';
import 'package:duxue_app/main.dart' show routerProvider;
import 'package:duxue_app/providers.dart';
import 'package:duxue_app/shared/renderers/chat_markdown.dart';
import 'package:duxue_app/shared/voice_composer.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:path_provider/path_provider.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('Ward and Guardian use separate live sessions', (tester) async {
    expect(kDebugMode && Platform.isAndroid, isTrue);
    final api = Uri.parse(apiBaseUrl);
    expect(api.host, '127.0.0.1');
    final root = await getApplicationSupportDirectory();
    expect(root.path, endsWith('/com.duxue.app.journey/files'));
    final file = File('${root.path}/journey.json');
    Future<void> waitFor(bool Function() ready, String stage,
        {int seconds = 150}) async {
      final clock = Stopwatch()..start();
      while (!ready()) {
        if (clock.elapsed.inSeconds > seconds) fail('Timed out at $stage');
        await tester.pump(const Duration(milliseconds: 250));
      }
    }

    await waitFor(file.existsSync, 'test fixture', seconds: 45);
    final data = jsonDecode(await file.readAsString()) as Map<String, dynamic>;
    await file.delete();
    const storage = TokenStorage();
    addTearDown(storage.clear);
    Future<void> login(String role) async {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      await storage.clear();
      final pair = data[role];
      if (role == 'guardian') {
        await storage.save(pair['access_token'], pair['refresh_token']);
      } else {
        await storage.saveWard(
            pair['access_token'], pair['refresh_token'], pair['ward_id']);
      }
      // Leave Flutter's test error handlers in place while using the real router.
      await tester.pumpWidget(ProviderScope(
          child: Consumer(
        builder: (_, ref, child) => MaterialApp.router(
          routerConfig: ref.watch(routerProvider),
          locale: const Locale('zh'),
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
        ),
      )));
      await waitFor(
          () => find
              .byType(role == 'guardian' ? NavigationBar : WardDayPage)
              .evaluate()
              .isNotEmpty,
          role,
          seconds: 35);
      await tester.pump(const Duration(seconds: 1));
    }

    Future<void> reply(String stage, String question) async {
      await waitFor(
          () => tester
              .widgetList<ChatMarkdownBody>(find.byType(ChatMarkdownBody))
              .any((w) => w.text.isNotEmpty && w.text != question),
          stage);
      await tester.pump(const Duration(seconds: 1));
      debugPrint('JOURNEY rendered $stage');
    }

    await login('ward');
    const question = '我们夏天时澳大利亚为什么是冬天？';
    final composer = tester.widget<VoiceComposer>(find.byType(VoiceComposer));
    await composer.onVoiceFinal(question);
    await reply('ward', question);
    await login('guardian');
    expect(find.byType(WardDayPage), findsNothing);
    await tester.tap(find.byIcon(Icons.chat_bubble_outline));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(question), findsNothing);
    const prompt = '用一句话告诉我，怎样用手电筒向孩子演示斜射？';
    if (find.byType(TextField).evaluate().isEmpty) {
      await tester.tap(find.text('轻点打字 · 按住说话'));
      await tester.pump(const Duration(seconds: 1));
    }
    await tester.enterText(find.byType(TextField).last, prompt);
    await tester.pump();
    await tester.tap(find.byTooltip('发送问题'));
    await reply('guardian', prompt);
    await login('second');
    expect(tester.widget<WardDayPage>(find.byType(WardDayPage)).wardId,
        data['second']['ward_id']);
    expect(find.byType(ChatMarkdownBody), findsNothing);
    debugPrint('JOURNEY isolated second student');
    await tester.pumpWidget(const SizedBox.shrink());
  }, timeout: const Timeout(Duration(minutes: 8)));
}
