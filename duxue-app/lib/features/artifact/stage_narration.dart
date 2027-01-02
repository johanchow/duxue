import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_tts/flutter_tts.dart';
import '../../shared/renderers/math_stage_host.dart';

typedef StageStep = ({String id, int index});

/// Only the server-reviewed plan supplies speech. The frame confirms position.
class StageNarration extends StatefulWidget {
  const StageNarration(
      {super.key,
      required this.plan,
      required this.reader,
      required this.beforePlay});
  final StageValues plan;
  final StageReader reader;
  final Future<void> Function() beforePlay;
  @override
  StageNarrationState createState() => StageNarrationState();
}

class StageNarrationState extends State<StageNarration> {
  FlutterTts? _voice;
  int _generation = 0;
  bool playing = false, slow = false, error = false;
  StageStep? bookmark, next;
  Future<void> _stopping = Future.value();

  Future<void> pause() {
    _generation++;
    if (playing) {
      setState(() => playing = false);
      unawaited(widget.reader.control({'op': 'pause'}));
      _stopping = _stopVoice();
    }
    return _stopping;
  }

  Future<void> _stopVoice() async {
    try {
      await _voice?.stop();
    } catch (_) {/* Device speech unavailable. */}
  }

  @override
  void dispose() {
    _generation++;
    if (playing) unawaited(_stopVoice());
    super.dispose();
  }

  bool current(int token) =>
      mounted &&
      token == _generation &&
      ModalRoute.of(context)?.isCurrent != false;

  Future<void> play([StageStep? target]) async {
    if (playing) return;
    final token = ++_generation;
    setState(() {
      playing = true;
      error = false;
      next = null;
    });
    try {
      await _stopping;
      if (!current(token)) return;
      await widget.beforePlay();
      if (!current(token)) return;
      final questions = widget.plan['questions'] as Map;
      String text;
      StageStep? following;
      bool wait = false;
      final guides = widget.plan['guides'] as List?;
      if (questions.isEmpty && guides != null && guides.isNotEmpty) {
        final ack = await widget.reader.control({'op': 'guide'});
        text = guides[ack!['guide_index'] as int] as String;
        if (text.isEmpty) throw StateError('stage has no narration');
      } else if (questions.isEmpty) {
        text = widget.plan['intro'] as String;
        final ack =
            await widget.reader.control({'op': 'intro', 'caption': text});
        if (ack == null) throw StateError('intro changed');
      } else {
        if (target == null) {
          final pos = await widget.reader.control({'op': 'pause'});
          if (!current(token)) return;
          target = (
            id: pos!['subquestion_id'] as String,
            index: pos['current_step'] as int
          );
        }
        final steps = questions[target.id] as List;
        final step = steps[target.index] as Map;
        text = step['text'] as String;
        wait = step['wait'] == true;
        final ack = await widget.reader.control({
          'op': 'gotoStep',
          'subquestionId': target.id,
          'currentStep': target.index
        });
        if (!current(token)) return;
        if (ack?['subquestion_id'] != target.id ||
            ack?['current_step'] != target.index) {
          throw StateError('step mismatch');
        }
        bookmark = target;
        if (target.index + 1 < steps.length) {
          following = (id: target.id, index: target.index + 1);
        }
      }
      if (!current(token)) return;
      final voice = _voice ??= FlutterTts();
      await voice.awaitSpeakCompletion(true);
      if (!current(token)) return;
      await voice.setLanguage('zh-CN');
      if (!current(token)) return;
      await voice.setSpeechRate(slow ? 0.38 : 0.5);
      if (!current(token)) return;
      final result = await voice.speak(text);
      if (!current(token)) return;
      if (result != 1) throw StateError('speech failed');
      setState(() {
        playing = false;
        if (wait) next = following;
      });
      if (!wait && following != null) await play(following);
    } catch (_) {
      if (current(token)) {
        setState(() {
          playing = false;
          error = true;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final intro = (widget.plan['questions'] as Map).isEmpty &&
        (widget.plan['guides'] as List?)?.isNotEmpty != true;
    if (intro && widget.plan['intro'] == '') return const SizedBox.shrink();
    return Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
      FilledButton.tonalIcon(
          onPressed: playing ? pause : () => play(),
          icon: Icon(playing ? Icons.pause : Icons.volume_up),
          label: Text(playing
              ? '暂停'
              : intro
                  ? '朗读开场'
                  : bookmark == null
                      ? 'AI 给我讲'
                      : '讲当前步')),
      if (!playing && next != null)
        TextButton(onPressed: () => play(next), child: const Text('继续下一步')),
      if (!playing && bookmark != null)
        TextButton(onPressed: () => play(bookmark), child: const Text('回原步重讲')),
      TextButton(
          onPressed: playing ? null : () => setState(() => slow = !slow),
          child: Text(slow ? '恢复原速' : '慢一点')),
      if (error) const Text('当前画面暂时无法朗读，请手动操作。'),
    ]);
  }
}
