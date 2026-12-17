import 'package:duxue_app/shared/app_ui.dart';
import 'package:duxue_app/shared/study_illustration.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('sunrise settles once and reduced motion keeps the sprint action',
      (tester) async {
    var presses = 0;
    Widget scene(bool reduce) => MaterialApp(
          theme: buildAppTheme(),
          home: MediaQuery(
            data: MediaQueryData(
                size: const Size(390, 844), disableAnimations: reduce),
            child: Scaffold(
                body: Center(
                    child: StudyIllustration(
                        label: '试一轮专注挑战', onPressed: () => presses++))),
          ),
        );
    await tester.pumpWidget(scene(false));
    await tester.pump(const Duration(milliseconds: 200));
    expect(tester.binding.transientCallbackCount, greaterThan(0));
    await tester.pumpAndSettle();
    expect(tester.binding.transientCallbackCount, 0);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(scene(true));
    await tester.pump();
    expect(tester.binding.transientCallbackCount, 0);
    await tester.tap(find.text('试一轮专注挑战'));
    expect(presses, 1);
  });

  test('warm white and indigo text pairs meet normal text contrast', () {
    final theme = buildAppTheme();
    final scheme = theme.colorScheme;
    expect(scheme.primary, const Color(0xff5455d6));
    expect(theme.scaffoldBackgroundColor, const Color(0xfff9f8f5));
    for (final (lighter, darker) in [
      (scheme.surface, scheme.onSurface),
      (scheme.surface, scheme.onSurfaceVariant),
      (scheme.onPrimary, scheme.primary),
      (scheme.surface, scheme.primary),
      (scheme.primaryContainer, scheme.onPrimaryContainer),
      (scheme.secondaryContainer, scheme.onSecondaryContainer),
    ]) {
      expect(
          (lighter.computeLuminance() + .05) /
              (darker.computeLuminance() + .05),
          greaterThanOrEqualTo(4.5));
    }
  });
}
