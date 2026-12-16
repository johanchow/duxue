import 'dart:convert';
import 'dart:async';
import '../../../core/api/models/artifact_block.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/api/models/edu_artifact_view.dart';
import '../../../core/api_client.dart';
import '../../../providers.dart';

/// Each open document has its own version cursor and media subscription.
class ArtifactKey {
  ArtifactKey(this.id, this.initialVersion);
  final String id;
  final int? initialVersion;
}

final artifactProvider =
    ChangeNotifierProvider.autoDispose.family<ArtifactController, ArtifactKey>(
  (ref, key) => ArtifactController(ref.watch(apiProvider), key)..load(),
);

class ArtifactController extends ChangeNotifier {
  ArtifactController(this.api, this.key) : _pinnedVersion = key.initialVersion;
  int? _pinnedVersion;
  int? selectedIndex;

  void selectBlock(int? index) {
    if (busy || historical || doc == null) return;
    if (index != null && doc!.anchorAt(index) == null) return;
    selectedIndex = index;
    notifyListeners();
  }

  bool get historical => _pinnedVersion != null;
  final ApiClient api;
  final ArtifactKey key;
  EduArtifactView? doc;
  String? error, retryKey, commandId;
  bool busy = false;
  String progressMessage = '';
  int epoch = 0;
  CancelToken? media;
  Timer? poll;

  final pictures = <String, Uint8List>{};
  int cachedBytes = 0;

  Future<Uint8List?> picture(PictureBlock block) =>
      Future(() => decodePicture(block));

  Uint8List? decodePicture(PictureBlock block) {
    final cached = pictures.remove(block.url);
    if (cached != null) {
      pictures[block.url] = cached;
      return cached;
    }
    Uint8List? bytes;
    try {
      final data = Uri.tryParse(block.url)?.data;
      if (data != null && data.isBase64 && data.mimeType.startsWith('image/')) {
        bytes = data.contentAsBytes();
      }
    } on FormatException {
      bytes = null;
    }
    const budget = 16 * 1024 * 1024;
    final size = bytes?.length ?? 0;
    if (bytes != null && size <= budget) {
      while (cachedBytes + size > budget && pictures.isNotEmpty) {
        cachedBytes -= pictures.remove(pictures.keys.first)?.length ?? 0;
      }
      pictures[block.url] = bytes;
      cachedBytes += size;
    }
    return bytes;
  }

  void cancelMedia() {
    media?.cancel();
    poll?.cancel();
  }

  Future<void> selectVersion(int? version) async {
    if (busy || doc == null || version == doc!.version) return;
    _pinnedVersion = version == doc!.activeVersion ? null : version;
    selectedIndex = null;
    doc = null;
    error = null;
    retryKey = null;
    pictures.clear();
    cachedBytes = 0;
    notifyListeners();
    await load();
  }

  Future<void> load() async {
    final token = ++epoch;
    cancelMedia();
    try {
      final view = await api.artifactView(key.id, _pinnedVersion);
      if (token != epoch) return;
      apply(view, token);
    } catch (_) {
      if (token != epoch) return;
      error = '读取失败，请重试';
      notifyListeners();
      if (doc?.mediaStatus == 'queued' || doc?.mediaStatus == 'running') {
        schedulePoll();
      }
    }
  }

  void schedulePoll() {
    poll?.cancel();
    poll = Timer(const Duration(milliseconds: 1500), load);
  }

  void apply(EduArtifactView view, int token) {
    if (doc?.version != view.version) {
      selectedIndex = null;
      pictures.clear();
      cachedBytes = 0;
    }
    if (_pinnedVersion == view.activeVersion) _pinnedVersion = null;
    progressMessage = view.mediaMessage;
    doc = view;
    error = null;
    notifyListeners();
    if (!historical &&
        (view.mediaStatus == 'queued' || view.mediaStatus == 'running')) {
      unawaited(watchMedia(token));
    }
  }

  Future<void> watchMedia(int token) async {
    final cancellation = CancelToken();
    media = cancellation;
    try {
      await for (final status in api.artifactMedia(key.id, cancellation)) {
        if (token != epoch) return;
        if (status != 'queued' && status != 'running') {
          await load();
          return;
        }
        final message = status == 'running' ? '正在生成插画' : '插画已排队';
        if (message != progressMessage) {
          progressMessage = message;
          notifyListeners();
        }
      }
    } catch (_) {
      // Retry the authoritative snapshot after a dropped stream.
    }
    if (token == epoch) schedulePoll();
  }

  Future<bool> change(String action, String text,
      {List<Map<String, dynamic>> sources = const []}) async {
    final revision = doc?.revision;
    if (busy ||
        revision == null ||
        historical ||
        action == 'revise' && text.isEmpty) {
      return false;
    }
    final token = ++epoch;
    cancelMedia();
    final index = action == 'revise' ? selectedIndex : null;
    final target = index == null
        ? null
        : {
            'ref_type': 'artifact',
            'ref_id': key.id,
            'version': doc!.version,
            'anchor_id': doc!.anchorAt(index),
          };
    final request = jsonEncode([action, revision, text, target, sources]);
    if (request != retryKey) {
      commandId = DateTime.now().microsecondsSinceEpoch.toString();
      retryKey = request;
    }
    busy = true;
    notifyListeners();
    try {
      final result = await api.changeEducationDocument(key.id, {
        'action': action,
        'expected_revision': revision,
        'command_id': commandId,
        if (action == 'revise') 'instruction': text,
        if (target != null) 'target': target,
        if (target != null && sources.isNotEmpty) 'material_refs': sources,
      });
      if (token != epoch) return false;
      busy = false;
      retryKey = null;
      apply(EduArtifactView.fromJson(result), token);
      return true;
    } catch (failure) {
      if (token != epoch) return false;
      final detail = failure is DioException ? failure.response?.data : null;
      busy = false;
      await load();
      if (epoch == token + 1) {
        error = detail is Map && detail['detail'] is String
            ? detail['detail'] as String
            : '操作未完成，请重试';
        notifyListeners();
      }
      return false;
    }
  }

  @override
  void dispose() {
    epoch++;
    cancelMedia();
    super.dispose();
  }
}
