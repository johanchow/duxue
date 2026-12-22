import 'package:dio/dio.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/guardian_courseware/library_page.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('标题搜索防抖，分页和类型切换保留查询，清空后不传 q', (tester) async {
    final api =
        ApiClient(baseUrl: 'http://localhost', tokens: const TokenStorage());
    final calls = <RequestOptions>[];
    final pending = <RequestInterceptorHandler>[];
    api.dio.interceptors
      ..clear()
      ..add(InterceptorsWrapper(onRequest: (options, handler) {
        calls.add(options);
        pending.add(handler);
      }));

    void reply(int index, String? title, {String? next}) {
      pending[index].resolve(Response(requestOptions: calls[index], data: {
        'items': [
          if (title != null)
            {
              'artifact_id': '$index',
              'artifact_type': 'lesson_pack',
              'title': title
            }
        ],
        'next_cursor': next,
      }));
    }

    await tester.pumpWidget(ProviderScope(
      overrides: [apiProvider.overrideWithValue(api)],
      child: const MaterialApp(home: CoursewareLibraryPage()),
    ));
    await tester.pump(Duration.zero);
    expect(calls.single.path, '/v1/artifacts');
    expect(calls.single.queryParameters, isEmpty);
    reply(0, '原始资源', next: 'old');
    await tester.pumpAndSettle();
    await tester.tap(find.text('加载更多'));
    await tester.pump(Duration.zero);
    expect(calls.last.queryParameters, {'cursor': 'old'});
    final field = find.byType(TextField);
    await tester.enterText(field, '月');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.enterText(field, ' 月相%_ ');
    reply(1, '迟到的追加页', next: 'stale');
    await tester.pump(const Duration(milliseconds: 299));
    expect(calls, hasLength(2));
    expect(find.text('迟到的追加页'), findsNothing);
    expect(find.text('加载更多'), findsNothing);
    await tester.pump(const Duration(milliseconds: 1));
    expect(calls.last.uri.queryParameters, {'q': '月相%_'});
    await tester.tap(find.text('备课包'));
    await tester.pump(Duration.zero);
    const filters = {'q': '月相%_', 'artifact_type': 'lesson_pack'};
    expect(calls.last.queryParameters, filters);
    reply(3, '月相%_讲义', next: 'filtered');
    await tester.pumpAndSettle();
    reply(2, '迟到的全类型结果');
    await tester.pumpAndSettle();
    expect(find.text('迟到的全类型结果'), findsNothing);
    await tester.tap(find.text('加载更多'));
    await tester.pump(Duration.zero);
    expect(calls.last.queryParameters, {...filters, 'cursor': 'filtered'});
    reply(4, '月相%_复习');
    await tester.pumpAndSettle();
    expect(find.text('月相%_讲义'), findsOneWidget);
    expect(find.text('月相%_复习'), findsOneWidget);
    await tester.enterText(field, '不匹配');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byTooltip('清空搜索'));
    await tester.pump(Duration.zero);
    expect(calls.last.queryParameters, {'artifact_type': 'lesson_pack'});
    pending[5].reject(DioException(requestOptions: calls[5]));
    await tester.pump(Duration.zero);
    expect(find.text('读取失败，请重试'), findsNothing);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    reply(6, '恢复列表');
    await tester.pumpAndSettle();
    expect(find.text('恢复列表'), findsOneWidget);
    await tester.enterText(field, '退出前输入');
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 1));
    expect(calls, hasLength(7));
  });
}
