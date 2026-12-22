import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:record/record.dart';
import '../core/live_talk.dart';
import 'live_talk_room.dart';

class LiveTalkPage extends StatefulWidget {
  const LiveTalkPage({super.key, required this.api});
  final LiveTalkApi api;
  @override
  State<LiveTalkPage> createState() => _LiveTalkPageState();
}

class _LiveTalkPageState extends State<LiveTalkPage> {
  final goal = TextEditingController(), input = TextEditingController();
  final answer = TextEditingController(), background = TextEditingController();
  int minutes = 15;
  double speechRate = 1.0;
  bool dataReady = false;
  bool includeContext = false;
  List<Map<String, dynamic>>? reports;
  final saved = <String>{};
  final board = TalkBoard();
  bool busy = false,
      review = false,
      muted = false,
      speaker = false,
      showCaption = false,
      connected = false;
  String? activeId, error;
  String caption = '';
  Map<String, dynamic>? talk;
  Timer? timer, controlTimer, callTimer, localSilence, agentSilence;
  bool agentTalking = false, localTalking = false;
  bool captionBoard = false;
  bool manual = false, speaking = false, changing = false;

  Future<void> changeMode() async {
    setState(() => changing = true);
    controlTimer = Timer(const Duration(seconds: 5), () {
      if (mounted) {
        setState(() {
          changing = false;
          error = '未收到发言模式确认，请重试。';
        });
      }
    });
    await liveTalkChannel.invokeMethod<void>('manual', !manual);
  }

  @override
  void initState() {
    super.initState();
    liveTalkChannel.setMethodCallHandler((call) async {
      if (!mounted || activeId == null) return;
      switch (call.method) {
        case 'agentVolume':
          agentSilence?.cancel();
          if (!agentTalking) setState(() => agentTalking = true);
          agentSilence = Timer(const Duration(milliseconds: 480), () {
            if (mounted) setState(() => agentTalking = false);
          });
        case 'localVolume':
        case 'localSpeech':
          localSilence?.cancel();
          if (call.arguments == false) {
            setState(() => localTalking = false);
          } else {
            if (!localTalking) setState(() => localTalking = true);
            localSilence = Timer(const Duration(milliseconds: 480), () {
              if (mounted) setState(() => localTalking = false);
            });
          }
        case 'manual':
          controlTimer?.cancel();
          setState(() {
            manual = call.arguments == 'true';
            changing = false;
            if (!manual) speaking = false;
          });
        case 'connected':
          setState(() => connected = true);
        case 'dataReady':
          setState(() => dataReady = true);
        case 'ended':
          await finish();
        case 'error':
          setState(() => error = '连接中断，请检查网络与麦克风。');
          await finish();
        case 'caption':
          final data = call.arguments;
          if (data is Map) {
            setState(() => caption =
                captionBoard ? board.caption(data) : data['text'] as String);
          }
        case 'message':
          if (board.receive(call.arguments)) setState(() {});
      }
    });
  }

  @override
  void dispose() {
    timer?.cancel();
    localSilence?.cancel();
    agentSilence?.cancel();
    callTimer?.cancel();
    controlTimer?.cancel();
    liveTalkChannel.setMethodCallHandler(null);
    final id = activeId;
    activeId = null;
    if (id != null) {
      unawaited(liveTalkChannel.invokeMethod<void>('end').catchError((_) {}));
      unawaited(widget.api.end(id).then<void>((_) {}, onError: (_) {}));
    }
    goal.dispose();
    answer.dispose();
    background.dispose();
    input.dispose();
    super.dispose();
  }

