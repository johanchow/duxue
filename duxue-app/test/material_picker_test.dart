import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/material_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Materials extends ApiClient {
  _Materials()
      : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  @override
  Future<Map<String, dynamic>> listSavedCourseware(
          [String? cursor, String? type]) async =>
      {
        'items': [
          {'artifact_id': 'a', 'title': '月相'}
        ],
      };
  @override
  Future<Map<String, dynamic>> materialOptions(String id,
      [int? version]) async {
    final ref = {'ref_id': id, 'ref_type': 'artifact', 'version': version ?? 3};
    return {
      'title': '月相',
      'version': version ?? 3,
      'versions': [2, 3],
      'ref': ref,
      'parts': [
        {
          'ref': {...ref, 'anchor_id': 'block-1:p2'},
          'preview': '第二段'
        }
      ],
      'images': [],
      if (id == 'derived')
        'sources': [
          {
            'ref_id': 'a',
            'ref_type': 'artifact',
            'version': 2,
            'anchor_id': 'block-1:p2'
          }
        ],
    };
  }
}

void main() {
  testWidgets('派生作品回看来源固定到旧版本', (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MaterialSources(
      api: _Materials(),
      id: 'derived',
      version: 1,
    ))));
    await tester.tap(find.byTooltip('查看来源'));
    await tester.pumpAndSettle();
    expect(find.text('月相 · v2'), findsOneWidget);
    expect(find.text('第二段'), findsOneWidget);
  });

  testWidgets('选择旧版本片段并移除', (tester) async {
    final api = _Materials();
    List<MaterialSelection> selected = [];
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: StatefulBuilder(
      builder: (_, update) => MaterialBar(
          api: api,
          value: selected,
          onChanged: (items) => update(() => selected = items)),
    ))));
    for (final label in ['引用材料', '月相', 'v3', 'v2', '第二段']) {
      await tester.tap(find.text(label).last);
      await tester.pumpAndSettle();
    }
    expect(selected.single.ref, {
      'ref_id': 'a',
      'ref_type': 'artifact',
      'version': 2,
      'anchor_id': 'block-1:p2'
    });
    await tester.tap(find.byIcon(Icons.cancel));
    await tester.pumpAndSettle();
    expect(selected, isEmpty);
  });
}
