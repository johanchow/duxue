import 'dart:async';

import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/guardian_courseware/library_controller.dart';
import 'package:flutter_test/flutter_test.dart';

class _LibraryApi extends ApiClient {
  _LibraryApi()
      : super(baseUrl: 'http://localhost', tokens: const TokenStorage());

  final requests = <(String?, String?, String?)>[];
  final replies = <Completer<Map<String, dynamic>>>[];

  @override
  Future<Map<String, dynamic>> listSavedCourseware(
      [String? cursor, String? type, String? q]) {
    requests.add((cursor, type, q));
    replies.add(Completer());
    return replies.last.future;
  }
}

void main() {
  testWidgets('刷新和重试保留筛选条件，旧失败不覆盖新结果', (tester) async {
    final api = _LibraryApi();
    final library = LibraryController(() => api);
    addTearDown(library.dispose);
    library.search(' 课 ');
    library.search(' 课件 ');
    library.selectType('interactive_courseware');
    await tester.pump(const Duration(milliseconds: 400));
    const params = (null, 'interactive_courseware', '课件');
    expect(api.requests.single, params);
    api.replies.first.completeError(Exception());
    await tester.pump();
    expect(library.error, isNotNull);
    final retry = library.load();
    api.replies.last.complete({
      'items': [
        {'title': '课件1'}
      ],
      'next_cursor': 'a'
    });
    await retry;
    final more = library.load(more: true);
    await library.load(more: true);
    final refresh = library.load();
    expect(api.requests,
        [params, params, ('a', 'interactive_courseware', '课件'), params]);
    api.replies.last.complete({
      'items': [
        {'title': '课件2'}
      ]
    });
    await refresh;
    api.replies[2].completeError(Exception());
    await more;
    expect(library.rows.single['title'], '课件2');
    expect(library.error, isNull);
    expect(library.next, isNull);
    expect(library.busy, isFalse);
  });
}
