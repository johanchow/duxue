import 'package:dio/dio.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/features/adult_tasks.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends Fake implements ApiClient {
  @override
  final dio = Dio();
}

void main() {
  testWidgets('只在教师确认后提交提案并展示运行状态', (tester) async {
    var submitted = false;
    final api = _Api();
    api.dio.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
      if (options.method == 'POST') {
        expect(options.data['proposal'], 'signed');
        expect(options.data['command_id'], 'id');
        submitted = true;
      }
      handler.resolve(Response(requestOptions: options, statusCode: 200, data: {
        'tasks': [],
        'runs': [
          if (submitted)
            {
              'id': 'r1',
              'plan': {'instruction': '整理时评'},
              'created_at': '2026-12-25T09:00:00Z',
              'status': 'queued',
              'result': {},
            },
        ],
      }));
    }));
    await tester.pumpWidget(MaterialApp(
        home: AdultTasks(api: api, preview: const {
      'content': '请确认',
      'original': '整理时评并发群',
      'accepted': ['整理时评'],
      'excluded': [
        {'goal': '发群', 'reason': '暂不支持'}
      ],
      'proposal': 'signed',
      'command_id': 'id',
    })));
    await tester.pumpAndSettle();
    expect(find.textContaining('暂不支持'), findsOneWidget);
    expect(submitted, isFalse);
    await tester.tap(find.text('确认执行以上可用事项'));
    await tester.pumpAndSettle();
    expect(submitted, isTrue);
    expect(find.textContaining('排队中'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
