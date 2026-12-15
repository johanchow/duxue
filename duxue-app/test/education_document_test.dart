import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/education_document.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Documents extends ApiClient {
  _Documents()
      : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  final doc = <String, dynamic>{
    'title': '作业批改诊断',
    'state_revision': 1,
    'blocks': [
      {
        'kind': 'grading_item',
        'page': 2,
        'label': '1',
        'stem': '读图填空',
        'status': 'needs_manual_review',
        'student_answer': '',
        'explanation': '图片遮挡'
      }
    ],
  };
  @override
  Future<Map<String, dynamic>> educationDocument(String id) async => doc;
  @override
  Future<Map<String, dynamic>> changeEducationDocument(
      String id, Map<String, dynamic> body) async {
    expect(body['action'], 'save');
    expect(body['expected_revision'], 1);
    return {...doc, 'saved': true, 'state_revision': 2};
  }
}

void main() {
  testWidgets('局部修订显示选区，取消后退出片段引用', (tester) async {
    final api = _Documents();
    api.doc.addAll({
      'version': 1,
      'revision_anchors': ['opening', 'discussion'],
      'blocks': [
        {'kind': 'markdown', 'text': '访谈开场'},
        {'kind': 'markdown', 'text': '讨论提示'}
      ]
    });
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: EducationDocumentPage(id: 'mixed'))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('只改第 2 段'));
    await tester.pumpAndSettle();
    expect(find.text('引用材料'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '只改第 2 段'), findsOneWidget);
    tester.widget<InputChip>(find.byType(InputChip)).onDeleted!();
    await tester.pumpAndSettle();
    expect(find.text('引用材料'), findsNothing);
  });


  testWidgets('未知块后继续显示 Markdown 公式、部分正确与零分', (tester) async {
    final api = _Documents();
    api.doc['blocks'] = [
      {'kind': 'future_kind'},
      {'kind': 'markdown', 'heading': '试题说明', 'text': r'公式 $x^2$'},
      {
        'kind': 'grading_item',
        'status': 'partial',
        'label': '2',
        'stem': '第二题',
        'score_earned': 0,
        'score_possible': 2,
        'reference_answers': {'a': '参考值'}
      },
    ];
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: EducationDocumentPage(id: 'mixed'))));
    await tester.pumpAndSettle();
    expect(find.text('当前版本暂不支持此内容'), findsOneWidget);
    expect(find.text('试题说明'), findsOneWidget);
    expect(find.text('部分正确'), findsOneWidget);
    expect(find.text('得分：0 / 2'), findsOneWidget);
    expect(find.text('参考值'), findsNothing);
    await tester.tap(find.text('参考答案'));
    await tester.pumpAndSettle();
    expect(find.text('参考值'), findsOneWidget);
  });

  testWidgets('批改保留所在页、题号与人工复核原因，可以独立保存', (tester) async {
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(_Documents())],
        child: const MaterialApp(home: EducationDocumentPage(id: 'document'))));
    await tester.pumpAndSettle();
    expect(find.text('第 2 页 · 第 1 项'), findsOneWidget);
    expect(find.text('待人工复核'), findsOneWidget);
    expect(find.text('图片遮挡'), findsOneWidget);
    await tester.tap(find.text('保存到我的资源库'));
    await tester.pumpAndSettle();
    expect(find.text('已保存'), findsOneWidget);
  });

  testWidgets('仅批改错题与部分正确题展示制作讲解课件/生成巩固题，变式题与答对题不展示',
      (tester) async {
    final api = _Documents();
    api.doc['blocks'] = [
      {
        'kind': 'variant_question',
        'label': '1',
        'stem': '讲义变式题',
        'status': 'verified',
      },
      {
        'kind': 'grading_item',
        'label': '2',
        'stem': '答对的题',
        'status': 'correct',
      },
      {
        'kind': 'grading_item',
        'label': '3',
        'stem': '做错的题',
        'status': 'incorrect',
      },
      {
        'kind': 'grading_item',
        'label': '4',
        'stem': '半对的题',
        'status': 'partial',
      },
    ];
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: const MaterialApp(home: EducationDocumentPage(id: 'filter'))));
    await tester.pumpAndSettle();

    expect(find.text('制作讲解课件'), findsNWidgets(2));
    expect(find.text('生成巩固题'), findsNWidgets(2));
  });
}
