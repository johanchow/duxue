import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:duxue_app/core/api/models/artifact_delivery.dart';
import 'package:duxue_app/core/api/models/courseware_problem.dart';
import 'package:duxue_app/features/artifact/courseware_problem_card.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/artifact/delivery_page.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  final calls = <DeliveryRequest>[];
  final delayed = Completer<DeliveryView>();
  String digest = 'a' * 64;
  bool available = false;
  bool hasStatic = true;
  int photos = 0;
  @override
  Future<List<String>> savedCoursewarePhotos(String id) async {
    photos++;
    throw StateError('expired');
  }

  @override
  Future<DeliveryView> delivery(DeliveryRequest request) async {
    calls.add(request);
    if (request.interactive) {
      return request.parse({
        'artifact_id': request.id,
        'version': request.version,
        'policy': 'delivery-1',
        'mode': request.mode,
        'audience': request.audience,
        'delivery_grade': 'ready',
        'title': '互动演示',
        'stage': {'id': digest, 'html': '<svg/>'},
        'blocks': [],
        if (request.previewStage) 'candidates': [],
      });
    }
    if (request.mode == 'study') return delayed.future;
    if (request.mode == 'print') throw StateError('forbidden');
    return DeliveryView(
        'Review',
        hasStatic
            ? const [
                DeliveryBlock('aaaaaaaaaaaaaaaaaaaaaaaa',
                    text: 'PublicInterview'),
                DeliveryBlock('bbbbbbbbbbbbbbbbbbbbbbbb', text: 'PrivateMixed')
              ]
            : const [],
        [],
        [],
        stageAvailable: available);
  }
}

