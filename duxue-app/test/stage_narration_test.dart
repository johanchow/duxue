import 'dart:async';
import 'dart:convert';
import 'package:duxue_app/features/artifact/stage_narration.dart';
import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:duxue_app/features/artifact/interactive_stage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('追问保留课件，回复到达前再次操作不会自动抢话', (tester) async {
    final reply = Completer<StageReply?>();
    late ValueChanged<String> receive;
    var reads = 0;
    await tester.binding.setSurfaceSize(const Size(480, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: Scaffold(
                body: SingleChildScrollView(
                    child: InteractiveStage(
                        html: '<svg/>',
                        id: 'a',
                        version: 1,
                        threadId: 't',
                        surface: (_, event) {
                          receive = event;
                          return const SizedBox();
                        },
                        onAsk: (thread, question, values) async {
                          expect(thread, 't');
                          expect(question, '这里为什么变大了');
                          expect(values, isNull);
                          return reply.future;
                        }))))));
    await tester.tap(find.text('打字追问'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, '这里为什么变大了');
    await tester.tap(find.text('发送'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    receive('{"type":"mathstage:interaction"}');
    reply.complete(StageReply('先看看边长', autoRead: true, read: () async {
      reads++;
    }));
    await tester.pumpAndSettle();
    expect(find.byType(MathStageHost), findsOneWidget);
    expect(find.text('先看看边长'), findsOneWidget);
    expect(reads, 0);
    await tester.tap(find.text('朗读回答'));
    await tester.pump();
    expect(reads, 1);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('讲解只读审核稿，打断丢弃旧完成事件，预测后等待，原步可恢复', (tester) async {
    final spoken = <String>[];
    final completions = <Completer<int>>[];
    const channel = MethodChannel('flutter_tts');
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'speak') {
        spoken.add(call.arguments as String);
        final pending = Completer<int>();
        completions.add(pending);
        return pending.future;
      }
      return 1;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    late ValueChanged<String> receive;
    final reader = StageReader();
    int step = 0;
    var mismatch = false;
    reader.sendControl = (key, action) async {
      if (action['op'] == 'gotoStep') step = action['currentStep'];
      receive(jsonEncode({
        'type': 'control',
        'token': key,
        'parameters': {},
        'view': 'walkthrough',
        'subquestionId': mismatch ? 'q2' : 'q1',
        'currentStep': step,
        'text': '禁止朗读沙箱提供的文字'
      }));
    };
    final key = GlobalKey<StageNarrationState>();
    reader.onInteraction = () => key.currentState!.pause();
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Column(children: [
      StageNarration(
          key: key,
          reader: reader,
          beforePlay: () async {},
          plan: const {
            'questions': {
              'q1': [
                {'text': '观察起点'},
                {'text': '预测一下', 'wait': true},
                {'text': '观察终点'}
              ]
            }
          }),
      Expanded(
          child: MathStageHost(
              html: '<svg/>',
              reader: reader,
              surface: (_, event) {
                receive = event;
                return const SizedBox();
              })),
    ]))));
    await tester.tap(find.text('AI 给我讲'));
    await tester.pump();
    expect(spoken, ['观察起点']);
    receive('{"type":"mathstage:interaction"}');
    completions.first.complete(1);
    await tester.pump();
    expect(step, 0);
    step = 2;
    await tester.tap(find.text('回原步重讲'));
    await tester.pump();
    expect(step, 0);
    completions.last.complete(1);
    await tester.pump();
    expect(spoken, ['观察起点', '观察起点', '预测一下']);
    completions.last.complete(1);
    await tester.pump();
    expect(step, 1);
    await tester.tap(find.text('继续下一步'));
    await tester.pump();
    expect(spoken.last, '观察终点');
    completions.last.complete(1);
    await tester.pump();
    mismatch = true;
    await tester.tap(find.text('回原步重讲'));
    await tester.pump();
    expect(spoken.length, 4);
    expect(find.textContaining('无法朗读'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
