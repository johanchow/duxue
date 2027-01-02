import 'dart:async';
import 'package:flutter/material.dart';
import 'stage_narration.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../providers.dart';
import '../../shared/renderers/math_stage_host.dart';
import '../../shared/voice_composer.dart';

class StageReply {
  const StageReply(this.text, {this.read, this.stop, this.autoRead = false});
  final String text;
  final Future<void> Function()? read, stop;
  final bool autoRead;
}

typedef StageAsk = Future<StageReply?> Function(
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
      this.teaching,
      this.onPickedAsk,
      this.onPickedRevision,
      this.surface,
      this.summary,
      this.screenshot});
  final String html, id;
  final int version;
  final String? threadId, summary, screenshot;
  final StageAsk? onAsk;
  final StageValues? teaching;
  final PickedAsk? onPickedAsk;
  final PickedRevision? onPickedRevision;
  final StageSurface? surface;

  @override
  ConsumerState<InteractiveStage> createState() => _InteractiveStageState();
}

class _InteractiveStageState extends ConsumerState<InteractiveStage>
    with WidgetsBindingObserver {
  var narration = GlobalKey<StageNarrationState>();
  StageReply? reply;
  bool asking = false;
  int audioGeneration = 0;
  bool foreground = true;
  bool failed = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    reader.onInteraction = interrupt;
  }

  Future<void> stopReply() async {
    audioGeneration++;
    await reply?.stop?.call();
  }

  Future<void> interrupt({bool askingQuestion = false}) async {
    final player = narration.currentState;
    if (askingQuestion && widget.teaching != null && player?.playing != true) {
      unawaited(reader.control({'op': 'pause'}));
    }
    final stopping = player?.pause();
    await stopReply();
    await stopping;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    foreground = state == AppLifecycleState.resumed;
    if (!foreground) unawaited(interrupt());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (ModalRoute.of(context)?.isCurrent == false) unawaited(interrupt());
  }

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
    unawaited(interrupt());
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
    WidgetsBinding.instance.removeObserver(this);
    reader.onInteraction = null;
    unawaited(stopReply());
    instruction.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(InteractiveStage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.onAsk != null && widget.onAsk == null) unawaited(interrupt());
    if (oldWidget.threadId != widget.threadId ||
        oldWidget.html != widget.html ||
        oldWidget.id != widget.id ||
        oldWidget.version != widget.version ||
        (oldWidget.onPickedRevision == null) !=
            (widget.onPickedRevision == null) ||
        (oldWidget.onPickedAsk == null) != (widget.onPickedAsk == null)) {
      unawaited(stopReply());
      reply = null;
      asking = failed = false;
      narration = GlobalKey<StageNarrationState>();
      generation++;
      clearPick();
      reader.cancel();
      capture = null;
    }
  }

  Future<void> typeQuestion() async {
    final token = generation;
    final stopped = interrupt(askingQuestion: true);
    final snapshot = reader.read();
    await stopped;
    if (!mounted || generation != token) return;
    var draft = '';
    final question = await showDialog<String>(
        context: context,
        builder: (ctx) => AlertDialog(
                title: const Text('问问当前画面'),
                content: TextField(
                    autofocus: true,
                    maxLength: 1200,
                    maxLines: 3,
                    onChanged: (value) => draft = value,
                    decoration: const InputDecoration(hintText: '哪里还不明白？')),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(ctx),
                      child: const Text('取消')),
                  FilledButton(
                      onPressed: () {
                        if (draft.trim().isNotEmpty) {
                          Navigator.pop(ctx, draft.trim());
                        }
                      },
                      child: const Text('发送')),
                ]));
    if (question == null || !mounted || generation != token) return;
    capture = snapshot;
    await ask(question);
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
    if (asking || widget.onAsk == null || widget.threadId == null) return;
    final thread = widget.threadId!;
    final audio = audioGeneration;
    setState(() {
      asking = true;
      reply = null;
    });
    try {
      final answer = await widget.onAsk!(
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
      if (!mounted || token != generation) return;
      setState(() => reply = answer);
      if (audio == audioGeneration &&
          foreground &&
          ModalRoute.of(context)?.isCurrent != false &&
          answer?.autoRead == true) {
        unawaited(answer?.read?.call());
      }
    } finally {
      if (mounted && token == generation) setState(() => asking = false);
    }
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
        if (widget.teaching != null && !failed)
          IgnorePointer(
              ignoring: picker != null || asking,
              child: StageNarration(
                  key: narration,
                  plan: widget.teaching!,
                  reader: reader,
                  beforePlay: stopReply)),
        MathStageHost(
            key: ValueKey(('stage', generation)),
            html: widget.html,
            reader: reader,
            picker: picker,
            surface: widget.surface,
            onStageFailed: () {
              unawaited(interrupt());
              setState(() {
                failed = true;
                clearPick();
              });
            },
            summary: widget.summary,
            screenshot: widget.screenshot),
        if (asking) const LinearProgressIndicator(),
        if (reply case final answer?) ...[
          SelectableText(answer.text),
          if (answer.read != null)
            Wrap(children: [
              TextButton(
                  onPressed: () async {
                    final token = ++audioGeneration;
                    await narration.currentState?.pause();
                    if (mounted && foreground && token == audioGeneration) {
                      await answer.read!();
                    }
                  },
                  child: const Text('朗读回答')),
              TextButton(onPressed: interrupt, child: const Text('停止朗读')),
            ]),
        ],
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
        else if (!asking &&
            picker == null &&
            widget.onAsk != null &&
            widget.threadId != null) ...[
          TextButton.icon(
              onPressed: typeQuestion,
              icon: const Icon(Icons.keyboard),
              label: const Text('打字追问')),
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
                final stopped = interrupt(askingQuestion: true);
                capture = reader.read();
                await stopped;
              },
              onRecordingCancelled: () {
                capture = null;
                reader.cancel();
              },
              onVoiceFinal: ask),
        ],
      ]);
}
