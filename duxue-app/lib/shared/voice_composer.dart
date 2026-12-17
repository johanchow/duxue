import 'dart:async';

import 'package:flutter/material.dart';

import 'app_ui.dart';
import '../core/token_storage.dart';
import '../core/voice_transcription_service.dart';
import '../core/telemetry.dart';
import '../core/user_error_message.dart';

/// A business-agnostic WeChat-style hold-to-talk control with an image action.
class VoiceComposer extends StatefulWidget {
  const VoiceComposer({
    required this.baseUrl,
    required this.tokens,
    required this.telemetry,
    required this.onVoiceFinal,
    required this.onPickImage,
    super.key,
    this.holdToTalkText = '按住说话',
    this.helperText,
    this.onTap,
    this.onVoiceDisplayText,
    this.onBeforeRecording,
    this.onRecordingCancelled,
    this.threadId,
    this.k12Correction = true,
    this.enabled = true,
    this.showImageAction = true,
    this.voiceFactory = VoiceTranscriptionService.new,
  });

  final TranscriptHandler? onVoiceDisplayText;
  final String baseUrl;
  final TokenStorage tokens;
  final AppTelemetry telemetry;
  final Future<void> Function(String transcript) onVoiceFinal;
  final Future<void> Function() onPickImage;
  final String holdToTalkText;
  final String? helperText;

  /// Optional host-owned action for a light tap; recording remains long-press only.
  final VoidCallback? onTap;

  /// Optional host-owned preflight, e.g. refresh an expiring session.
  final Future<void> Function()? onBeforeRecording;
  final VoidCallback? onRecordingCancelled;
  final String? threadId;
  final bool k12Correction;
  final bool enabled;
  final bool showImageAction;
  final VoiceTranscriptionFactory voiceFactory;

  @override
  State<VoiceComposer> createState() => _VoiceComposerState();
}

class _VoiceComposerState extends State<VoiceComposer> {
  late final VoiceTranscription _voice;
  final _feedback = ValueNotifier<_RecordingFeedback?>(null);
  Timer? _limit;
  OverlayEntry? _overlay;
  var _recording = false;
  var _starting = false;
  var _releasePending = false;
  var _cancelPending = false;
  var _committing = false;
  var _cancelArmed = false;
  var _aborted = false;

  @override
  void initState() {
    super.initState();
    _voice = widget.voiceFactory(
        baseUrl: widget.baseUrl,
        tokens: widget.tokens,
        telemetry: widget.telemetry);
  }

  @override
  void dispose() {
    _aborted = true;
    _limit?.cancel();
    _removeOverlay();
    _feedback.dispose();
    unawaited(_voice.dispose());
    super.dispose();
  }

