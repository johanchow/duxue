import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:duxue_app/core/api/models/artifact_delivery.dart';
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
  @override
  Future<DeliveryView> delivery(DeliveryRequest request) async {
    calls.add(request);
    if (request.mode == 'study') return delayed.future;
    if (request.mode == 'print') throw StateError('forbidden');
    return const DeliveryView('Review', [
      DeliveryBlock('aaaaaaaaaaaaaaaaaaaaaaaa', text: 'PublicInterview'),
      DeliveryBlock('bbbbbbbbbbbbbbbbbbbbbbbb', text: 'PrivateMixed')
    ], [], []);
  }
}

void main() {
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
