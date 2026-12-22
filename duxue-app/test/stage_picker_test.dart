import 'dart:convert';
import 'package:duxue_app/features/artifact/interactive_stage.dart';
import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const html = '<p data-duxue-node-id="node-2">角度</p>';
const picked = {
  'type': 'mathstage:selected',
  'selector': '#node-2',
  'tag': 'p',
  'anchorId': 'node-2',
  'anchorKind': 'text',
  'blockId': '',
  'textExcerpt': '角度',
  'htmlExcerpt': html,
};

void main() {
  testWidgets('长课件点选后看得到结果，无定位只能提问，可重选和取消', (tester) async {
    await tester.binding.setSurfaceSize(const Size(360, 540));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    late ValueChanged<String> receive;
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: Scaffold(
                body: SingleChildScrollView(
                    child: InteractiveStage(
      html: html,
      id: 'a',
      version: 1,
      threadId: 't',
      surface: (_, event) {
        receive = event;
        return const SizedBox();
      },
      onPickedAsk: (_, __, ___) async {},
      onPickedRevision: (_, __) async => fail('不能改整份课件'),
    ))))));
    receive(jsonEncode({'type': 'mathstage:size', 'height': 900}));
    await tester.pump();
    await tester.tap(find.text('点选提问'));
    await tester.pumpAndSettle();
    void select(Map fields) {
      final host = tester.widget<MathStageHost>(find.byType(MathStageHost));
      receive(
          jsonEncode({'token': host.picker!.testToken, 'selection': fields}));
    }

    select({...picked, 'selector': 'h1', 'anchorId': '', 'blockId': 'whole'});
    await tester.pumpAndSettle();
    expect(find.text('已选：角度').hitTestable(), findsOneWidget);
    expect(find.text('仅追问').hitTestable(), findsOneWidget);
    expect(find.textContaining('锚点'), findsNothing);
    expect(find.textContaining('只能提问'), findsOneWidget);
    expect(find.text('修订选中区块'), findsNothing);
    await tester.tap(find.text('重新点选'));
    await tester.pumpAndSettle();
    expect(find.text('取消点选').hitTestable(), findsOneWidget);
    select(picked);
    await tester.pumpAndSettle();
    expect(find.text('修订选中区块').hitTestable(), findsOneWidget);
    await tester.tap(find.byTooltip('移除选中区块'));
    await tester.pumpAndSettle();
    expect(find.text('点选提问').hitTestable(), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('点选仅接收本次授权的合法字段，取消、重选、跨版本或移除后旧选区失效', (tester) async {
    await tester.binding.setSurfaceSize(const Size(420, 960));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    late ValueChanged<String> receive;
    final asks = <Map<String, dynamic>>[];
    final edits = <(String, String)>[];
    Widget view(int version, {String thread = 't', String id = 'a'}) =>
        ProviderScope(
            child: MaterialApp(
                home: Scaffold(
                    body: SingleChildScrollView(
          child: InteractiveStage(
            html: html,
            id: id,
            version: version,
            threadId: thread,
            surface: (_, event) {
              receive = event;
              return const SizedBox();
            },
            onPickedAsk: (thread, question, active) async {
              expect(question, contains('原内容：角度\n要求：为什么'));
              expect(question, isNot(contains('data-duxue')));
              asks.add(active);
            },
            onPickedRevision: (anchor, text) async => edits.add((anchor, text)),
          ),
        ))));
    Future<String> arm() async {
      await tester.tap(find.text('点选提问'));
      await tester.pump();
      return tester
          .widget<MathStageHost>(find.byType(MathStageHost))
          .picker!
          .testToken;
    }

    String message(String token, Map fields) =>
        jsonEncode({'token': token, 'selection': fields});

    await tester.pumpWidget(view(1));
    final old = await arm();
    await tester.tap(find.text('取消点选'));
    await tester.pump();
    final token = await arm();
    receive(message(old, picked));
    receive(jsonEncode(picked));
    receive(' ' * 3073 + message(token, picked));
    for (final invalid in [
      {'tag': 1},
      {'anchorKind': 'bad'},
      {'anchorId': ' '},
      {'selector': '#other'},
      {'anchorId': 'ghost', 'selector': '#ghost'},
      {'extra': ''},
      {'htmlExcerpt': 'x' * 601},
      {'textExcerpt': 'x' * 161},
    ]) {
      receive(message(token, {...picked, ...invalid}));
    }
    await tester.pump();
    expect(find.text('取消点选'), findsOneWidget);
    receive(message(token, picked));
    await tester.pump();
    await tester.enterText(find.byType(TextField), '换颜色');
    final staleSubmit = tester
        .widget<OutlinedButton>(find.widgetWithText(OutlinedButton, '修订选中区块'))
        .onPressed!;
    final staleEvent = receive;
    await tester.pumpWidget(view(2));
    staleSubmit();
    staleEvent(message(token, picked));
    await tester.pump();
    expect(edits, isEmpty);
    expect(find.text('修订选中区块'), findsNothing);
    final noAnchor = await arm();
    receive(message(noAnchor,
        {...picked, 'selector': 'p', 'anchorId': '', 'blockId': 'blk-3'}));
    await tester.pump();
    expect(find.text('修订选中区块'), findsNothing);
    await tester.enterText(find.byType(TextField), '为什么');
    await tester.tap(find.text('仅追问'));
    await tester.pump();
    expect(asks.single, {
      'artifact_id': 'a',
      'artifact_type': 'interactive_courseware',
      'base_version_no': 2
    });
    expect(edits, isEmpty);
    for (final action in ['仅追问', '修订选中区块', '移除选中区块']) {
      final current = await arm();
      receive(message(current, picked));
      await tester.pump();
      if (action == '移除选中区块') {
        await tester.tap(find.byTooltip(action));
      } else {
        await tester.enterText(
            find.byType(TextField), action == '仅追问' ? '为什么' : '换颜色');
        await tester.tap(find.text(action));
      }
      await tester.pump();
      receive(message(current, picked));
      await tester.pump();
      expect(find.text('修订选中区块'), findsNothing);
    }
    expect(asks.last['target_anchor_id'], 'node-2');
    expect(asks.last.containsKey('expected_state_revision'), isFalse);
    expect(edits, [('node-2', '换颜色')]);
    for (final next in [
      view(2, thread: 'other'),
      view(2, thread: 'other', id: 'b')
    ]) {
      final current = await arm();
      receive(message(current, picked));
      await tester.pump();
      await tester.pumpWidget(next);
      expect(find.text('修订选中区块'), findsNothing);
    }
    await tester.pumpWidget(const SizedBox());
  });
}
