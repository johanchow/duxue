import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import '../../core/api/models/artifact_ref.dart';
import '../../core/api_client.dart';

class LibraryController extends ChangeNotifier {
  LibraryController(this._api);

  final ApiClient Function() _api;
  Timer? _debounce;
  int _generation = 0;
  String query = '';
  String? type, next, error;
  bool busy = false;
  List<Map<String, dynamic>> rows = [];
  final thumbnails = <String, Uint8List>{};

  void search(String value) {
    final text = value.trim();
    if (text == query) return;
    query = text;
    _reset(debounce: text.isNotEmpty);
  }

  void selectType(String? value) {
    if (type == value) return;
    type = value;
    _reset();
  }

  void _reset({bool debounce = false}) {
    // Invalidate even while the next request is still waiting for input.
    _generation++;
    _debounce?.cancel();
    next = error = null;
    rows = [];
    thumbnails.clear();
    if (!debounce) {
      load();
      return;
    }
    busy = true;
    notifyListeners();
    _debounce = Timer(const Duration(milliseconds: 300), load);
  }

  Future<void> load({bool more = false}) async {
    if (more && (busy || next == null)) return;
    _debounce?.cancel();
    final generation = ++_generation;
    busy = true;
    error = null;
    notifyListeners();
    try {
      final data = await _api().listSavedCourseware(
          more ? next : null, type, query.isEmpty ? null : query);
      if (generation != _generation) return;
      final incoming = List<Map<String, dynamic>>.from(data['items'] as List);
      if (!more) thumbnails.clear();
      for (final row in incoming) {
        final id = ArtifactRef.parse(row)?.id;
        final encoded = row['thumbnail'];
        if (id != null && encoded is String) {
          try {
            thumbnails[id] = base64Decode(encoded);
          } on FormatException {
            thumbnails.remove(id);
          }
        }
      }
      rows = [if (more) ...rows, ...incoming];
      next = data['next_cursor'] as String?;
    } catch (_) {
      if (generation == _generation) error = '读取失败，请重试';
    } finally {
      if (generation == _generation) {
        busy = false;
        notifyListeners();
      }
    }
  }

  @override
  void dispose() {
    _generation++;
    _debounce?.cancel();
    super.dispose();
  }
}
