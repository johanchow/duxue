import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:duxue_app/core/api/models/artifact_block.dart';
import 'package:duxue_app/core/api/models/artifact_delivery.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/speech_playback.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/artifact/controllers/document_audio.dart';
import 'package:duxue_app/features/education_document.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

final samples =
    jsonDecode(File('../contracts/render/contract.json').readAsStringSync())[
        'block_samples'];
final audio = ArtifactBlock.parse(samples['audio']) as AudioBlock;
final bytes = Uint8List.fromList([73, 68, 51]);

class _Tokens extends TokenStorage {
  @override
  Future<String?> get access async => 'test-access';
}

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'https://server.example.org', tokens: _Tokens());
  final requests = <DeliveryRequest>[];
  final loads = <String>[];
  bool denied = false;
  @override
  Future<Map<String, dynamic>> educationDocument(String id) async => {
        'version': 3,
        'title': '原文',
        'blocks': [
          samples['audio'],
          {'kind': 'audio_asset', 'data_url': 'data:audio/mpeg;base64,SUQz'},
          samples['stage'],
          samples['missing_stage'],
          {'kind': 'audio_asset'}
        ]
      };
  @override
  Future<DeliveryView> delivery(DeliveryRequest request) async {
    requests.add(request);
    throw StateError('Access denied');
  }

  @override
  Future<Uint8List> artifactAudio(
      AudioSource source, CancelToken cancel) async {
    loads.add(source.url);
    if (denied) throw StateError('Access denied');
    return bytes;
  }
}

class _Player extends Fake implements SpeechPlayback {
  final events = StreamController<void>.broadcast();
  final played = <Uint8List>[];
  int stops = 0;
  bool disposed = false;
  @override
  Stream<void> get onComplete => events.stream;
  @override
  Future<void> playMp3(Uint8List data) async {
    played.add(data);
  }

  @override
  Future<void> stop() async {
    stops++;
  }

  @override
  Future<void> dispose() async {
    disposed = true;
    await events.close();
  }
}

class _Files extends AudioFiles {
  final output = <String, Uint8List>{};
  @override
  Future<bool> save(Uint8List data, String name) async {
    output['save/$name'] = data;
    return true;
  }

  @override
  Future<void> share(Uint8List data, String name, Rect origin) async {
    output['share/$name'] = data;
  }
}

void main() {
  test('音频去掉 Web 代理前缀，沿用登录授权，禁止跟随重定向', () async {
    final api =
        ApiClient(baseUrl: 'https://server.example.org', tokens: _Tokens());
    final requests = <RequestOptions>[];
    api.dio.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
      requests.add(options);
      handler.resolve(Response<List<int>>(
          requestOptions: options,
          data: bytes,
          statusCode: 200,
          headers: Headers.fromMap({
            'content-type': ['audio/mpeg']
          })));
    }));
    expect(await api.artifactAudio(audio.source!, CancelToken()), bytes);
    expect(
        await api.artifactAudio(
            AudioSource.parse('data:audio/mpeg;base64,SUQz', '')!,
            CancelToken()),
        bytes);
    final request = requests.single;
    expect(request.uri.toString(),
        'https://server.example.org${audio.source!.url.substring(4)}');
    expect(request.headers['Authorization'], 'Bearer test-access');
    expect(request.followRedirects, isFalse);
  });

  testWidgets('按需播放互斥，保存和分享真实 MP3，舞台失败返回原文', (tester) async {
    final api = _Api();
    final player = _Player();
    final files = _Files();
    await tester.pumpWidget(ProviderScope(
        overrides: [
          apiProvider.overrideWithValue(api),
          audioPlayerFactory.overrideWithValue(() => player),
          audioFilesProvider.overrideWithValue(files),
        ],
        child: MaterialApp(
            home: EducationDocumentPage(id: audio.source!.artifactId!))));
    await tester.pumpAndSettle();
    expect(api.loads, isEmpty);
    expect(api.requests, isEmpty);
    expect(find.text('音频暂不可用'), findsOneWidget);
    expect(find.text('关联的互动舞台暂不可用'), findsOneWidget);
    Future<void> tap(String label) async {
      await tester.tap(find.text(label).first);
      await tester.pumpAndSettle();
    }

    await tap('播放');
    expect(api.loads.single, audio.source!.url);
    expect(player.played.single, bytes);
    await tap('播放');
    expect(player.stops, 1);
    expect(find.text('停止'), findsOneWidget);
    player.events.add(null);
    await tester.pumpAndSettle();
    expect(find.text('停止'), findsNothing);
    await tap('保存 MP3');
    expect(files.output['save/节奏跟读.mp3'], bytes);
    await tap('分享音频');
    expect(files.output['share/节奏跟读.mp3'], bytes);
    api.denied = true;
    await tap('播放');
    expect(find.text('音频暂不可用，请检查权限或重试'), findsOneWidget);
    await tap('打开互动演示 · v2');
    expect(api.requests.single.id, samples['stage']['artifact_id']);
    expect(api.requests.single.version, 2);
    expect(api.requests.single.mode, 'prepare');
    expect(find.textContaining('版本或权限'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('原文'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    expect(player.disposed, isTrue);
  });
}
