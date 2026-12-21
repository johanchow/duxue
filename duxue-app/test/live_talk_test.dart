import 'package:flutter/material.dart';
import 'package:duxue_app/features/live_talk_page.dart';
import 'package:duxue_app/features/live_talk_room.dart';
import 'package:duxue_app/core/live_talk.dart';
import 'package:flutter_test/flutter_test.dart';

class _Preview extends Fake implements LiveTalkApi {
  @override
  Future<Map<String, dynamic>> prepare(String goal, bool review,
      {int minutes = 15,
      String background = "",
      bool includeContext = false}) async {
    expect(goal, '听我演讲');
    expect(review, false);
    return {'status': 'ready', 'preview': '先听完再点评', 'voice_available': false};
  }
}

class _Rounds extends Fake implements LiveTalkApi {
  @override
  Future<List<Map<String, dynamic>>> reports() async => [
        {
          'session_id': 'one',
          'title': '对谈复盘 · 演讲',
          'feedback': '论据充分',
          'saved': false
        }
      ];

  @override
  Future<void> saveReport(String id) async {
    expect(id, 'one');
  }

  @override
  Future<Map<String, dynamic>> prepare(String goal, bool review,
          {int minutes = 15,
          String background = '',
          bool includeContext = false}) async =>
      {
        'status': 'clarify',
        'preview': '想让我扮演谁？',
        'revision': 0,
        'session_id': 'one'
      };
  @override
  Future<Map<String, dynamic>> answer(
      String id, int revision, String text) async {
    expect([id, revision, text], ['one', 0, '反方']);
    return {
      'status': 'ready',
      'preview': '我扮演反方',
      'revision': 1,
      'session_id': id,
      'voice_available': true
    };
  }
}

void main() {
  testWidgets('meeting keeps controls in view and moves board below on phones',
      (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    for (final size in [
      const Size(1200, 800),
      const Size(390, 844),
      const Size(360, 325),
      const Size(800, 360)
    ]) {
      await tester.binding.setSurfaceSize(size);
      await tester.pumpWidget(MaterialApp(
          home: LiveTalkRoom(
              connected: true,
              agentTalking: true,
              localTalking: false,
              caption: 'Hello',
              messages: const ['我　请写下时间', 'AI　7:30'],
              error: null,
              controls: const SizedBox(height: 50, child: Text('静音')),
              composer: const TextField())));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      final avatar = tester.getCenter(find.byIcon(Icons.smart_toy_rounded));
      final input = tester.getCenter(find.byType(TextField));
      expect(find.text('正在说话'), findsOneWidget);
      if (size.width >= 720) {
        expect(input.dx, greaterThan(size.width * 2 / 3));
        expect(avatar.dx, lessThan(size.width * 2 / 3));
      } else {
        expect(input.dy, greaterThan(avatar.dy));
      }
      expect(tester.getCenter(find.text('静音')).dy, lessThan(size.height));
    }
  });

  testWidgets('open and save a report without starting another call',
      (tester) async {
    await tester.pumpWidget(MaterialApp(home: LiveTalkPage(api: _Rounds())));
    for (final text in ['本对话的复盘报告', '对谈复盘 · 演讲', '保存复盘报告']) {
      await tester.ensureVisible(find.text(text));
      await tester.tap(find.text(text));
      await tester.pumpAndSettle();
    }
    expect(find.text('论据充分'), findsOneWidget);
    expect(find.text('报告已保存'), findsOneWidget);
  });

  testWidgets('follow-up keeps the same session and requires confirmation',
      (tester) async {
    await tester.pumpWidget(MaterialApp(home: LiveTalkPage(api: _Rounds())));
    await tester.enterText(find.byType(TextField), '辩论');
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('预览安排'));
    await tester.tap(find.text('预览安排'));
    await tester.pumpAndSettle();
    expect(find.text('想让我扮演谁？'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '反方');
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('补充安排'));
    await tester.tap(find.text('补充安排'));
    await tester.pumpAndSettle();
    expect(find.text('我扮演反方'), findsOneWidget);
    expect(find.text('开始对谈'), findsOneWidget);
  });

  test('caption notes survive split packets and never join separate answers',
      () {
    final board = TalkBoard();
    String read(int id, String text, {bool end = false}) =>
        board.caption({'id': id, 'text': text, 'end': end});
    expect(read(5, '【板'), '');
    expect(read(5, '书：面试题一】请看'), '请看');
    expect(read(5, '【板书：面试题一】'), '');
    expect(read(6, '【板书：中断', end: true), '');
    expect(read(7, '另一次回答'), '另一次回答');
    expect(read(8, '【板书：${'字' * 1201}】'), '');
    expect(board.messages, ['AI　面试题一']);
    expect(read(9, '原文【示例】'), '原文【示例】');
  });

  testWidgets('preview works without RTC and editing invalidates the old plan',
      (tester) async {
    await tester.pumpWidget(MaterialApp(home: LiveTalkPage(api: _Preview())));
    await tester.enterText(find.byType(TextField), '听我演讲');
    await tester.pumpAndSettle();
    await tester.tap(find.text('预览安排'));
    await tester.pumpAndSettle();
    expect(find.text('先听完再点评'), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull);
    await tester.enterText(find.byType(TextField).first, '改成面试');
    await tester.pumpAndSettle();
    expect(find.text('先听完再点评'), findsNothing);
    expect(find.text('预览安排'), findsOneWidget);
  });

  test('both native message encodings are accepted only once', () {
    final board = TalkBoard();
    expect(board.receive('not JSON'), isFalse);
    expect(
        board.receive({'type': 'other', 'message_id': 'x', 'content': 'bad'}),
        isFalse);
    expect(
        board.receive(
            '{"type":"board_message","message_id":"x","content":"Hello"}'),
        isTrue);
    expect(
        board.receive(
            {'type': 'board_message', 'message_id': 'x', 'content': 'Hello'}),
        isFalse);
    expect(board.messages, ['AI　Hello']);
  });
}