void main() {
  test('互动批准不能跨受众、混用静态片段或发送无效摘要', () {
    for (final request in [
      const DeliveryRequest('a', 2, previewStage: true, audience: 'student'),
      const DeliveryRequest('a', 2, previewStage: true, approved: ['x']),
      const DeliveryRequest('a', 2, stage: true),
      DeliveryRequest('a', 2,
          mode: 'present', audience: 'student', stageId: 'x' * 64),
      DeliveryRequest('a', 2,
          mode: 'present', audience: 'student', stageId: 'a' * 64, reveal: 1),
    ]) {
      expect(() => request.params, throwsFormatException);
    }
  });

  final problem = CoursewareProblem.fromView('a', {
    'courseware_id': 'a',
    'current_version': {'version_no': 2},
    'problem_source': {
      'stem_text': '原始条件',
      'photo_count': 1,
      'subquestions': [
        {'label': '第一问', 'goal': '求面积'}
      ]
    },
    'verification_summary': {'stem_text': '旧题干', 'summary_answer': '私密答案'}
  })!;

  Future<void> tap(WidgetTester tester, String label) async {
    await tester.ensureVisible(find.text(label));
    await tester.pumpAndSettle();
    await tester.tap(find.text(label));
    await tester.pumpAndSettle();
  }

  testWidgets('纯互动版本不引导勾选或切换不存在的静态片段', (tester) async {
    final api = _Api()
      ..available = true
      ..hasStatic = false;
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: DeliveryPage(id: 'a', version: 2))));
    await tester.pumpAndSettle();
    expect(find.textContaining('仅勾选'), findsNothing);
    await tap(tester, '复核互动演示');
    expect(find.text('改用静态片段'), findsNothing);
    expect(find.text('返回复核'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('整份复核与静态互斥，授课使用复核摘要，失效必须重新复核', (tester) async {
    final api = _Api()..available = true;
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: MaterialApp(
            home: DeliveryPage(id: 'a', version: 2, problem: problem))));
    await tester.pumpAndSettle();
    await tap(tester, 'PublicInterview');
    await tap(tester, '复核互动演示');
    expect(api.calls.last.params,
        {'audience': 'teacher', 'mode': 'prepare', 'stage': 'preview'});
    expect(find.text('开始授课'), findsNothing);
    await tap(tester, '批准整份互动演示');
    expect(api.calls.last.mode, 'prepare');
    await tap(tester, '改用静态片段');
    expect(
        tester
            .widget<CheckboxListTile>(find.byType(CheckboxListTile).first)
            .value,
        isFalse);
    await tap(tester, '复核互动演示');
    await tap(tester, '批准整份互动演示');
    await tap(tester, '开始授课');
    expect(api.calls.last.params,
        {'audience': 'student', 'mode': 'present', 'stage': api.digest});
    expect(api.photos, 0);
    await tester.tap(find.byTooltip('查看原题'));
    await tester.pumpAndSettle();
    expect(find.byType(CoursewareProblemCard), findsOneWidget);
    expect(problem.stem, '原始条件');
    expect(problem.questions, ['第一问 求面积']);
    expect(find.textContaining('原题图片暂不可用'), findsOneWidget);
    api.digest = 'b' * 64;
    await tester.pump(const Duration(seconds: 30));
    await tester.pumpAndSettle();
    expect(find.byType(CoursewareProblemCard), findsNothing);
    await tap(tester, '互动内容已变化或不可用，请重新复核');
    expect(api.calls.last.params, {'audience': 'teacher', 'mode': 'prepare'});
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('仅显式授权可复核，切换版本清除批准，Ward 只走 study', (tester) async {
    final api = _Api();
    Future<void> show(int version, {bool study = false}) async {
      await tester.pumpWidget(ProviderScope(
          overrides: [apiProvider.overrideWithValue(api)],
          child: MaterialApp(
              home: DeliveryPage(
                  id: 'a',
                  version: version,
                  problem: problem,
                  study: study,
                  stage: study))));
      await tester.pumpAndSettle();
    }

    await show(1);
    expect(find.byTooltip('查看原题'), findsNothing);
    expect(find.text('复核互动演示'), findsNothing);
    api.available = true;
    await show(2);
    await tap(tester, '复核互动演示');
    await tap(tester, '批准整份互动演示');
    await show(3);
    expect(api.calls.last.params, {'audience': 'teacher', 'mode': 'prepare'});
    expect(find.text('已批准整份互动演示'), findsNothing);
    await show(2, study: true);
    expect(api.calls.last.params,
        {'audience': 'student', 'mode': 'study', 'stage': 'study'});
    expect(find.byTooltip('查看原题'), findsNothing);
    expect(find.text('批准整份互动演示'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
  test('projection rejects other versions, unsafe media and editor data', () {
    const request = DeliveryRequest('a', 2, mode: 'study', audience: 'student');
    final sample = jsonDecode(
        File('../contracts/render/delivery-example.json').readAsStringSync());
    final data = <String, dynamic>{
      'artifact_id': 'a',
      'version': 2,
      'policy': 'delivery-1',
      'mode': 'study',
      'audience': 'student',
      'title': '学习材料',
      'delivery_grade': 'ready',
      'allowed_actions': [],
      'warnings': [],
      'blocks': [
        {'kind': 'text', 'text': 'PublicInterview'}
      ]
    };
    expect(request.parse(data).items.single.text, 'PublicInterview');
    for (final bad in [
      {'version': 3},
      {'audience': 'teacher'},
      {'mode': 'prepare'},
      {'candidates': []},
      {'blocks': sample['blocks']},
      {
        'blocks': [
          {'kind': 'image_asset', 'data_url': 'https://invalid.example/Private'}
        ]
      }
    ]) {
      expect(() => request.parse({...data, ...bad}), throwsFormatException);
    }
  });
  testWidgets('switch discards late responses and denial never restores review',
      (tester) async {
    final api = _Api();
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: DeliveryPage(id: 'a', version: 2))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('PublicInterview'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('自学预览'));
    await tester.pump();
    expect(api.calls.last.params['approved'], 'aaaaaaaaaaaaaaaaaaaaaaaa');
    expect(find.text('PrivateMixed'), findsNothing);
    await tester.tap(find.text('返回复核'));
    await tester.pumpAndSettle();
    api.delayed.complete(const DeliveryView('Stale', [], [], []));
    await tester.pump();
    expect(find.text('Stale'), findsNothing);
    await tester.tap(find.text('PublicInterview'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('学生打印预览'));
    await tester.pumpAndSettle();
    expect(find.text('PrivateMixed'), findsNothing);
    expect(find.textContaining('无法核对'), findsOneWidget);
    expect(api.calls.last.path, '/v1/artifacts/a/versions/2/delivery');
    await tester.pumpWidget(const SizedBox());
  });
}
