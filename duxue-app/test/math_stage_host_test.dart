import 'dart:convert';
import 'dart:io';
import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('app forwards stage lifecycle events and excludes the web picker',
      (tester) async {
    final contract = jsonDecode(
        File('../contracts/render/contract.json').readAsStringSync());
    final wire = List<String>.from(contract['mathstage_bridge_events']);
    late ValueChanged<String> event;
    const surface = Key('stage-surface');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MathStageHost(
      html: '<p/>',
      surface: (_, receive) {
        event = receive;
        return const SizedBox(key: surface);
      },
    ))));
    const lifecycleEvents = [
      'mathstage:ready',
      'mathstage:size',
      'mathstage:heartbeat',
      'mathstage:error',
    ];
    const webPickerEvent = 'mathstage:selected';
    expect(wire, unorderedEquals([...lifecycleEvents, webPickerEvent]));
    final document = stageDocument('<p/>');
    for (final type in lifecycleEvents) {
      expect(document, contains("'$type'"));
    }
    expect(document, isNot(contains("'$webPickerEvent'")));
    event(jsonEncode({'type': 'mathstage:size', 'height': 365}));
    await tester.pump();
    expect(tester.getSize(find.byKey(surface)).height, 365);
    event(jsonEncode({'type': 'mathstage:error'}));
    await tester.pump();
    expect(find.text('互动舞台运行异常'), findsOneWidget);
  });

  testWidgets('startup, background, heartbeat timeout and stale reload events',
      (tester) async {
    late ValueChanged<String> event;
    await tester.pumpWidget(MaterialApp(
        home: MathStageHost(
            html: '<p/>',
            surface: (_, callback) {
              event = callback;
              return const SizedBox();
            })));
    await tester.pump(const Duration(seconds: 10));
    expect(find.text('互动舞台启动超时'), findsOneWidget);
    final stale = event;
    await tester.tap(find.text('重新加载互动舞台'));
    await tester.pump();
    stale('{"type":"mathstage:error"}');
    event('{"type":"mathstage:ready"}');
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump(const Duration(seconds: 20));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(seconds: 6));
    event('{"type":"mathstage:heartbeat"}');
    await tester.pump(const Duration(seconds: 6));
    expect(find.text('互动舞台失去响应'), findsNothing);
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('互动舞台失去响应'), findsOneWidget);
  });
}
