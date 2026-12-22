import 'package:dio/dio.dart';
import 'package:duxue_app/core/api/models/artifact_ref.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/artifact_destination.dart';
import 'package:duxue_app/features/guardian_courseware/library_page.dart';
import 'package:duxue_app/providers.dart';
import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:flutter_test/flutter_test.dart';

class _Docs extends ApiClient {
  _Docs() : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  int active = 2, watches = 0;
  bool deleted = false;
  List<Map<String, dynamic>> blocks = [];
  Map<String, dynamic> snapshot(int version) => {
        'active_version': active,
        'version': version,
        'versions': [1, 2, 3],
        'title': '资源 v$version',
        'state_revision': active,
        'can_undo': true,
        'can_redo': true,
        'media_status': active == 3 ? 'queued' : 'ready',
        'blocks': blocks,
      };
  @override
  Future<Map<String, dynamic>> educationDocument(String id) async =>
      snapshot(active);
  @override
  Future<Map<String, dynamic>> educationDocumentVersion(
          String id, int version) async =>
      snapshot(version);
  @override
  Future<Map<String, dynamic>> changeEducationDocument(
      String id, Map<String, dynamic> body) async {
    active = body['action'] == 'undo' ? 2 : 3;
    return snapshot(active);
  }

  @override
  Stream<String> artifactMedia(String id, CancelToken cancellation) {
    watches++;
    return const Stream.empty();
  }

  @override
  Future<Map<String, dynamic>> listSavedCourseware(
          [String? cursor, String? type, String? q]) async =>
      {
        'items': [
          if (!deleted)
            {
              'artifact_id': 'doc',
              'artifact_type': 'lesson_pack',
              'state_revision': 1,
              'title': null
            }
        ]
      };
  @override
  Future<void> manageDocument(
      String id, String action, int revision, String title) async {
    deleted = action == 'delete';
  }
}

void main() {
  Widget app(_Docs api, Widget child) => ProviderScope(
      overrides: [apiProvider.overrideWithValue(api)],
      child: MaterialApp(home: child));
  Widget detail(int v) => artifactDestination(
      ArtifactRole.guardian, ArtifactRef('doc', ArtifactType.lesson, v));
  testWidgets('活跃引用跟随修订撤销重做，切回历史只读', (tester) async {
    final api = _Docs();
    await tester.pumpWidget(app(api, detail(2)));
    await tester.pumpAndSettle();
    await tester.tap(find.text('轻点打字 · 按住说话提出修订要求'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '补插图');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(find.text('资源 v3'), findsOneWidget);
    expect(find.text('撤销'), findsOneWidget);
    expect(api.watches, greaterThan(0));
    await tester.tap(find.text('撤销'));
    await tester.pumpAndSettle();
    expect(find.text('资源 v2'), findsOneWidget);
    await tester.tap(find.text('重做'));
    await tester.pumpAndSettle();
    expect(find.text('资源 v3'), findsOneWidget);
    await tester.tap(find.byType(DropdownButton<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('v2').last);
    await tester.pumpAndSettle();
    expect(find.text('撤销'), findsNothing);
    expect(find.text('资源 v2'), findsOneWidget);
  });
  testWidgets('资源图保留非标准视口和 Mermaid 文本', (tester) async {
    final svg =
        '<svg viewBox="-10 -20 1200 300"><rect width="10" height="20"/><!--${'x' * 18000}--></svg>';
    final api = _Docs()
      ..blocks = [
        {'kind': 'diagram', 'format': 'svg', 'source': svg},
        {'kind': 'diagram', 'format': 'mermaid', 'source': 'flowchart LR'},
        {'kind': 'diagram', 'format': 'svg', 'source': '<invalid/>'},
      ];
    await tester.pumpWidget(app(api, detail(2)));
    await tester.pumpAndSettle();
    expect(find.byType(SvgPicture), findsOneWidget);
    expect(find.text('flowchart LR'), findsOneWidget);
    expect(find.text('结构图暂不可用'), findsOneWidget);
  });
  testWidgets('无标题的已存资源可以删除', (tester) async {
    final api = _Docs();
    await tester.pumpWidget(app(api, const CoursewareLibraryPage()));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(PopupMenuButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('删除'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('删除'));
    await tester.pumpAndSettle();
    expect(api.deleted, isTrue);
  });
  testWidgets('未知资源可以通过导航栏返回', (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Builder(
            builder: (ctx) => TextButton(
                onPressed: () => Navigator.push(
                    ctx,
                    MaterialPageRoute(
                        builder: (_) => artifactDestination(
                            ArtifactRole.guardian,
                            const ArtifactRef('x', null, null)))),
                child: const Text('打开')))));
    await tester.tap(find.text('打开'));
    await tester.pumpAndSettle();
    expect(find.byType(BackButton), findsOneWidget);
  });
  testWidgets('课件无 key 更新可离开降级态，横屏摘要可滚动', (tester) async {
    late ValueChanged<String> event;
    Widget host(String html, [String? screenshot]) => MaterialApp(
        home: Align(
            child: SizedBox(
                height: 110,
                child: MathStageHost(
                    html: html,
                    screenshot: screenshot,
                    summary: '长摘要\n' * 80,
                    surface: (_, receive) {
                      event = receive;
                      return Text(html);
                    }))));
    await tester.pumpWidget(host('第一版'));
    final stale = event;
    event('{"type":"mathstage:error"}');
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(find.byType(Image), findsNothing);
    const picture =
        'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABDQottAAAAABJRU5ErkJggg==';
    await tester.pumpWidget(host('第一版', picture));
    expect(find.byType(Image), findsOneWidget);
    await tester.pumpWidget(host('第二版'));
    stale('{"type":"mathstage:error"}');
    await tester.pump();
    expect(find.text('第二版'), findsOneWidget);
  });
  test('媒体流跳过损坏帧并使用独立的接收超时', () async {
    final api =
        ApiClient(baseUrl: 'http://localhost', tokens: const TokenStorage());
    Duration? timeout;
    api.dio.interceptors.clear();
    api.dio.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
      timeout = options.receiveTimeout;
      handler.resolve(Response(
          requestOptions: options,
          data: ResponseBody.fromString(
              ': ping\n\ndata: invalid\n\ndata:{"status":"running"}\n\ndata: {"status":"ready"}\n\n',
              200)));
    }));
    expect(await api.artifactMedia('id', CancelToken()).toList(),
        ['running', 'ready']);
    expect(timeout, Duration.zero);
  });
}
