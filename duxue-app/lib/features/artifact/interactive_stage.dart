import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../providers.dart';
import '../../shared/renderers/math_stage_host.dart';
import '../../shared/voice_composer.dart';

typedef StageAsk = Future<void> Function(
    String thread, String question, Map<String, dynamic>? observation);
typedef PickedAsk = Future<void> Function(
    String thread, String question, Map<String, dynamic> activeArtifact);
typedef PickedRevision = Future<void> Function(
    String anchor, String instruction);

/// Capture at press time. A later transcript must never read a changed screen.
class InteractiveStage extends ConsumerStatefulWidget {
  const InteractiveStage(
      {super.key,
      required this.html,
      required this.id,
      required this.version,
      this.threadId,
      this.onAsk,
      this.onPickedAsk,
      this.onPickedRevision,
      this.surface,
      this.summary,
      this.screenshot});
  final String html, id;
  final int version;
  final String? threadId, summary, screenshot;
  final StageAsk? onAsk;
  final PickedAsk? onPickedAsk;
  final PickedRevision? onPickedRevision;
  final StageSurface? surface;

  @override
  ConsumerState<InteractiveStage> createState() => _InteractiveStageState();
}

class _InteractiveStageState extends ConsumerState<InteractiveStage> {
  final reader = StageReader();
  Future<StageValues?>? capture;
  int generation = 0;
  final instruction = TextEditingController();
  final pickButton = GlobalKey();
  final pickedPanel = GlobalKey();
  StagePicker? picker;
  StageSelection? selection;
  bool get canAsk => widget.onPickedAsk != null && widget.threadId != null;

  void clearPick() {
    picker = null;
    selection = null;
    instruction.clear();
  }

  void reveal(GlobalKey key) {
    final epoch = generation;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = key.currentContext;
      if (!mounted ||
          generation != epoch ||
          target == null ||
          ModalRoute.of(context)?.isCurrent == false) {
        return;
      }
      Scrollable.ensureVisible(target,
          alignment: key == pickedPanel ? 0.5 : 0,
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOut);
    });
  }

  void startPick() {
    final epoch = generation;
    late final StagePicker session;
    session = StagePicker((value) {
      if (!mounted ||
          generation != epoch ||
          picker != session ||
          ModalRoute.of(context)?.isCurrent == false) {
        return;
      }
      setState(() {
        picker = null;
        selection = value;
      });
      reveal(pickedPanel);
    });
    final replacing = selection != null;
    setState(() {
      clearPick();
      picker = session;
    });
    if (replacing) reveal(pickButton);
  }

  Future<void> submit(StageSelection picked, {required bool revise}) async {
    final text = instruction.text.trim();
    if (!mounted ||
        selection != picked ||
        text.isEmpty ||
        ModalRoute.of(context)?.isCurrent == false) {
      return;
    }
    final anchor = picked.anchor;
    if (revise) {
      if (anchor == null || widget.onPickedRevision == null) return;
      setState(clearPick);
      await widget.onPickedRevision!(anchor, text);
    } else if (canAsk) {
      final excerpt = String.fromCharCodes(picked.text.runes.take(120));
      final question = '【课件提问】\n'
          '${excerpt.isEmpty ? '' : '原内容：$excerpt\n'}要求：$text';
      setState(clearPick);
      // Omit the write revision: a question must not authorize an Agent edit.
      await widget.onPickedAsk!(widget.threadId!, question, {
        'artifact_id': widget.id,
        'artifact_type': 'interactive_courseware',
        'base_version_no': widget.version,
        if (anchor != null) 'target_anchor_id': anchor,
      });
    }
  }

  @override
  void dispose() {
    instruction.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(InteractiveStage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.threadId != widget.threadId ||
        oldWidget.html != widget.html ||
        oldWidget.id != widget.id ||
        oldWidget.version != widget.version ||
        (oldWidget.onPickedRevision == null) !=
            (widget.onPickedRevision == null) ||
        (oldWidget.onPickedAsk == null) != (widget.onPickedAsk == null)) {
      generation++;
      clearPick();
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
                ...values,
              });
  }

  @override
  Widget build(BuildContext context) => Column(children: [
        if ((canAsk || widget.onPickedRevision != null) && selection == null)
          TextButton.icon(
              key: pickButton,
              onPressed: picker == null ? startPick : () => setState(clearPick),
              icon: Icon(picker == null ? Icons.touch_app : Icons.close),
              label: Text(picker != null
                  ? '取消点选'
                  : canAsk
                      ? '点选提问'
                      : '点选修订')),
        MathStageHost(
            key: ValueKey(('stage', generation)),
            html: widget.html,
            reader: reader,
            picker: picker,
            surface: widget.surface,
            onStageFailed: () => setState(clearPick),
            summary: widget.summary,
            screenshot: widget.screenshot),
        if (selection case final picked?)
          Column(key: pickedPanel, children: [
            Row(children: [
              Expanded(
                  child: Text(
                      '已选：${picked.text.isEmpty ? '课件中的这部分' : picked.text}',
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis)),
              TextButton(onPressed: startPick, child: const Text('重新点选')),
              IconButton(
                  tooltip: '移除选中区块',
                  onPressed: () {
                    setState(clearPick);
                    reveal(pickButton);
                  },
                  icon: const Icon(Icons.close)),
            ]),
            if (picked.anchor == null && widget.onPickedRevision != null)
              Text(
                  canAsk ? '这里暂时只能提问。想修改，请重新点选其他内容。' : '这里暂时不能单独修改，请重新点选其他内容。'),
            if (canAsk ||
                (picked.anchor != null && widget.onPickedRevision != null))
              TextField(
                  controller: instruction,
                  maxLength: 1200,
                  maxLines: 2,
                  decoration: InputDecoration(
                      hintText: picked.anchor != null &&
                              widget.onPickedRevision != null
                          ? canAsk
                              ? '输入问题或修改要求'
                              : '输入修改要求'
                          : '输入问题')),
            Wrap(spacing: 8, children: [
              if (canAsk)
                FilledButton(
                    onPressed: () => submit(picked, revise: false),
                    child: const Text('仅追问')),
              if (picked.anchor != null && widget.onPickedRevision != null)
                OutlinedButton(
                    onPressed: () => submit(picked, revise: true),
                    child: const Text('修订选中区块')),
            ]),
          ])
        else if (picker == null &&
            widget.onAsk != null &&
            widget.threadId != null)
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
