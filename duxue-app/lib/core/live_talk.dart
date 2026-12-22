import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:uuid/uuid.dart';
import 'api_client.dart';

const liveTalkRates = [0.75, 0.9, 1.0, 1.15, 1.3];

class TalkPreview {
  TalkPreview(Map<String, dynamic> data, {required bool review}) {
    String text(String key) {
      final value = data[key];
      return value is String ? value.trim() : '';
    }

    if (data['status'] == 'ready') {
      for (final entry in const {
        'goal': '目标',
        'method': '方式',
        'material': '材料',
        'language': '语言',
        'role': '各自角色',
      }.entries) {
        final value = text(entry.key);
        if (value.isNotEmpty) fields[entry.value] = value;
      }
      if (review) criteria = text('review_instructions');
    }
    if (fields.isEmpty) fallback = text('preview');
  }

  final fields = <String, String>{};
  String fallback = '', criteria = '';
}

class LiveTalkApi {
  LiveTalkApi(this.client, String thread)
      : base = '/v1/conversations/$thread/live-talk';
  final ApiClient client;
  final String base;

  Future<Map<String, dynamic>> _post(String path,
          [Map<String, dynamic>? data]) async =>
      Map<String, dynamic>.from(
          (await client.dio.post('$base$path', data: data)).data as Map);
  Future<Map<String, dynamic>> prepare(String goal, bool review,
          {int minutes = 15,
          double speechRate = 1.0,
          String background = '',
          bool includeContext = false}) =>
      _post('', {
        'objective': goal,
        'request_id': const Uuid().v4(),
        'review': review,
        'minutes': minutes,
        'speech_rate': speechRate,
        'background': background,
        'include_context': includeContext
      });
  Future<Map<String, dynamic>> answer(String id, int revision, String text) =>
      _post('/$id/answers', {'revision': revision, 'answer': text});
  Future<void> saveReport(String id) async {
    await _post('/$id/report/save');
  }

  Future<List<Map<String, dynamic>>> reports() async =>
      ((await client.dio.get('$base/reports')).data as List)
          .cast<Map<String, dynamic>>();
  Future<Map<String, dynamic>> join(String id, int revision) =>
      _post('/$id/join', {'revision': revision});
  Future<Map<String, dynamic>> end(String id) => _post('/$id/end');
  Future<Map<String, dynamic>> retryReview(String id) =>
      _post('/$id/review/retry');
  Future<Map<String, dynamic>> status(String id) async =>
      Map<String, dynamic>.from(
          (await client.dio.get('$base/$id')).data as Map);
  Future<bool> send(String id, String text) async =>
      (await _post('/$id/messages',
          {'message_id': const Uuid().v4(), 'content': text}))['status'] ==
      'submitted';
}

class TalkBoard {
  final _seen = <String>{};
  final messages = <String>[];
  int? _sentence;
  String _pending = '';

  String caption(Map<dynamic, dynamic> data) {
    final id = data['id'];
    final text = data['text'];
    if (id is! int || text is! String) return '';
    const marker = '【板书：';
    final value = (_sentence == id ? _pending : '') + text;
    _sentence = id;
    _pending = '';
    final start = value.lastIndexOf('【');
    if (start < 0) return value;
    final tail = value.substring(start);
    if (!tail.startsWith(marker) && !marker.startsWith(tail)) return value;
    final before = value.substring(0, start);
    final close = tail.indexOf('】');
    if (close < 0) {
      if (data['end'] != true && tail.length <= 1200 + marker.length) {
        _pending = tail;
      }
      return before;
    }
    final note = tail.substring(marker.length, close).trim();
    if (note.isNotEmpty && note.length <= 1200) {
      receive({
        'type': 'board_message',
        'message_id': 'caption:$id',
        'content': note
      });
    }
    return before + tail.substring(close + 1);
  }

  bool receive(Object? value) {
    Object? data = value;
    if (value is String) {
      try {
        data = jsonDecode(value);
      } on FormatException {
        return false;
      }
    }
    if (data is! Map || data['type'] != 'board_message') return false;
    final id = data['message_id'], content = data['content'];
    if (id is! String ||
        id.isEmpty ||
        content is! String ||
        content.trim().isEmpty ||
        content.length > 4000 ||
        !_seen.add(id)) {
      return false;
    }
    messages.add('AI　$content');
    return true;
  }
}

const liveTalkChannel = MethodChannel('duxue/live_talk');
