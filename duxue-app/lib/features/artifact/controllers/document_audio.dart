import 'dart:async';
import 'dart:ui';

import 'package:dio/dio.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';

import '../../../core/api/models/artifact_block.dart';
import '../../../core/api/models/edu_artifact_view.dart';
import '../../../core/api_client.dart';
import '../../../core/speech_playback.dart';
import '../../../providers.dart';

final audioPlayerFactory =
    Provider<SpeechPlayback Function()>((_) => DeviceSpeechPlayback.new);
final audioFilesProvider = Provider((_) => AudioFiles());

// A new view (including a version switch) owns a fresh, lazy player.
final documentAudioProvider = ChangeNotifierProvider.autoDispose
    .family<DocumentAudio, EduArtifactView>((ref, _) => DocumentAudio(
        ref.watch(apiProvider),
        ref.watch(audioPlayerFactory),
        ref.watch(audioFilesProvider)));

class AudioFiles {
  Future<bool> save(Uint8List bytes, String name) async =>
      await FilePicker.platform.saveFile(
          dialogTitle: '保存音频',
          fileName: name,
          bytes: bytes,
          type: FileType.custom,
          allowedExtensions: ['mp3']) !=
      null;

  Future<void> share(Uint8List bytes, String name, Rect origin) async {
    final result = await SharePlus.instance.share(ShareParams(
        files: [XFile.fromData(bytes, mimeType: 'audio/mpeg')],
        fileNameOverrides: [name],
        sharePositionOrigin: origin));
    if (result.status == ShareResultStatus.unavailable) {
      throw StateError('Sharing unavailable');
    }
  }
}

class DocumentAudio extends ChangeNotifier {
  DocumentAudio(this.api, this.createPlayer, this.files);
  final ApiClient api;
  final SpeechPlayback Function() createPlayer;
  final AudioFiles files;
  SpeechPlayback? _player;
  StreamSubscription<void>? _completion;
  CancelToken? _request;
  AudioBlock? playing, loading, feedback;
  String? message;

  void _finish([bool failed = false]) {
    if (playing == null) return;
    if (failed) {
      feedback = playing;
      message = '音频播放失败，请重试';
    }
    playing = null;
    notifyListeners();
  }

  Future<void> stop() async {
    _request?.cancel();
    _request = null;
    loading = playing = null;
    notifyListeners();
    await _player?.stop();
  }

  /// No resident bytes or persisted authorization URLs. Each action rechecks access.
  Future<void> run(AudioBlock block, {bool save = false, Rect? shareAt}) async {
    if (loading != null || block.source == null) return;
    if (playing == block && !save && shareAt == null) {
      await stop();
      return;
    }
    final token = _request = CancelToken();
    loading = block;
    feedback = playing = null;
    message = null;
    notifyListeners();
    try {
      await _player?.stop();
      if (token.isCancelled) return;
      final bytes = await api.artifactAudio(block.source!, token);
      if (token.isCancelled) return;
      if (bytes.isEmpty) throw const FormatException('Empty audio');
      if (!save && shareAt == null) {
        final player = _player ??= createPlayer();
        _completion ??= player.onComplete
            .listen((_) => _finish(), onError: (Object _) => _finish(true));
        playing = block;
        await player.playMp3(bytes);
      } else {
        final title = block.title
            .trim()
            .replaceAll(RegExp(r'[/\\:*?"<>|\x00-\x1F]'), '_');
        final name =
            '${title.isEmpty ? "朗读音频" : String.fromCharCodes(title.runes.take(48))}.mp3';
        if (shareAt != null) {
          await files.share(bytes, name, shareAt);
        } else if (await files.save(bytes, name) && !token.isCancelled) {
          feedback = block;
          message = '音频已保存';
        }
      }
    } catch (_) {
      if (token.isCancelled) return;
      playing = null;
      feedback = block;
      message = save
          ? '音频保存失败，请重试'
          : shareAt != null
              ? '音频分享失败，请重试'
              : '音频暂不可用，请检查权限或重试';
    } finally {
      if (!token.isCancelled) {
        _request = null;
        loading = null;
        notifyListeners();
      }
    }
  }

  @override
  void dispose() {
    _request?.cancel();
    _completion?.cancel();
    _player?.dispose();
    super.dispose();
  }
}