  void _showOverlay() {
    if (_overlay != null) return;
    _overlay = OverlayEntry(
        builder: (_) => ValueListenableBuilder<_RecordingFeedback?>(
            valueListenable: _feedback,
            builder: (_, feedback, __) {
              if (feedback == null) return const SizedBox.shrink();
              return IgnorePointer(
                  child: Center(
                      child: Material(
                          color: Colors.transparent,
                          child: Container(
                              width: 190,
                              padding: const EdgeInsets.all(20),
                              decoration: BoxDecoration(
                                  color: const Color(0xdd1f2937),
                                  borderRadius: BorderRadius.circular(16)),
                              child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Icon(
                                        feedback.cancelArmed
                                            ? Icons.delete_outline
                                            : Icons.keyboard_voice_rounded,
                                        color: feedback.cancelArmed
                                            ? Colors.redAccent
                                            : Colors.white,
                                        size: 42),
                                    const SizedBox(height: 12),
                                    Text(feedback.cancelArmed ? '松开取消' : '松开发送',
                                        style: const TextStyle(
                                            color: Colors.white,
                                            fontWeight: FontWeight.w700)),
                                    const SizedBox(height: 8),
                                    Text(
                                        feedback.transcript.isEmpty
                                            ? '正在听…上滑取消'
                                            : feedback.transcript,
                                        maxLines: 3,
                                        overflow: TextOverflow.ellipsis,
                                        textAlign: TextAlign.center,
                                        style: const TextStyle(
                                            color: Color(0xffd1d5db),
                                            fontSize: 13)),
                                  ])))));
            }));
    Overlay.of(context, rootOverlay: true).insert(_overlay!);
  }

  void _removeOverlay() {
    _overlay?.remove();
    _overlay = null;
  }

  void _updateFeedback({String? transcript, bool? cancelArmed}) {
    if (!mounted || _aborted) return;
    final current = _feedback.value;
    if (current == null) return;
    _feedback.value = _RecordingFeedback(
        transcript: transcript ?? current.transcript,
        cancelArmed: cancelArmed ?? current.cancelArmed);
  }

  Future<void> _start() async {
    if (_starting || _recording || !widget.enabled) return;
    _starting = true;
    _releasePending = _cancelPending = _committing = false;
    _aborted = false;
    _cancelArmed = false;
    try {
      await widget.onBeforeRecording?.call();
      if (!mounted || _cancelPending) return;
      final onDisplay = widget.onVoiceDisplayText;
      await _voice.start(
          onDisplayText: onDisplay == null
              ? null
              : (text) {
                  if (mounted && !_aborted) onDisplay(text);
                },
          threadId: widget.threadId,
          k12Correction: widget.k12Correction,
          onPartial: (text) => _updateFeedback(transcript: text),
          onFinal: (text) async {
            if (_aborted) return;
            _limit?.cancel();
            _removeOverlay();
            if (mounted) setState(() => _recording = false);
            _feedback.value = null;
            if (text.trim().isNotEmpty) await widget.onVoiceFinal(text.trim());
          },
          onError: (message) {
            _aborted = true;
            _showError(message);
          });
      if (!mounted || _aborted || _cancelPending) {
        if (mounted) await _voice.cancel();
        return;
      }
      _starting = false;
      setState(() => _recording = true);
      if (_releasePending) {
        await _stop();
        return;
      }
      _feedback.value = const _RecordingFeedback();
      _showOverlay();
      _limit = Timer(const Duration(seconds: 60), _stop);
    } catch (error) {
      _aborted = true;
      _showError('语音启动失败：${userErrorMessage(error)}');
    } finally {
      _starting = false;
    }
  }

  Future<void> _stop() async {
    _releasePending = true;
    if (!_recording || _committing) return;
    _committing = true;
    _limit?.cancel();
    await _voice.commit();
  }

  Future<void> _cancel() async {
    _cancelPending = true;
    widget.onRecordingCancelled?.call();
    if (!_recording) return;
    _limit?.cancel();
    _aborted = true;
    await _voice.cancel();
    if (!mounted) return;
    _removeOverlay();
    _feedback.value = null;
    if (mounted) setState(() => _recording = false);
  }

  void _showError(String message) {
    if (!mounted) return;
    widget.onRecordingCancelled?.call();
    _limit?.cancel();
    _removeOverlay();
    _feedback.value = null;
    if (mounted) {
      setState(() => _recording = false);
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  Widget build(BuildContext context) => Row(children: [
        Expanded(
            child: Semantics(
                button: true,
                label: widget.holdToTalkText,
                onTap: widget.onTap,
                child: GestureDetector(
                    onTap: widget.onTap,
                    onLongPressStart: (_) => _start(),
                    onLongPressMoveUpdate: (details) {
                      final cancel = details.offsetFromOrigin.dy < -56;
                      if (cancel != _cancelArmed) {
                        setState(() => _cancelArmed = cancel);
                        _updateFeedback(cancelArmed: cancel);
                      }
                    },
                    onLongPressEnd: (_) => _cancelArmed ? _cancel() : _stop(),
                    onLongPressCancel: _cancel,
                    child: AnimatedContainer(
                        duration: MediaQuery.disableAnimationsOf(context)
                            ? Duration.zero
                            : const Duration(milliseconds: 120),
                        constraints: const BoxConstraints(minHeight: 52),
                        padding: const EdgeInsets.symmetric(
                            vertical: 6, horizontal: 10),
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                            color: _recording
                                ? (_cancelArmed
                                    ? const Color(0xffffe4e6)
                                    : brandSoft)
                                : Colors.white,
                            borderRadius: BorderRadius.circular(28),
                            border: Border.all(
                                color: _recording && _cancelArmed
                                    ? Colors.redAccent
                                    : _recording ? brandPrimary : appLine)),
                        child: Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(_recording ? Icons.mic : Icons.mic_none,
                                  color: _cancelArmed
                                      ? Colors.redAccent
                                      : brandPrimary),
                              const SizedBox(width: 8),
                              Flexible(
                                  child: Column(
                                      mainAxisSize: MainAxisSize.min,
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                    Text(
                                        _cancelArmed
                                            ? '松开取消'
                                            : _recording
                                                ? '松开发送'
                                                : widget.holdToTalkText,
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(
                                            fontWeight: FontWeight.w700)),
                                    if (!_recording &&
                                        widget.helperText != null)
                                      Text(widget.helperText!,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                              fontSize: 12,
                                              color: appMuted)),
                                  ])),
                            ]))))),
        if (widget.showImageAction) ...[
          const SizedBox(width: 10),
          SizedBox(
              width: 64,
              height: 52,
              child: Tooltip(
                  message: '拍照',
                  child: OutlinedButton(
                      onPressed: _recording || !widget.enabled
                          ? null
                          : widget.onPickImage,
                      style: OutlinedButton.styleFrom(padding: EdgeInsets.zero),
                      child: const Icon(Icons.camera_alt_outlined, size: 20)))),
        ],
      ]);
}

class _RecordingFeedback {
  const _RecordingFeedback({this.transcript = '', this.cancelArmed = false});
  final String transcript;
  final bool cancelArmed;
}
