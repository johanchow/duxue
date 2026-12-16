import 'dart:async';
import 'package:dio/dio.dart';
import 'package:duxue_app/core/api/models/artifact_block.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/artifact/controllers/artifact_controller.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  final events = StreamController<String>();
  int loads = 0;
  String status = 'queued';
  CancelToken? cancellation;

  @override
  Future<Map<String, dynamic>> educationDocument(String id) async {
    loads++;
    return {
      'version': 1,
      'media_status': status,
      'blocks': [
        {
          'kind': 'illustration',
          'caption': '示意图',
          if (status == 'ready') 'data_url': 'data:image/png;base64,AQID'
        }
      ]
    };
  }

  @override
  Stream<String> artifactMedia(String id, CancelToken cancellation) {
    this.cancellation = cancellation;
    return events.stream;
  }
}

void main() {
  test('local edit pins the version and changes retry identity with selection',
      () async {
    final api = _LocalApi();
    final c = ArtifactController(api, ArtifactKey('work', null));
    await c.load();
    c.selectBlock(0);
    for (var i = 0; i < 2; i++) {
      expect(await c.change('revise', '改写'), isFalse);
    }
    expect(api.commands[0], api.commands[1]);
    c.selectBlock(1);
    expect(
        await c.change('revise', '改写', sources: [
          {'ref_id': 'other'}
        ]),
        isTrue);
    expect(api.commands.last['command_id'],
        isNot(api.commands.first['command_id']));
    expect(api.commands.last['target'], {
      'ref_type': 'artifact',
      'ref_id': 'work',
      'version': 2,
      'anchor_id': 'b'
    });
    expect(api.commands.last['material_refs'], [
      {'ref_id': 'other'}
    ]);
    expect(c.selectedIndex, isNull);
    c.dispose();
    await api.events.stream.listen(null).cancel();
    await api.events.close();
  });

  test('terminal media event refreshes once and preserves the decoded picture',
      () async {
    final api = _Api();
    final controller = ArtifactController(api, ArtifactKey('work', null));
    await controller.load();
    api.events.add('running');
    await Future<void>.delayed(Duration.zero);
    expect(controller.progressMessage, '正在生成插画');
    api.status = 'ready';
    api.events.add('ready');
    await Future<void>.delayed(Duration.zero);
    expect(api.loads, 2);
    final block = controller.doc!.blocks.single as PictureBlock;
    final image = await controller.picture(block);
    expect(image, [1, 2, 3]);
    expect(identical(image, await controller.picture(block)), isTrue);
    expect(api.cancellation!.isCancelled, isTrue);
    controller.dispose();
    await api.events.close();
  });

  test('media disconnect polls at 1500ms and disposal cancels the timer',
      () async {
    final api = _Api();
    final controller = ArtifactController(api, ArtifactKey('work', null));
    await controller.load();
    api.events.addError(StateError('offline'));
    await Future<void>.delayed(Duration.zero);
    expect(controller.poll?.isActive, isTrue);
    api.status = 'ready';
    await Future<void>.delayed(const Duration(milliseconds: 1600));
    expect(api.loads, 2);
    controller.schedulePoll();
    controller.dispose();
    expect(controller.poll?.isActive, isFalse);
    await api.events.close();
  });
}

class _LocalApi extends _Api {
  final commands = <Map<String, dynamic>>[];
  @override
  Future<Map<String, dynamic>> educationDocument(String id) async => {
        'version': 2,
        'state_revision': 3,
        'revision_anchors': ['a', 'b'],
        'blocks': [
          {'kind': 'markdown', 'text': '开场'},
          {'kind': 'markdown', 'text': '讨论'}
        ]
      };

  @override
  Future<Map<String, dynamic>> changeEducationDocument(
      String id, Map<String, dynamic> body) async {
    commands.add(body);
    if (commands.length <= 2) throw StateError('timeout');
    return {...await educationDocument(id), 'version': 3, 'state_revision': 4};
  }
}
