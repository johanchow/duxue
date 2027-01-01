import 'dart:convert';
import 'dart:io';
import 'package:duxue_app/core/api/models/artifact_delivery.dart';
import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('study requires an explicitly requested verified student stage', () {
    const request = DeliveryRequest('a', 1,
        mode: 'study', audience: 'student', stage: true);
    final response = {
      'artifact_id': 'a',
      'version': 1,
      'mode': 'study',
      'audience': 'student',
      'policy': 'delivery-1',
      'title': 'Test',
      'delivery_grade': 'ready',
      'stage': {'html': '<svg/>'}
    };
    expect(request.params['stage'], 'study');
    expect(request.parse(response).html, '<svg/>');
    expect(() => request.parse({...response, 'delivery_grade': 'blocked'}),
        throwsFormatException);
    expect(
        () => const DeliveryRequest('a', 1, mode: 'study', audience: 'student')
            .parse(response),
        throwsFormatException);
  });

  testWidgets(
      'private snapshot is single-use, bounded and tied to a live frame',
      (tester) async {
    final spec = jsonDecode(File('../contracts/render/contract.json')
        .readAsStringSync())['mathstage_state'];
    expect(stageDocument('<svg/>'), contains(spec['request']));
    late ValueChanged<String> event;
    late String token;
    final reader = StageReader(request: (key) async {
      token = key;
    });
    Widget view(String html) => MaterialApp(
        home: MathStageHost(
            html: html,
            reader: reader,
            surface: (_, receive) {
              event = receive;
              return const SizedBox();
            }));
    await tester.pumpWidget(view('v1'));
    void respond(String key, Object value) => event(jsonEncode({
          'type': 'snapshot',
          'token': key,
          'parameters': {'tilt': value}
        }));
    final first = reader.read();
    final old = token;
    final second = reader.read();
    respond(old, 15);
    respond(token, 0);
    expect(await first, isNull);
    expect(await second, {
      'parameters': {'tilt': 0}
    });
    final current = reader.read();
    event(jsonEncode({
      'type': 'snapshot',
      'token': token,
      'parameters': {},
      'observations': {'slope': null, 'n': 362}
    }));
    expect(await current, {
      'parameters': {},
      'observations': {'slope': null, 'n': 362}
    });
    final step = reader.read();
    event(jsonEncode({
      'type': 'snapshot', 'token': token, 'view': 'walkthrough',
      'subquestionId': 'q1', 'currentStep': 0, 'progress': 0.25,
      'parameters': {}, 'text': '未经授权',
    }));
    expect(await step, {'view':'walkthrough','subquestion_id':'q1',
        'current_step':0,'progress':0.25,'parameters':{}});
    final invalid = reader.read();
    event(jsonEncode({'type':'snapshot','token':token,
      'currentStep':1,'parameters':{'x':1}}));
    expect(await invalid,isNull);
    final bad = reader.read();
    respond(token, '15');
    expect(await bad, isNull);
    final stale = reader.read();
    await tester.pumpWidget(view('v2'));
    respond(token, 5);
    expect(await stale, isNull);
    final timeout = reader.read();
    await tester.pump(const Duration(milliseconds: 350));
    expect(await timeout, isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('app forwards lifecycle events and gates picker by source and token',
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
      'mathstage:interaction',
      'mathstage:error',
    ];
    const webPickerEvent = 'mathstage:selected';
    expect(wire, unorderedEquals([...lifecycleEvents, webPickerEvent]));
    final document = stageDocument('<p/>');
    for (final type in lifecycleEvents) {
      expect(document, contains("'$type'"));
    }
    expect(document, contains("'$webPickerEvent'"));
    expect(document, contains('e.source!==frame.contentWindow'));
    expect(document, contains("e.origin!=='null'"));
    expect(document, contains("type:'mathstage:picker',enabled:!!token"));
    expect(document, contains('if(!pickerToken'));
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