  Future<void> run(Future<void> Function() task) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await task();
    } catch (e) {
      if (mounted) {
        if (e is DioException &&
            e.response?.statusCode == 409 &&
            activeId == null &&
            talk?['status'] != 'ended') {
          setState(() {
            resetPlan();
            error = '对谈状态已变化，请重新预览。';
          });
          return;
        }
        setState(() => error =
            e is DioException && e.response?.statusCode == 503
                ? '实时对谈暂时不可用。'
                : '操作未完成，请检查网络和麦克风权限。');
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> prepare() async {
    final result = talk != null && answer.text.trim().isNotEmpty
        ? await widget.api.answer(talk!['session_id'] as String,
            talk!['revision'] as int, answer.text.trim())
        : await widget.api.prepare(goal.text.trim(), review,
            minutes: minutes,
            speechRate: speechRate,
            background: background.text,
            includeContext: includeContext);
    if (mounted) {
      setState(() {
        talk = result;
        final rate = result['speech_rate'];
        if (rate is num && liveTalkRates.contains(rate)) {
          speechRate = rate.toDouble();
        }
        answer.clear();
      });
    }
  }

  Future<void> join() async {
    final recorder = AudioRecorder();
    try {
      if (!await recorder.hasPermission()) throw StateError('microphone');
    } finally {
      await recorder.dispose();
    }
    if (!mounted) return;
    final id = talk!['session_id'] as String;
    final api = widget.api;
    final room = await api.join(id, talk!['revision'] as int);
    if (!mounted) {
      await api.end(id);
      return;
    }
    activeId = id;
    callTimer = Timer(Duration(minutes: minutes), finish);
    try {
      captionBoard = room.remove('board_protocol') == 'caption_v1';
      await liveTalkChannel.invokeMethod<void>('join', room);
    } catch (_) {
      if (mounted) await finish();
      rethrow;
    }
  }

  Future<void> finish() async {
    final id = activeId;
    if (id == null) return;
    activeId = null;
    localSilence?.cancel();
    agentSilence?.cancel();
    callTimer?.cancel();
    controlTimer?.cancel();
    final api = widget.api;
    await liveTalkChannel.invokeMethod<void>('end').catchError((_) {});
    try {
      final result = await api.end(id);
      if (!mounted) return;
      setState(() => talk = result);
      poll(id);
    } catch (_) {
      if (mounted) {
        setState(() {
          talk = {'status': 'ended'};
          error = '未确认挂断，服务端将尝试清理。';
        });
      }
    }
  }

  void poll(String id) {
    if (!['pending', 'processing'].contains(talk?['review_status'])) return;
    timer = Timer(const Duration(seconds: 4), () async {
      try {
        final result = await widget.api.status(id);
        if (!mounted) return;
        setState(() {
          talk = result;
          error = null;
        });
        poll(id);
      } catch (_) {
        if (mounted) {
          setState(() => error = '暂未获取到复盘。');
          poll(id);
        }
      }
    });
  }

  Future<void> send() async {
    final text = input.text.trim();
    if (text.isEmpty) return;
    if (!await widget.api.send(activeId!, text)) {
      throw StateError('unknown delivery');
    }
    if (!mounted) return;
    setState(() {
      board.messages.add('我　$text');
      input.clear();
    });
  }

  void resetPlan() {
    talk = null;
    answer.clear();
  }

  Widget saveButton(String id) => TextButton(
      onPressed: busy || saved.contains(id)
          ? null
          : () => run(() async {
                await widget.api.saveReport(id);
                if (mounted) setState(() => saved.add(id));
              }),
      child: Text(saved.contains(id) ? '报告已保存' : '保存复盘报告'));

  @override
  Widget build(BuildContext context) {
    final updating = talk != null && answer.text.trim().isNotEmpty;
    final ready = talk?['status'] == 'ready';
    final ended = talk?['status'] == 'ended';
    if (activeId != null && !ended) {
      final local = localTalking && !muted && (!manual || speaking);
      return LiveTalkRoom(
        connected: connected,
        agentTalking: agentTalking,
        localTalking: local,
        messages: board.messages,
        caption: showCaption ? caption : '',
        error: error,
        controls: Wrap(
            alignment: WrapAlignment.center,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              DecoratedBox(
                  decoration: BoxDecoration(
                      color: local && !muted
                          ? const Color(0xff13625c)
                          : Colors.transparent,
                      shape: BoxShape.circle),
                  child: IconButton(
                      color: local ? LiveTalkRoom.mint : Colors.white,
                      tooltip: muted ? '开麦' : '静音',
                      icon: Icon(muted ? Icons.mic_off : Icons.mic),
                      onPressed: () => run(() async {
                            await liveTalkChannel.invokeMethod<void>(
                                'mute', !muted);
                            muted = !muted;
                          }))),
              LiveTalkRateButton(
                  initialRate: speechRate, ready: connected && dataReady),
              IconButton(
                  color: Colors.white,
                  tooltip: '扬声器',
                  icon: Icon(speaker ? Icons.volume_up : Icons.hearing),
                  onPressed: () => run(() async {
                        await liveTalkChannel.invokeMethod<void>(
                            'speaker', !speaker);
                        speaker = !speaker;
                      })),
              IconButton(
                  color: showCaption ? LiveTalkRoom.mint : Colors.white,
                  tooltip: '字幕',
                  icon: const Icon(Icons.subtitles),
                  onPressed: () => setState(() => showCaption = !showCaption)),
              IconButton(
                  tooltip: '挂断',
                  color: Colors.red,
                  icon: const Icon(Icons.call_end),
                  onPressed: finish),
              if (connected)
                TextButton(
                    onPressed: speaking || changing || busy
                        ? null
                        : () => run(changeMode),
                    style: TextButton.styleFrom(
                        foregroundColor:
                            manual ? LiveTalkRoom.mint : Colors.white),
                    child: Text(changing ? '等待确认…' : '手动控制发言',
                        style: const TextStyle(fontSize: 12))),
              if (manual)
                FilledButton(
                  onPressed: busy || changing || muted
                      ? null
                      : () => run(() async {
                            await liveTalkChannel.invokeMethod<void>(
                                speaking ? 'finishTurn' : 'beginTurn');
                            speaking = !speaking;
                          }),
                  child: Text(speaking ? '我讲完了' : '开始发言'),
                ),
            ]),
        composer: TextField(
            controller: input,
            enabled: connected && !busy && !speaking,
            maxLength: 1500,
            decoration: InputDecoration(
                hintText: '用文字发言',
                counterText: '',
                suffixIcon: IconButton(
                    icon: const Icon(Icons.send),
                    onPressed: connected && !busy && !speaking
                        ? () => run(send)
                        : null))),
      );
    }
    return Scaffold(
        appBar: AppBar(title: const Text('实时对谈')),
        body: SafeArea(
            child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            if (error != null)
              Text(error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error)),
            if (ended) ...[
              const Text('对谈已结束'),
              if (review)
                SelectableText(talk?['review'] as String? ??
                    (['pending', 'processing'].contains(talk?['review_status'])
                        ? '正在准备复盘…'
                        : '暂无可用复盘')),
              if (talk?['review_status'] == 'complete')
                saveButton(talk!['session_id'] as String),
              if (review && talk?['review_status'] == 'failed')
                TextButton(
                    onPressed: busy
                        ? null
                        : () => run(() async {
                              final id = talk!['session_id'] as String;
                              final result = await widget.api.retryReview(id);
                              if (!mounted) return;
                              setState(() => talk = result);
                              poll(id);
                            }),
                    child: const Text('重试复盘')),
            ] else if (activeId == null) ...[
              TextField(
                  controller: goal,
                  maxLines: 5,
                  maxLength: 4000,
                  enabled: !busy,
                  onChanged: (_) => setState(resetPlan),
                  decoration: const InputDecoration(
                      hintText: '想怎么聊？例如，请扮演面试官，围绕我的项目经历追问。')),
              ListTile(
                title: const Text('AI 语速'),
                trailing: DropdownButton<double>(
                  value: speechRate,
                  items: [
                    for (final rate in liveTalkRates)
                      DropdownMenuItem(value: rate, child: Text('$rate×')),
                  ],
                  onChanged: busy
                      ? null
                      : (rate) {
                          if (rate == null || rate == speechRate) return;
                          setState(() {
                            speechRate = rate;
                            resetPlan();
                          });
                        },
                ),
              ),
              ExpansionTile(title: Text('时长与背景材料 · $minutes 分钟'), children: [
                DropdownButton<int>(
                    value: minutes,
                    items: List.generate(
                        15,
                        (i) => DropdownMenuItem(
                            value: i + 1, child: Text('最多 ${i + 1} 分钟'))),
                    onChanged: busy
                        ? null
                        : (v) => setState(() {
                              minutes = v!;
                              resetPlan();
                            })),
                TextField(
                    controller: background,
                    enabled: !busy,
                    maxLength: 8000,
                    maxLines: 3,
                    onChanged: (_) => setState(resetPlan),
                    decoration:
                        const InputDecoration(hintText: '可粘贴简历、讲稿或其他背景材料')),
                CheckboxListTile(
                    title: const Text('参考本对话中我最近的 4 条文字输入'),
                    value: includeContext,
                    onChanged: busy
                        ? null
                        : (v) => setState(() {
                              includeContext = v ?? false;
                              resetPlan();
                            })),
              ]),
              CheckboxListTile(
                  title: const Text('根据对谈转写生成复盘'),
                  value: review,
                  onChanged: busy
                      ? null
                      : (v) => setState(() {
                            review = v ?? false;
                            resetPlan();
                          })),
              const Text('最多 15 分钟。语音由阿里云实时处理，不录音。文字发言保存在本次对话中，开启复盘后会保存转写。'),
              if (talk != null)
                Padding(
                    padding: const EdgeInsets.symmetric(vertical: 18),
                    child: _PlanSummary(TalkPreview(talk!, review: review))),
              if (talk != null)
                TextField(
                    controller: answer,
                    maxLines: 2,
                    maxLength: 2000,
                    enabled: !busy,
                    onChanged: (_) => setState(() {}),
                    decoration: InputDecoration(
                        hintText: ready ? '补充或调整安排（可选）' : '回答上面的问题')),
              if (ready) const Text('目前会自动判断发言结束，长时间停顿时 AI 可能提前回应。'),
              if (talk?['voice_available'] == false)
                const Text('可以预览安排，语音服务尚未配置。'),
              FilledButton(
                  onPressed: busy ||
                          (ready &&
                              !updating &&
                              talk?['voice_available'] != true) ||
                          goal.text.trim().isEmpty ||
                          (!updating && talk?['status'] == 'clarify')
                      ? null
                      : () => run(ready && !updating ? join : prepare),
                  child: Text(busy
                      ? '请稍候…'
                      : updating || talk?['status'] == 'clarify'
                          ? '补充安排'
                          : ready
                              ? '开始对谈'
                              : '预览安排')),
              ExpansionTile(
                  title: const Text('本对话的复盘报告'),
                  onExpansionChanged: (open) {
                    if (open && reports == null) {
                      run(() async {
                        final items = await widget.api.reports();
                        if (mounted) setState(() => reports = items);
                      });
                    }
                  },
                  children: [
                    const Text('临时报告保留 7 天，保存后可在本对话中回看。'),
                    if (reports?.isEmpty == true) const Text('暂无报告'),
                    for (final item in reports ?? <Map<String, dynamic>>[])
                      ExpansionTile(
                          title: Text(item['title'] as String),
                          children: [
                            SelectableText(item['feedback'] as String),
                            if (item['saved'] != true)
                              saveButton(item['session_id'] as String),
                          ]),
                  ]),
            ]
          ],
        )));
  }
}

class _PlanSummary extends StatelessWidget {
  const _PlanSummary(this.plan);
  final TalkPreview plan;

  @override
  Widget build(BuildContext context) {
    final label = Theme.of(context).textTheme.titleSmall;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (plan.fallback.isNotEmpty) Text(plan.fallback),
      for (final field in plan.fields.entries)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(width: 80, child: Text(field.key, style: label)),
            Expanded(child: Text(field.value)),
          ]),
        ),
      if (plan.criteria.isNotEmpty) ...[
        Text('报告评价维度与标准', style: label),
        Text(plan.criteria),
      ],
    ]);
  }
}
