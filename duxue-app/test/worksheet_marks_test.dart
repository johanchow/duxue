import 'dart:ui' as ui;
import 'package:duxue_app/features/chat_image_viewer.dart';
import 'package:duxue_app/core/api/models/artifact_block.dart';
import 'package:duxue_app/shared/renderers/worksheet_marks.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('adult marks preserve page and badge but invalid points are hidden', () {
    final q = ArtifactBlock.parse({
      'kind': 'grading_item',
      'page': 2,
      'badge_no': 1,
      'mark_anchor': [2, .1],
    }) as QuestionBlock;
    expect(q.page, 2);
    expect(q.badgeNo, 1);
    expect(WorksheetMark.point(q.markAnchor), isNull);
  });

  testWidgets('student pins use image dimensions and are passive',
      (tester) async {
    final mark = WorksheetMark.student({
      'number': 7,
      'status': 'incorrect',
      'hint': '再检查一次',
      'mark_anchor': [.75, .25],
      'badge_no': 1,
    });
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: WorksheetImage(
      image: const SizedBox(width: 400, height: 200),
      marks: [mark],
    ))));
    final pin = find.text('✗1');
    expect(tester.getCenter(pin), const Offset(300, 50));
    expect(
        find.descendant(
            of: find.byType(WorksheetImage),
            matching: find.byType(GestureDetector)),
        findsNothing);
  });

  for (final portrait in [true, false]) {
    testWidgets('full screen pins use painted image bounds, portrait=$portrait',
        (tester) async {
      final bytes = await tester.runAsync(() async {
        final image = await createTestImage(
            width: portrait ? 300 : 1200,
            height: portrait ? 1200 : 300,
            cache: false);
        final data = await image.toByteData(format: ui.ImageByteFormat.png);
        image.dispose();
        return data!.buffer.asUint8List();
      });
      await tester.pumpWidget(MaterialApp(
          home: ChatImageViewer(
        imageCount: 1,
        initialIndex: 0,
        loadImage: (_) async => bytes!,
        marks: (_) => const [
          WorksheetMark('incorrect', '第 1 题', '', [.75, .25], 1)
        ],
      )));
      await tester.pump();
      await tester.runAsync(() async {
        await precacheImage(
            MemoryImage(bytes!), tester.element(find.byType(ChatImageViewer)));
      });
      await tester.pumpAndSettle();
      // Default viewport 800x600. Portrait paints 150x600, landscape 800x200.
      expect(tester.getCenter(find.text('✗1')),
          portrait ? const Offset(437.5, 150) : const Offset(600, 250));
    });
  }
}
