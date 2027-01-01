import 'api/models/artifact_delivery.dart';
import 'api/models/artifact_block.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'models.dart';
import 'api/models/edu_artifact_view.dart';
import 'token_storage.dart';
import 'sse_parser.dart';
import 'telemetry.dart';
import 'conversation_latency.dart';

class ApiClient {
  ApiClient({
    required String baseUrl,
    required this.tokens,
    AppTelemetry? telemetry,
    this.onSessionExpired,
    this.acceptLanguage,
  }) : telemetry = telemetry ??
            AppTelemetry(
              config: const TelemetryConfig(
                  enabled: false, relayUrl: '', sampleRate: 0),
              accessToken: () async => null,
            ) {
    dio = Dio(_options(baseUrl));
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          final token = await tokens.access;
          if (token != null) options.headers['Authorization'] = 'Bearer $token';
          final lang = acceptLanguage?.call();
          if (lang != null && lang.isNotEmpty) {
            options.headers.putIfAbsent('Accept-Language', () => lang);
          }
          final span = this.telemetry.startSpan('app.http', attributes: {
            'route': AppTelemetry.routeTemplate(options.path),
            'method': options.method,
          });
          options.extra['telemetry_span'] = span;
          final traceparent = span.traceparent;
          final turn = options.extra['conversation_turn'] as ConversationTurn?;
          if (turn != null) options.headers['X-Duxue-Turn-Id'] = turn.id;
          if (traceparent != null) {
            options.headers['traceparent'] = traceparent;
            turn?.traceId = span.traceId;
          }
          handler.next(options);
        },
        onResponse: (response, handler) {
          final turn = response.requestOptions.extra['conversation_turn'] as ConversationTurn?;
          final traceId = response.headers.value('x-duxue-trace-id');
          if (turn != null && traceId != null) turn.traceId = traceId;
          final span = response.requestOptions.extra['telemetry_span'];
          if (span is TelemetrySpan) {
            span.finish(attributes: {
              'result': 'success',
              'status_class': '${(response.statusCode ?? 0) ~/ 100}xx',
            });
          }
          handler.next(response);
        },
        onError: _handleError,
      ),
    );
  }
  late final Dio dio;
  final TokenStorage tokens;
  final AppTelemetry telemetry;
  final Future<void> Function()? onSessionExpired;
  final String Function()? acceptLanguage;
  Completer<String>? _refreshing;

  static BaseOptions _options(String baseUrl) => BaseOptions(
        baseUrl: baseUrl,
        connectTimeout: const Duration(seconds: 10),
        sendTimeout: const Duration(seconds: 15),
        receiveTimeout: const Duration(seconds: 20),
      );

  Future<void> _handleError(
    DioException error,
    ErrorInterceptorHandler handler,
  ) async {
    final span = error.requestOptions.extra['telemetry_span'];
    if (span is TelemetrySpan) {
      span.finish(attributes: {
        'result': 'error',
        'status_class': error.response == null
            ? 'network'
            : '${error.response!.statusCode! ~/ 100}xx',
        'error_kind': error.type.name,
      });
    }
    if (error.response?.statusCode != 401 ||
        _isRefreshEndpoint(error.requestOptions.path) ||
        error.requestOptions.extra['retried'] == true) {
      return handler.next(error);
    }
    late final String token;
    try {
      token = await _refreshOnce();
    } catch (refreshError) {
      // Only an invalid/expired refresh credential ends the local session.
      // Transient network/timeout errors keep the local credentials intact.
      if (isCredentialInvalidError(refreshError)) {
        await _expireSession();
      }
      handler.next(error);
      return;
    }
    final request = error.requestOptions;
    request.headers['Authorization'] = 'Bearer $token';
    request.extra['retried'] = true;
    try {
      handler.resolve(await dio.fetch(request));
    } catch (retryError) {
      // The refresh worked. Keep the renewed credentials even if this
      // particular resource remains forbidden to the current role.
      handler.next(retryError is DioException ? retryError : error);
    }
  }

  static bool isCredentialInvalidError(Object error) {
    if (error is DioException) {
      final status = error.response?.statusCode;
      return status == 401 || status == 403;
    }
    return error is StateError;
  }

  static bool _isRefreshEndpoint(String path) =>
      path == '/auth/refresh' || path == '/ward-auth/refresh';

  Future<void> _expireSession() async {
    await tokens.clear();
    await onSessionExpired?.call();
  }

  /// Refresh unconditionally at app restoration, so a revoked Ward device
  /// session is detected before role-specific requests begin.
  Future<void> restoreSession() => _refreshOnce();

  /// WebSocket upgrades do not traverse Dio's 401 interceptor. Refresh just
  /// before recording when the locally held access JWT is nearly expired.
  Future<void> ensureValidAccess() async {
    final access = await tokens.access;
    if (access == null) throw StateError('登录已过期，请重新绑定');
    if (!_expiresWithin(access, const Duration(minutes: 1))) return;
    try {
      await _refreshOnce();
    } catch (error) {
      if (isCredentialInvalidError(error)) {
        await _expireSession();
      }
      rethrow;
    }
  }

  static bool _expiresWithin(String jwt, Duration duration) {
    try {
      final parts = jwt.split('.');
      if (parts.length != 3) return true;
      final payload = jsonDecode(utf8.decode(base64Url.decode(
        base64Url.normalize(parts[1]),
      ))) as Map<String, dynamic>;
      final exp = payload['exp'];
      if (exp is! num) return true;
      return DateTime.now().toUtc().add(duration).isAfter(
            DateTime.fromMillisecondsSinceEpoch(exp.toInt() * 1000,
                isUtc: true),
          );
    } catch (_) {
      return true;
    }
  }

  Future<String> _refreshOnce() async {
    if (_refreshing != null) return _refreshing!.future;
    final completer = Completer<String>();
    // Prevent unhandled async error when no concurrent waiter subscribes.
    unawaited(completer.future.then<void>((_) {}, onError: (_) {}));
    _refreshing = completer;
    try {
      final refresh = await tokens.refresh;
      if (refresh == null) throw StateError('No refresh token');
      final isWard = await tokens.wardId != null;
      final response = await Dio(_options(dio.options.baseUrl)).post(
        isWard ? '/ward-auth/refresh' : '/auth/refresh',
        data: {'refresh_token': refresh},
      );
      final access = response.data['access_token'] as String;
      final nextRefresh = response.data['refresh_token'] as String;
      final wardId = await tokens.wardId;
      if (wardId == null) {
        await tokens.save(access, nextRefresh);
      } else {
        await tokens.saveWard(access, nextRefresh, wardId);
      }
      telemetry.recordMetric('app.auth.refresh', 1,
          attributes: {'result': 'success'});
      completer.complete(access);
      return access;
    } catch (error, stack) {
      telemetry
          .recordMetric('app.auth.refresh', 1, attributes: {'result': 'error'});
      completer.completeError(error, stack);
      rethrow;
    } finally {
      _refreshing = null;
    }
  }

  Map<String, String> _contact(String value) =>
      {value.contains('@') ? 'email' : 'phone': value.trim()};

  Future<void> bindContact(String value, String code) async {
    await dio.post('/auth/contact/bind', data: {..._contact(value), 'code': code});
  }

  Future<void> sendVerificationCode(String account, String captchaToken) async {
    await dio.post(
      account.contains('@') ? '/auth/email-code/send' : '/auth/sms-code/send',
      data: {
        ..._contact(account),
        'captcha_scene': 'app',
        'captcha_token': captchaToken,
      },
    );
  }

  Future<void> login(String email, String code) async {
    final response = await dio.post(
      '/auth/login',
      data: {..._contact(email), 'code': code},
    );
    await tokens.save(
      response.data['access_token'],
      response.data['refresh_token'],
    );
  }

  Future<void> register(String name, String email, String code) async {
    final response = await dio.post(
      '/auth/register',
      data: {'name': name, ..._contact(email), 'code': code},
    );
    await tokens.save(
      response.data['access_token'],
      response.data['refresh_token'],
    );
  }

  Future<List<Ward>> wards() async => ((await dio.get('/wards')).data as List)
      .map((item) => Ward.fromJson(item))
      .toList();
  Future<Ward> createWard(String name, String gradeStage) async =>
      Ward.fromJson(
        (await dio.post('/wards',
                data: {'display_name': name, 'grade_stage': gradeStage}))
            .data,
      );
  Future<void> editWard(String id, String name, String grade) async {
    await dio.patch('/wards/$id',
        data: {'display_name': name, 'grade_stage': grade});
  }

  Future<Map<String, dynamic>> guardianMembers() async =>
      (await dio.get<Map<String, dynamic>>('/guardian-members')).data!;

  Future<void> inviteGuardian(String wardId, String email) async {
    await dio.post('/wards/$wardId/guardian-invites', data: _contact(email));
  }

  Future<void> acceptGuardianInvite(String id) async {
    await dio.post('/guardian-invites/$id/accept');
  }

  Future<void> cancelGuardianInvite(String wardId, String id) async {
    await dio.delete('/wards/$wardId/guardian-invites/$id');
  }

  Future<void> removeGuardian(String wardId, String id) async {
    await dio.delete('/wards/$wardId/guardian-members/$id');
  }

  Future<Ward> updateWard(String wardId, {String? analysisProfileId}) async =>
      Ward.fromJson(
        (await dio.patch(
          '/wards/$wardId',
          data: {'analysis_profile_id': analysisProfileId},
        ))
            .data,
      );
  Future<Map<String, dynamic>> invite(String wardId) async =>
      Map<String, dynamic>.from(
        (await dio.post('/wards/$wardId/devices/invite')).data,
      );
  Future<List<Device>> devices(String wardId) async =>
      ((await dio.get('/wards/$wardId/devices')).data as List)
          .map((item) => Device.fromJson(item))
          .toList();
  Future<List<Map<String, dynamic>>> tutoringEvidence(
          String wardId, DateTime day) async =>
      ((await dio.get('/wards/$wardId/tutoring-evidence',
                  queryParameters: {'date': _day(day)}))
              .data['items'] as List)
          .map((item) => Map<String, dynamic>.from(item as Map))
          .toList();
  Future<Map<String, dynamic>> tutoringEvidenceDetail(
          String wardId, DateTime day, String problemId) async =>
      Map<String, dynamic>.from((await dio.get(
              '/wards/$wardId/tutoring-evidence/$problemId',
              queryParameters: {'date': _day(day)}))
          .data as Map);
  Future<Uint8List> tutoringEvidenceImage(String wardId, DateTime day,
      String problemId, String messageId, int index) async {
    final response = await dio.get<List<int>>(
        '/wards/$wardId/tutoring-evidence/$problemId/messages/$messageId/images/$index',
        queryParameters: {'date': _day(day)},
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(response.data!);
  }

  Future<Map<String, dynamic>> feedbackPreference() async =>
      Map<String, dynamic>.from((await dio.get('/v1/agent/feedback-preference')).data as Map);

  Future<void> setFeedbackPreference(String? timing, int version) async {
    await dio.put('/v1/agent/feedback-preference',
        data: {'timing': timing, 'expected_version': version});
  }

  Future<Map<String, dynamic>> eveningReport(String wardId, DateTime day,
      {int? version}) async {
    final date =
        '${day.year}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';
    final response =
        await dio.get('/evaluation/evening-reports', queryParameters: {
      'ward_id': wardId,
      'date': date,
      if (version != null) 'version': version,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<DailyReport> report(String wardId, DateTime date) async {
    final timer = Stopwatch()..start();
    try {
      final day = date.toIso8601String().substring(0, 10);
      final report = DailyReport.fromJson(
        (await dio.get(
          '/reports/daily',
          queryParameters: {'ward_id': wardId, 'date': day},
        ))
            .data,
      );
      telemetry.recordEvent('app.report.load', attributes: {
        'result': 'success',
        'report_status': report.status,
      });
      return report;
    } catch (_) {
      telemetry.recordEvent('app.report.load', attributes: {'result': 'error'});
      rethrow;
    } finally {
      telemetry.recordMetric(
          'app.screen.load', timer.elapsedMilliseconds.toDouble(),
          attributes: {'screen': 'report'});
    }
  }

  Future<WeeklyTrend> weeklyTrend(String wardId, DateTime endDate) async =>
      WeeklyTrend.fromJson(
        (await dio.get(
          '/reports/weekly-trend',
          queryParameters: {'ward_id': wardId, 'end_date': _day(endDate)},
        ))
            .data,
      );
  Future<List<AnalysisProfile>> profiles() async =>
      ((await dio.get('/analysis-profiles')).data as List<dynamic>)
          .map(
            (item) => AnalysisProfile.fromJson(
              Map<String, dynamic>.from(item as Map),
            ),
          )
          .toList();
  Future<AnalysisProfile> profile(String id) async => AnalysisProfile.fromJson(
        Map<String, dynamic>.from(
          (await dio.get('/analysis-profiles/$id')).data as Map,
        ),
      );
  Future<AnalysisProfile> createProfile({
    required String name,
    required String prompt,
  }) async =>
      AnalysisProfile.fromJson(
        Map<String, dynamic>.from(
          (await dio.post(
            '/analysis-profiles',
            data: {'name': name, 'extra_observation_prompt': prompt},
          ))
              .data as Map,
        ),
      );
  Future<AnalysisProfile> updateProfile(
    String id, {
    required String name,
    required String prompt,
  }) async =>
      AnalysisProfile.fromJson(
        Map<String, dynamic>.from(
          (await dio.patch(
            '/analysis-profiles/$id',
            data: {'name': name, 'extra_observation_prompt': prompt},
          ))
              .data as Map,
        ),
      );
  Future<void> deleteProfile(String id) async =>
      dio.delete('/analysis-profiles/$id');
  Future<BehaviorLabel> saveLabel(
    String profileId, {
    String? labelId,
    required String name,
    required Map<String, List<String>> prototypes,
    required int priority,
    required bool isActive,
  }) async {
    final data = {
      'label_name': name,
      'field_prototypes': prototypes,
      'priority': priority,
      'is_active': isActive,
    };
    final response = labelId == null
        ? await dio.post('/analysis-profiles/$profileId/labels', data: data)
        : await dio.patch(
            '/analysis-profiles/$profileId/labels/$labelId',
            data: data,
          );
    return BehaviorLabel.fromJson(
      Map<String, dynamic>.from(response.data as Map),
    );
  }

  Future<void> deleteLabel(String profileId, String labelId) async =>
      dio.delete('/analysis-profiles/$profileId/labels/$labelId');
  Future<Map<String, dynamic>> createAssignment(
          String wardId, String title) async =>
      Map<String, dynamic>.from(
          (await dio.post('/wards/$wardId/assignments', data: {'title': title}))
              .data);
  Future<Map<String, dynamic>> wardInvite(String wardId) async =>
      Map<String, dynamic>.from(
          (await dio.post('/wards/$wardId/login-invite')).data);
  Future<String> bindWard(String code) async {
    try {
      final data = Map<String, dynamic>.from(
          (await dio.post('/ward-auth/bind', data: {'invite_code': code}))
              .data);
      await tokens.saveWard(
        data['access_token'] as String,
        data['refresh_token'] as String,
        data['ward_id'] as String,
      );
      telemetry
          .recordEvent('app.device.bind', attributes: {'result': 'success'});
      return data['ward_id'] as String;
    } catch (_) {
      telemetry.recordEvent('app.device.bind', attributes: {'result': 'error'});
      rethrow;
    }
  }

  Future<Map<String, dynamic>> wardProfile() async =>
      Map<String, dynamic>.from((await dio.get('/ward/profile')).data as Map);

  Future<Map<String, dynamic>> companionTurn({
    String? commandId,
    required String content,
    required String? threadId,
    required int? expectedThreadVersion,
    String? routeHint,
    String? tutoringIntent,
    String? learnerAction,
    String? voiceDisplayText,
    Map<String, dynamic>? structuredCommand,
    Map<String, dynamic>? stageObservation,
    List<Map<String, dynamic>> materialRefs = const [],
    List<String> attachmentKeys = const [],
    void Function(String)? onStage,
  }) => _postReplyTurn(
        '/v1/agent/turns',
        {
          if (commandId != null) 'command_id': commandId,
          'content': content,
          'thread_id': threadId,
          'expected_thread_version': expectedThreadVersion,
          if (routeHint != null) 'route_hint': routeHint,
          if (voiceDisplayText != null) 'voice_display_text': voiceDisplayText,
          if (learnerAction != null) 'learner_action': learnerAction,
          if (tutoringIntent != null) 'tutoring_intent': tutoringIntent,
          if (structuredCommand != null) 'structured_command': structuredCommand,
          if (stageObservation != null) 'stage_observation': stageObservation,
          if (materialRefs.isNotEmpty) 'material_refs': materialRefs,
          'attachment_keys': attachmentKeys,
        },
        receiveTimeout: const Duration(seconds: 210),
        onStage: onStage,
      );

  Future<Map<String, dynamic>> materialOptions(String id, [int? version]) async =>
      Map<String, dynamic>.from((await dio.get('/v1/agent/materials/$id',
        queryParameters: {if (version != null) 'version': version})).data as Map);

  Future<List<Map<String, dynamic>>> savedWorks() async {
    final works = <Map<String, dynamic>>[];
    String? cursor;
    do {
      final page = await _artifactPage(null, cursor);
      works.addAll(List<Map<String, dynamic>>.from(page['items'] as List));
      cursor = page['next_cursor'] as String?;
    } while (cursor != null);
    return works;
  }

  Future<void> renameWardArtifact(String id, String title, int revision) async {
    await dio.patch('/v1/artifacts/$id', data: {'title': title,
      'command_id': 'rename-${DateTime.now().microsecondsSinceEpoch}', 'expected_state_revision': revision});
  }

  Future<void> deleteWardArtifact(String id, int revision) async {
    await dio.delete('/v1/artifacts/$id', data: {
      'command_id': 'delete-${DateTime.now().microsecondsSinceEpoch}', 'expected_state_revision': revision});
  }

  Future<Map<String, dynamic>> wardArtifact(String id) async =>
      Map<String, dynamic>.from((await dio.get('/v1/artifacts/$id')).data);

  Future<Map<String, dynamic>> changeWardArtifact(String id, Map<String, dynamic> command) async =>
      Map<String, dynamic>.from((await dio.post('/v1/artifacts/$id/commands', data: command,
        options: Options(receiveTimeout: const Duration(seconds: 210)))).data);

  Future<ConversationPage> conversationPage({String? cursor}) async {
    final data = (await dio.get('/v1/conversations', queryParameters: {
      if (cursor != null) 'cursor': cursor,
    })).data;
    return (items: List<Map<String, dynamic>>.from(data['items'] as List), next: data['next_cursor'] as String?);
  }

  Future<List<Map<String, dynamic>>> conversations() async => (await conversationPage()).items;

  Future<Map<String, dynamic>> createConversation() async =>
      Map<String, dynamic>.from((await dio.post('/v1/conversations', data: {})).data);

  Future<Map<String, dynamic>> conversationMessages(String id) async =>
      Map<String, dynamic>.from((await dio.get('/v1/conversations/$id/messages')).data);

  Future<void> reportAnswer(String thread, String message) async {
    final receipt = await dio.post('/v1/conversations/$thread/messages/$message/report-error', data: {});
    if (receipt.data['reported'] != true) throw StateError('未收到标错回执');
  }

  Future<Uint8List> conversationImage(String thread, String message, int index) async {
    final response = await dio.get<List<int>>('/v1/conversations/$thread/messages/$message/images/$index',
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(response.data!);
  }

  Future<void> setConversationWard(String thread, String? ward) async {
    await dio.patch('/v1/conversations/$thread', data: {
      if (ward == null) 'clear_context_ward': true else 'context_ward_id': ward,
    });
  }

  Future<Map<String, dynamic>> conversationWardSummary(String thread) async =>
      Map<String, dynamic>.from((await dio.get('/v1/conversations/$thread/ward-summary')).data as Map);

  Future<void> deleteConversation(String id) async {
    await dio.delete('/v1/conversations/$id');
  }

  Future<void> renameConversation(String id, String title) async {
    await dio.patch('/v1/conversations/$id', data: {'title': title});
  }

  Future<Map<String, dynamic>> clearConversation(String id) async =>
      Map<String, dynamic>.from((await dio.post('/v1/conversations/$id/clear')).data);

  Future<Map<String, dynamic>> guardianExperienceTurn({
    required String content,
    String? stateToken,
    String? threadId,
    String? commandId,
    String? skillHint,
    String? requestedArtifact,
    Map<String, dynamic>? activeArtifact,
    Map<String, dynamic>? stageObservation,
    List<Map<String, dynamic>> materialRefs = const [],
    List<String> attachmentKeys = const [],
    String mode = 'student_guide',
    void Function(String)? onStage,
  }) => _postReplyTurn(
        '/v1/agent/turns',
        {
          'content': content,
          'state_token': stateToken,
          if (skillHint != null) 'skill_hint': skillHint,
          if (requestedArtifact != null) 'requested_artifacts': [requestedArtifact],
          if (activeArtifact != null) 'active_artifact': activeArtifact,
          if (threadId != null) 'thread_id': threadId,
          if (commandId != null) 'command_id': commandId,
          if (stageObservation != null) 'stage_observation': stageObservation,
          if (materialRefs.isNotEmpty) 'material_refs': materialRefs,
          'attachment_keys': attachmentKeys,
          'mode': mode,
        },
        receiveTimeout: const Duration(seconds: 210),
        onStage: onStage,
      );

  Future<Map<String, dynamic>> _postReplyTurn(
    String path,
    Map<String, dynamic> data, {
    required Duration receiveTimeout,
    required void Function(String)? onStage,
  }) async {
    try {
      return await _sendReplyTurn(path, data, receiveTimeout, onStage);
    } catch (error) {
      final thread = data['thread_id'];
      final command = data['command_id'];
      if (thread is! String || command is! String ||
          (error is DioException && (error.response != null || error.type == DioExceptionType.cancel))) {
        rethrow;
      }
      // A disconnected response can still have committed on the server.
      try {
        final result = await dio.get('/v1/agent/threads/$thread/results/${Uri.encodeComponent(command)}');
        return Map<String, dynamic>.from(result.data as Map);
      } on DioException {
        throw error;
      }
    }
  }

  Future<Map<String, dynamic>> _sendReplyTurn(String path,
      Map<String, dynamic> data, Duration receiveTimeout, void Function(String)? onStage) async {
    final stream = onStage != null;
    late final Response response;
    try {
      response = await dio.post(
        path,
        data: data,
        options: Options(
          extra: {'conversation_turn': ConversationTurn.current},
          headers: stream ? {'Accept': 'text/event-stream'} : null,
          responseType: stream ? ResponseType.stream : ResponseType.json,
          receiveTimeout: receiveTimeout,
        ),
      );
    } on DioException catch (error) {
      final body = error.response?.data;
      if (body is ResponseBody &&
          (error.response?.headers.value('content-type') ?? '').contains('json')) {
        final text = await body.stream.cast<List<int>>().transform(utf8.decoder).join();
        error.response?.data = jsonDecode(text);
      }
      rethrow;
    }
    if (!stream) return Map<String, dynamic>.from(response.data as Map);
    final bytes = (response.data as ResponseBody).stream.cast<List<int>>();
    final text = bytes.transform(utf8.decoder);
    if (!(response.headers.value('content-type') ?? '').contains('text/event-stream')) {
      return Map<String, dynamic>.from(jsonDecode(await text.join()) as Map);
    }
    Map<String, dynamic>? result;
    Object? streamError;
    final parser = SseParser((frame) {
      if (result != null || streamError != null) return;
      final Object? decoded;
      try {
        decoded = jsonDecode(frame.data);
      } catch (_) {
        streamError = const FormatException('Malformed SSE event payload');
        return;
      }
      if (decoded is! Map) {
        streamError = const FormatException('Malformed SSE event envelope');
        return;
      }
      switch (decoded['type']) {
        case 'stage':
          final stage = decoded['value'];
          if (stage is String) onStage(stage);
          break;
        case 'result':
          final value = decoded['value'];
          if (value is Map) {
            result = Map<String, dynamic>.from(value);
          } else {
            streamError = const FormatException('Malformed SSE result payload');
          }
          break;
        case 'error':
          final errorMap = decoded['value'] is Map ? decoded['value'] as Map : const {};
          final status = errorMap['status'] is int ? errorMap['status'] as int : 500;
          streamError = DioException.badResponse(
              statusCode: status,
              requestOptions: response.requestOptions,
              response: Response(
                  requestOptions: response.requestOptions,
                  statusCode: status,
                  data: {'detail': errorMap['detail']}));
          break;
      }
    });
    await for (final chunk in text) {
      parser.feed(chunk);
      if (streamError != null) throw streamError!;
      if (result != null) return result!;
    }
    parser.close();
    if (streamError != null) throw streamError!;
    if (result != null) return result!;
    throw const FormatException('Incomplete reply event stream');
  }

  Future<String> uploadGuardianExperienceImage(
      Uint8List bytes, String extension) async {
    final contentType = extension == 'png'
        ? 'image/png'
        : extension == 'webp'
            ? 'image/webp'
            : 'image/jpeg';
    final signed = Map<String, dynamic>.from((await dio.post(
            '/guardian/experience/attachments/upload-url',
            data: {'extension': extension, 'content_type': contentType}))
        .data as Map);
    await Dio().put(signed['upload_url'] as String,
        data: bytes,
        options: Options(
            headers: Map<String, dynamic>.from(signed['headers'] as Map)));
    return signed['oss_key'] as String;
  }

  Future<Uint8List> guardianExperienceSpeech(
      String speechRef, double rate) async {
    final response = await dio.post<List<int>>('/guardian/experience/speech',
        data: {'speech_ref': speechRef, 'rate': rate},
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(response.data ?? const []);
  }

  Future<Map<String, dynamic>> pronunciationLesson(String lessonRef) async =>
      Map<String, dynamic>.from(
          (await dio.get('/pronunciation-lessons/$lessonRef')).data as Map);

  Future<Stream<Uint8List>> companionSpeech(String id, CancelToken cancel) async {
    final response = await dio.get<ResponseBody>('/companion/messages/$id/speech',
        queryParameters: {'stream': true}, cancelToken: cancel,
        options: Options(responseType: ResponseType.stream, receiveTimeout: const Duration(seconds: 30)));
    return response.data!.stream;
  }

  Future<Uint8List> pronunciationSpeech(String lessonRef, double rate) async {
    final response = await dio.get<List<int>>(
      '/pronunciation-lessons/$lessonRef/speech',
      queryParameters: {'rate': rate},
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(response.data ?? const []);
  }

  Future<Map<String, dynamic>> companionMessages(
    String threadId, {
    int? beforeThreadVersion,
    int limit = 50,
  }) async =>
      Map<String, dynamic>.from((await dio
              .get('/companion/threads/$threadId/messages', queryParameters: {
        if (beforeThreadVersion != null)
          'before_thread_version': beforeThreadVersion,
        'limit': limit,
      }))
          .data as Map);

  Future<Map<String, dynamic>> currentCompanionMessages({
    int? beforeThreadVersion,
    int limit = 50,
  }) async =>
      Map<String, dynamic>.from((await dio
              .get('/companion/threads/current/messages', queryParameters: {
        if (beforeThreadVersion != null)
          'before_thread_version': beforeThreadVersion,
        'limit': limit,
      }))
          .data as Map);

  Future<String> uploadCompanionAttachment(
      Uint8List bytes, String extension) async {
    final contentType = extension == 'png'
        ? 'image/png'
        : extension == 'webp'
            ? 'image/webp'
            : 'image/jpeg';
    final signed = Map<String, dynamic>.from((await dio.post(
            '/companion/attachments/upload-url',
            data: {'extension': extension, 'content_type': contentType}))
        .data);
    await Dio().put(signed['upload_url'] as String,
        data: bytes,
        options: Options(
            headers: Map<String, dynamic>.from(signed['headers'] as Map)));
    return signed['oss_key'] as String;
  }

  Future<Uint8List> companionMessageImage(String messageId, int index) async {
    final response = await dio.get<List<int>>(
      '/companion/messages/$messageId/attachments/$index',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(response.data!);
  }

  Future<Map<String, dynamic>> currentSprint() async =>
      (await dio.get('/sprints/current')).data as Map<String, dynamic>;

  Future<Map<String, dynamic>> previewSprint(String content,
          {Map<String, dynamic>? previous}) async =>
      Map<String, dynamic>.from((await dio.post('/sprints/preview', data: {
        'content': content,
        if (previous != null) 'previous': previous,
      }))
          .data as Map);
  Future<Map<String, dynamic>> createSprint(Map<String, dynamic> data) async =>
      (await dio.post('/sprints', data: data)).data as Map<String, dynamic>;

  Future<Map<String, dynamic>> sprintCommand(
          String id, Map<String, dynamic> data) async =>
      (await dio.post('/sprints/$id/commands', data: data)).data
          as Map<String, dynamic>;

  Future<Map<String, dynamic>> taskCommand(String id, String action) async =>
      (await dio.post('/assignments/$id/commands', data: {'action': action}))
          .data as Map<String, dynamic>;

  Future<Map<String, dynamic>> currentStartCue() async =>
      Map<String, dynamic>.from(
          (await dio.get('/start-cues/current')).data as Map);
  Future<Map<String, dynamic>> actOnStartCue(
          String cueId, String command, int expectedVersion) async =>
      Map<String, dynamic>.from((await dio.post('/start-cues/$cueId/commands',
              data: {'command': command, 'expected_version': expectedVersion}))
          .data as Map);

  Future<Map<String, dynamic>> createMentorCourseware({
    required String commandId,
    required String promptText,
    List<String> attachmentKeys = const [],
    String? targetGradeHint,
  }) async =>
      Map<String, dynamic>.from(
        (await dio.post('/guardian/courseware', data: {
          'command_id': commandId,
          'prompt_text': promptText,
          'attachment_keys': attachmentKeys,
          if (targetGradeHint != null) 'target_grade_hint': targetGradeHint,
          'media_profile': 'interactive',
        }))
            .data as Map,
      );

  Future<Map<String,dynamic>> educationDocument(String id) async =>
      Map<String,dynamic>.from((await dio.get('/v1/artifacts/$id')).data as Map);

  Future<EduArtifactView> artifactView(String id, int? version) async =>
      EduArtifactView.fromJson(version == null ? await educationDocument(id) : await educationDocumentVersion(id, version));

  Stream<String> artifactMedia(String id, CancelToken cancellation) async* {
    final res = await dio.get<ResponseBody>('/v1/artifacts/$id/media-events',
        cancelToken: cancellation, options: Options(responseType: ResponseType.stream, receiveTimeout: Duration.zero));
    final lines = res.data!.stream.cast<List<int>>().transform(utf8.decoder).transform(const LineSplitter());
    await for (final line in lines) {
      if (!line.startsWith('data:')) continue;
      try {
        final event = jsonDecode(line.substring(5));
        if (event is Map && event['status'] is String) yield event['status'] as String;
      } on FormatException {
        continue;
      }
    }
  }

  Future<void> reviseConversationArtifact({required String thread, required String id,
    required bool courseware, required int? selectedVersion, required String commandId,
    required String instruction, required int revision, required int version}) async {
    final path = courseware ? '/guardian/courseware/$id/revisions' : '/v1/artifacts/$id/commands';
    if (selectedVersion != null && selectedVersion != version) {
      throw StateError('历史版本只读');
    }
    await dio.post(path, data: {
      'command_id': commandId, 'instruction': instruction,
      if (courseware) ...{'conversation_id':thread, 'base_version_no':version, 'expected_state_revision':revision}
      else ...{'action':'revise', 'expected_revision':revision},
    }, options: Options(headers:{'X-Duxue-Thread-Id':thread}, receiveTimeout:const Duration(minutes:5)));
  }

  Future<DeliveryView> delivery(DeliveryRequest request) async {
    final res = await dio.get<Map<String, dynamic>>(request.path,
        queryParameters: request.params);
    return request.parse(res.data!);
  }

  Future<Uint8List> exportDelivery(DeliveryRequest request, String format) async {
    final res = await dio.get<List<int>>('${request.path}/export',
        queryParameters: {...request.params, 'format': format},
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(res.data!);
  }

  Future<Uint8List> exportArtifact(String id, String format, {int? version}) async {
    final res = await dio.get<List<int>>('/v1/artifacts/$id/export',
        queryParameters: {'format': format, 'audience': 'teacher', if (version != null) 'version': version},
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(res.data!);
  }

  Future<void> manageDocument(String id, String action, int revision, String title) async {
    final body = {'command_id': '$action-${DateTime.now().microsecondsSinceEpoch}',
      'expected_state_revision': revision, if (action == 'rename') 'title': title};
    if (action == 'rename') {
      await dio.patch('/v1/artifacts/$id', data: body);
    } else if (action == 'delete') {
      await dio.delete('/v1/artifacts/$id', data: body);
    } else {
      throw ArgumentError.value(action);
    }
  }

  Future<Uint8List> artifactAudio(AudioSource source, CancelToken cancel) async {
    if (source.url.startsWith('data:')) {
      return base64Decode(source.url.split(',').last);
    }
    // The /api prefix is the Web proxy. Never send account headers to a CDN.
    final internal = source.artifactId != null;
    final client = internal ? dio : Dio(_options(''));
    try {
      final response = await client.get<List<int>>(
          internal ? source.url.substring('/api'.length) : source.url,
          cancelToken: cancel,
          options: Options(responseType: ResponseType.bytes, followRedirects: false));
      final mime = response.headers.value(Headers.contentTypeHeader)?.split(';').first;
      if (mime != 'audio/mpeg' || response.data?.isNotEmpty != true) {
        throw const FormatException('Invalid MP3 response');
      }
      return Uint8List.fromList(response.data!);
    } finally {
      if (!internal) client.close();
    }
  }

  Future<Uint8List> artifactImage(String id, int index) async {
    final res = await dio.get<List<int>>('/v1/artifacts/$id/images/$index',
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(res.data!);
  }

  Future<Map<String, dynamic>> educationDocumentVersion(String id, int version) async =>
      Map<String, dynamic>.from((await dio.get('/v1/artifacts/$id',
          queryParameters: {'version': version})).data as Map);

  Future<Map<String,dynamic>> changeEducationDocument(String id, Map<String,dynamic> body) async =>
      Map<String,dynamic>.from((await dio.post('/v1/artifacts/$id/commands', data:body,
        options: Options(receiveTimeout: const Duration(minutes:5)))).data as Map);

  Future<Map<String, dynamic>> listSavedCourseware(
          [String? cursor, String? type, String? q]) =>
      _artifactPage(type, cursor, q: q?.trim());

  Future<Map<String, dynamic>> _artifactPage(String? type, String? cursor,
          {String? q}) async =>
      Map<String, dynamic>.from((await dio.get('/v1/artifacts', queryParameters: {
        if (type != null) 'artifact_type': type, if (cursor != null) 'cursor': cursor,
        if (q != null && q.isNotEmpty) 'q': q,
      })).data as Map);

  Future<List<String>> savedCoursewarePhotos(String id) async =>
      List<String>.from((await dio.get('/guardian/courseware/$id/photos')).data['photos'] as List);

  Future<void> changeSavedCourseware(String id, String action, int revision, {String? title}) async {
    final path = '/guardian/courseware/$id';
    final body = {'command_id': '$action-${DateTime.now().microsecondsSinceEpoch}',
      'expected_state_revision':revision, if(title != null) 'title':title};
    if(action=='save') {
      await dio.post('$path/save',data:body);
    } else if(action=='rename') {
      await dio.patch(path,data:body);
    } else if(action=='delete') {
      await dio.delete(path,data:body);
    } else {
      throw ArgumentError.value(action);
    }
  }

  Future<Map<String, dynamic>> getMentorCourseware(String coursewareId) async =>
      Map<String, dynamic>.from(
        (await dio.get('/guardian/courseware/$coursewareId')).data as Map,
      );

  Future<Map<String, dynamic>> mentorCoursewareVersion(String id, int version) async =>
      Map<String, dynamic>.from((await dio.get('/guardian/courseware/$id',
          queryParameters: {'version': version})).data as Map);

  Future<Map<String, dynamic>> getMentorCoursewareStatus(
          String coursewareId) async =>
      Map<String, dynamic>.from(
        (await dio.get('/guardian/courseware/$coursewareId/status')).data
            as Map,
      );

  Future<Map<String, dynamic>> requestMentorCoursewareRevision({
    required String coursewareId,
    required String commandId,
    required String instruction,
    required int baseVersionNo,
    required int expectedStateRevision,
    String? targetStepId,
    bool allowUnverifiedOverride = false,
  }) async =>
      Map<String, dynamic>.from(
        (await dio.post('/guardian/courseware/$coursewareId/revisions', data: {
          'command_id': commandId,
          'instruction': instruction,
          'base_version_no': baseVersionNo,
          if (targetStepId != null) 'target_step_id': targetStepId,
          'expected_state_revision': expectedStateRevision,
          'allow_unverified_override': allowUnverifiedOverride,
        }))
            .data as Map,
      );

  Future<Map<String, dynamic>> acceptMentorCourseware({
    required String coursewareId,
    required String commandId,
    required int expectedStateRevision,
  }) async =>
      Map<String, dynamic>.from(
        (await dio.post('/guardian/courseware/$coursewareId/accept', data: {
          'command_id': commandId,
          'expected_state_revision': expectedStateRevision,
        }))
            .data as Map,
      );

  Future<Map<String, dynamic>> undoMentorCourseware({
    required String coursewareId,
    required String commandId,
    required int expectedStateRevision,
  }) async =>
      Map<String, dynamic>.from(
        (await dio.post('/guardian/courseware/$coursewareId/undo', data: {
          'command_id': commandId,
          'expected_state_revision': expectedStateRevision,
        }))
            .data as Map,
      );

  Future<Map<String, dynamic>> redoMentorCourseware({
    required String coursewareId,
    required String commandId,
    required int expectedStateRevision,
  }) async =>
      Map<String, dynamic>.from(
        (await dio.post('/guardian/courseware/$coursewareId/redo', data: {
          'command_id': commandId,
          'expected_state_revision': expectedStateRevision,
        }))
            .data as Map,
      );

  String _day(DateTime value) => value.toIso8601String().substring(0, 10);
}

typedef ConversationPage = ({List<Map<String, dynamic>> items, String? next});
