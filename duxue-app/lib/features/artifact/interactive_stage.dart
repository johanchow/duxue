import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../providers.dart';
import '../../shared/renderers/math_stage_host.dart';
import '../../shared/voice_composer.dart';

typedef StageAsk = Future<void> Function(
    String thread, String question, Map<String, dynamic>? observation);

/// Capture at press time. A later transcript must never read a changed screen.
class InteractiveStage extends ConsumerStatefulWidget {
  const InteractiveStage(
      {super.key,
      required this.html,
      required this.id,
      required this.version,
      this.threadId,
      this.onAsk,
      this.summary,
      this.screenshot});
  final String html, id;
  final int version;
  final String? threadId, summary, screenshot;
  final StageAsk? onAsk;

  @override
  ConsumerState<InteractiveStage> createState() => _InteractiveStageState();
}

class _InteractiveStageState extends ConsumerState<InteractiveStage> {
  final reader = StageReader();
  Future<StageValues?>? capture;
  int generation = 0;

  @override
  void didUpdateWidget(InteractiveStage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.threadId != widget.threadId ||
        oldWidget.html != widget.html ||
        oldWidget.id != widget.id ||
        oldWidget.version != widget.version) {
      generation++;
      reader.cancel();
      capture = null;
    }
  }

  Future<void> ask(String question) async {
    final token = generation;
    final pending = capture;
    capture = null;
    if (pending == null) return;
    final values = await pending;
    if (!mounted ||
        token != generation ||
        ModalRoute.of(context)?.isCurrent == false) {
      return;
    }
    final thread = widget.threadId!;
    await widget.onAsk!(
        thread,
        question,
        values == null
            ? null
            : {
                'thread_id': thread,
                'artifact_id': widget.id,
                'version': widget.version,
                'parameters': values,
              });
  }

  @override
  Widget build(BuildContext context) => Column(children: [
        MathStageHost(
            html: widget.html,
            reader: reader,
            summary: widget.summary,
            screenshot: widget.screenshot),
        if (widget.onAsk != null && widget.threadId != null)
          VoiceComposer(
              key: ValueKey(generation),
              baseUrl: apiBaseUrl,
              tokens: ref.read(tokenStorageProvider),
              telemetry: ref.read(telemetryProvider),
              threadId: widget.threadId,
              showImageAction: false,
              onPickImage: () async {},
              holdToTalkText: '按住问问当前画面',
              onBeforeRecording: () async {
                capture = reader.read();
              },
              onRecordingCancelled: () {
                capture = null;
                reader.cancel();
              },
              onVoiceFinal: ask),
      ]);
}
