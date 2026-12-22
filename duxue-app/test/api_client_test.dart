import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

class _MemoryTokens extends TokenStorage {
  _MemoryTokens(
      {required this.accessToken,
      required this.refreshToken,
      required this.ward});

  String? accessToken;
  String? refreshToken;
  String? ward;
  var cleared = false;

  @override
  Future<String?> get access async => accessToken;

  @override
  Future<String?> get refresh async => refreshToken;

  @override
  Future<String?> get wardId async => ward;

  @override
  Future<void> saveWard(String access, String refresh, String wardId) async {
    accessToken = access;
    refreshToken = refresh;
    ward = wardId;
  }

  @override
  Future<void> save(String access, String? refresh) async {
    accessToken = access;
    refreshToken = refresh;
    ward = null;
  }

  @override
  Future<void> clear() async {
    cleared = true;
    accessToken = null;
    refreshToken = null;
    ward = null;
  }
}

void main() {
  for (final mode in ['ward', 'student_guide', 'guardian_explain']) {
    test('$mode receives progress before the checked result arrives', () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(server.close);
      final read = Completer<void>();
      final isWard = mode == 'ward';
      final stage = mode == 'guardian_explain' ? 'read' : 'draft';
      const refs = [{'ref_type':'artifact', 'ref_id':'work', 'version':2, 'anchor_id':'p2'}];
      server.listen((request) async {
        final payload = jsonDecode(await utf8.decoder.bind(request).join());
        expect(payload['material_refs'], refs);
        expect(request.uri.path,
            '/v1/agent/turns');
        expect(request.headers.value('accept'), 'text/event-stream');
        request.response.headers.contentType =
            ContentType('text', 'event-stream', charset: 'utf-8');
        request.response.bufferOutput = false;
        request.response.write('data: {"type":"stage","value":"$stage"}\n\n');
        await request.response.flush();
        await read.future.timeout(const Duration(seconds: 5));
        request.response.write(
            'data: {"type":"result","value":{"content":"校验后的回复"}}\n\n');
        await request.response.close();
      });
      final api = ApiClient(
        baseUrl: 'http://${server.address.address}:${server.port}',
        tokens: _MemoryTokens(
          accessToken: mode,
          refreshToken: null,
          ward: isWard ? 'ward' : null,
        ),
      );
      void onStage(String value) {
        expect(value, stage);
        read.complete();
      }

      final result = isWard
          ? await api.companionTurn(
              content: '请解答',
              materialRefs: refs,
              threadId: null,
              expectedThreadVersion: null,
              onStage: onStage,
            )
          : await api.guardianExperienceTurn(
              content: '请解答',
              materialRefs: refs,
              mode: mode,
              onStage: onStage,
            );
      expect(result['content'], '校验后的回复');
    });
  }

  test('点选追问只传只读上下文，定向修订传锚点和版本锁', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(server.close);
    final calls = <String, dynamic>{};
    server.listen((request) async {
      calls[request.uri.path] = jsonDecode(await utf8.decoder.bind(request).join());
      request.response.headers.contentType = ContentType.json;
      request.response.write('{"content":"ok"}');
      await request.response.close();
    });
    final api = ApiClient(baseUrl: 'http://127.0.0.1:${server.port}',
        tokens: _MemoryTokens(accessToken: 'adult', refreshToken: null, ward: null));
    const active = {'artifact_id':'a', 'artifact_type':'interactive_courseware',
      'base_version_no':2, 'target_anchor_id':'node-2'};
    await api.guardianExperienceTurn(content: '解释', threadId: 't',
        activeArtifact: active, mode: 'guardian_explain');
    await api.requestMentorCoursewareRevision(coursewareId: 'a', commandId: 'c',
        instruction: '改颜色', baseVersionNo: 2, expectedStateRevision: 9,
        targetStepId: 'node-2');
    expect(calls['/v1/agent/turns']['active_artifact'], active);
    expect(calls['/guardian/courseware/a/revisions'], {
      'command_id':'c', 'instruction':'改颜色', 'base_version_no':2,
      'expected_state_revision':9, 'target_step_id':'node-2',
      'allow_unverified_override':false,
    });
  });

  test('断流后用同一线程和命令读取最终结果', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(server.close);
    final paths = <String>[];
    server.listen((req) async {
      await req.drain<void>();
      paths.add(req.uri.path);
      if (req.method == 'POST') {
        req.response.headers.contentType = ContentType('text', 'event-stream');
        req.response.write('data: {"type":"stage","value":"read"}\n\n');
      } else {
        req.response.headers.contentType = ContentType.json;
        req.response.write('{"content":"已保存"}');
      }
      await req.response.close();
    });
    final api = ApiClient(baseUrl: 'http://127.0.0.1:${server.port}',
        tokens: _MemoryTokens(accessToken: 'adult', refreshToken: null, ward: null));
    final reply = await api.guardianExperienceTurn(content: '解释', threadId: 't1',
        commandId: 'c1', onStage: (_) {});
    expect(reply['content'], '已保存');
    expect(paths, ['/v1/agent/turns', '/v1/agent/threads/t1/results/c1']);
  });

  test('guardian email code, registration and login use code without password',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(server.close);
    final calls = <(String, Map<String, dynamic>)>[];
    server.listen((request) async {
      final payload = jsonDecode(await utf8.decoder.bind(request).join())
          as Map<String, dynamic>;
      calls.add((request.uri.path, payload));
      request.response.headers.contentType = ContentType.json;
      if (request.uri.path == '/auth/email-code/send') {
        request.response.statusCode = HttpStatus.accepted;
        request.response.write('{}');
      } else {
        request.response.write(jsonEncode({
          'access_token': 'guardian-access',
          'refresh_token': 'guardian-refresh',
          'token_type': 'bearer',
        }));
      }
      await request.response.close();
    });
    final tokens =
        _MemoryTokens(accessToken: null, refreshToken: null, ward: null);
    final api = ApiClient(
      baseUrl: 'http://${server.address.address}:${server.port}',
      tokens: tokens,
    );

    await api.sendVerificationCode('parent@example.com', 'test-proof');
    await api.register('Parent', 'parent@example.com', '123456');
    await api.login('parent@example.com', '654321');

    expect(calls.map((call) => call.$1).toList(),
        ['/auth/email-code/send', '/auth/register', '/auth/login']);
    expect(calls[0].$2, {
      'email': 'parent@example.com',
      'captcha_scene': 'app',
      'captcha_token': 'test-proof',
    });
    expect(calls[1].$2,
        {'name': 'Parent', 'email': 'parent@example.com', 'code': '123456'});
    expect(calls[2].$2, {'email': 'parent@example.com', 'code': '654321'});
    await api.sendVerificationCode('13800138000', 'sms-proof');
    await api.register('Parent', '13800138000', '123456');
    await api.login('13800138000', '654321');
    expect(calls[3].$1, '/auth/sms-code/send');
    expect(calls[3].$2, {
      'phone': '13800138000',
      'captcha_scene': 'app',
      'captcha_token': 'sms-proof',
    });
    expect(calls[4].$2, {'name': 'Parent', 'phone': '13800138000', 'code': '123456'});
    expect(calls[5].$2, {'phone': '13800138000', 'code': '654321'});
    expect(tokens.accessToken, 'guardian-access');
    expect(tokens.refreshToken, 'guardian-refresh');
  });

  test('a role-rejected retry does not clear a successfully refreshed session',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(server.close);
    final tokens = _MemoryTokens(
      accessToken: 'old-access',
      refreshToken: 'ward-refresh',
      ward: 'ward-1',
    );
    var refreshCalls = 0;
    server.listen((request) async {
      request.response.headers.contentType = ContentType.json;
      if (request.uri.path == '/ward-auth/refresh') {
        refreshCalls++;
        request.response.statusCode = HttpStatus.ok;
        request.response.write(jsonEncode({
          'access_token': 'new-access',
          'refresh_token': 'new-refresh',
          'token_type': 'bearer',
        }));
      } else {
        // This endpoint is guardian-only.  The renewed Ward token is valid,
        // but is still not authorized to call it.
        expect(request.headers.value(HttpHeaders.authorizationHeader),
            anyOf('Bearer old-access', 'Bearer new-access'));
        request.response.statusCode = HttpStatus.unauthorized;
        request.response.write('{}');
      }
      await request.response.close();
    });

    final client = ApiClient(
      baseUrl: 'http://${server.address.address}:${server.port}',
      tokens: tokens,
    );

    await expectLater(client.devices('ward-1'), throwsA(isA<Object>()));

    expect(refreshCalls, 1);
    expect(tokens.cleared, isFalse);
    expect(tokens.accessToken, 'new-access');
    expect(tokens.refreshToken, 'new-refresh');
    expect(tokens.ward, 'ward-1');
  });
}
