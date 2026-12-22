import 'package:dio/dio.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/guardian_courseware/guardian_courseware_page.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Fixture {
  final api =
      ApiClient(baseUrl: 'http://localhost', tokens: const TokenStorage());
  final posts = <RequestOptions>[];
  int active = 2, state = 7;
  int? accepted;
  bool conflict = false;
  String grade = 'fallback_only';

  _Fixture() {
    api.dio.interceptors
      ..clear()
      ..add(InterceptorsWrapper(onRequest: (request, handler) {
        if (request.method == 'POST') {
          posts.add(request);
          if (request.path.endsWith('/revisions') || conflict) {
            if (conflict) {
              active++;
              state++;
            }
            handler.reject(DioException.badResponse(
                statusCode: 409,
                requestOptions: request,
                response: Response(requestOptions: request, statusCode: 409)));
            return;
          }
          accepted = active;
          state++;
        }
        handler.resolve(Response(
            requestOptions: request,
            data: request.path.endsWith('/status')
                ? {'stage': 'ready'}
                : {
                    'courseware_id': 'cw',
                    'active_version': active,
                    'accepted_version': accepted,
                    'state_revision': state,
                    'status': 'ready',
                    'history_controls': {'can_undo': true},
                    'current_version': {
                      'version_no':
                          request.queryParameters['version'] ?? active,
                      'verification_status': 'low_confidence',
                      'delivery_grade': grade,
                      'review_notes': ['补充推导过程', '核对图例'],
                      'review_warnings': ['review_unavailable'],
                      'fallback_summary': '保留的静态讲解',
                    },
                  }));
      }));
  }

  Future<void> open(WidgetTester tester, {int? version}) async {
    await tester.pumpWidget(ProviderScope(
        overrides: [apiProvider.overrideWithValue(api)],
        child: MaterialApp(
            home: GuardianCoursewarePage(
                initialCoursewareId: 'cw',
                initialVersion: version,
                promptText: ''))));
    await tester.pumpAndSettle();
  }
}

void main() {
  testWidgets('静态降级仅主动修复，传递意见和基线；失败保留原文与输入', (tester) async {
    final f = _Fixture();
    await f.open(tester);
    expect(find.text('静态降级草稿'), findsOneWidget);
    expect(find.text('自动审校暂不可用'), findsOneWidget);
    expect(find.text('审校意见：补充推导过程'), findsOneWidget);
    expect(find.text('原样重试'), findsNothing);
    expect(f.posts, isEmpty);
    await tester.enterText(find.byType(TextField), '另一个编辑要求');
    await tester.tap(find.text('按提示继续修复'));
    await tester.pumpAndSettle();
    final post = f.posts.single;
    expect(post.path, '/guardian/courseware/cw/revisions');
    expect(post.data['base_version_no'], 2);
    expect(post.data['expected_state_revision'], 7);
    expect(post.data['allow_unverified_override'], false);
    expect(post.data['instruction'], contains('补充推导过程；核对图例'));
    expect(find.text('另一个编辑要求'), findsOneWidget);
    expect(find.text('提交修订失败，请稍后重试。'), findsOneWidget);
    expect(find.textContaining('保留的静态讲解', findRichText: true), findsOneWidget);
  });

  testWidgets('接受使用服务端版本，重开保留人工确认与草稿标记', (tester) async {
    final f = _Fixture()..grade = 'draft_needs_review';
    await f.open(tester);
    await tester.tap(find.text('接受修改'));
    await tester.pumpAndSettle();
    final post = f.posts.single;
    expect(post.path, '/guardian/courseware/cw/accept');
    expect(post.data['command_id'], isNotEmpty);
    expect(post.data['expected_state_revision'], 7);
    expect(find.textContaining('v2 已人工确认'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await f.open(tester, version: 2);
    expect(find.textContaining('v2 已人工确认'), findsOneWidget);
    expect(find.text('草稿 · 待核对'), findsOneWidget);
    expect(find.text('接受修改'), findsNothing);
    expect(f.posts, hasLength(1));
  });

  testWidgets('过期接受不自动重试，刷新到新版本；历史版本只读', (tester) async {
    final f = _Fixture()..conflict = true;
    await f.open(tester);
    await tester.tap(find.text('接受修改'));
    await tester.pumpAndSettle();
    expect(find.text('深度课件 · v3'), findsOneWidget);
    expect(find.textContaining('已人工确认'), findsNothing);
    expect(find.textContaining('未能确认 v2'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await f.open(tester, version: 2);
    expect(find.text('静态降级草稿'), findsOneWidget);
    expect(find.text('接受修改'), findsNothing);
    expect(find.text('按提示继续修复'), findsNothing);
    expect(f.posts, hasLength(1));
  });
}
