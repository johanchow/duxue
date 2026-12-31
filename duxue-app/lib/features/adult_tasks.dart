import 'dart:async';

import 'package:flutter/material.dart';
import 'package:uuid/uuid.dart';

import '../core/api_client.dart';

typedef _Item = Map<String, dynamic>;

class AdultTasks extends StatefulWidget {
  const AdultTasks({super.key, required this.api, this.threadId, this.preview});
  final ApiClient api;
  final String? threadId;
  final Map<String, dynamic>? preview;

  @override
  State<AdultTasks> createState() => _AdultTasksState();
}

class _AdultTasksState extends State<AdultTasks> {
  final input = TextEditingController();
  late final Timer timer;
  final scroll = ScrollController();
  _Item? preview, editing;
  List<_Item> tasks = [], runs = [];
  bool busy = false;
  String? error;
  int generation = 0;

  @override
  void initState() {
    super.initState();
    preview = widget.preview;
    input.text = preview?['original'] ?? '';
    refresh();
    timer = Timer.periodic(const Duration(seconds: 8), (_) => refresh());
  }

  @override
  void dispose() {
    timer.cancel();
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  Future<void> refresh() async {
    final current = ++generation;
    try {
      final response = await widget.api.dio.get('/v1/tasks');
      if (!mounted || generation != current) return;
      setState(() {
        tasks = List<_Item>.from(response.data['tasks']);
        runs = List<_Item>.from(response.data['runs']);
      });
    } catch (_) {
      if (mounted && current == generation) setState(() => error = '暂时无法读取任务');
    }
  }

  Future<void> perform(Future<void> Function() action) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
      if (mounted) await refresh();
    } catch (_) {
      if (mounted) setState(() => error = '操作未完成，请刷新或重新预览任务');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void clear() {
    input.clear();
    setState(() {
      editing = null;
      preview = null;
    });
  }

  Future<void> propose() async {
    final response = await widget.api.dio.post('/v1/tasks/preview', data: {
      'instruction': input.text.trim(),
      'thread_id':
          editing == null ? widget.threadId : editing!['plan']['thread_id'],
    });
    if (mounted) setState(() => preview = response.data);
  }

  Future<void> confirm() async {
    final body = {'proposal': preview!['proposal']};
    if (editing == null) {
      await widget.api.dio.post('/v1/tasks',
          data: {...body, 'command_id': preview!['command_id']});
    } else {
      await widget.api.dio.patch('/v1/tasks/${editing!['id']}',
          data: {...body, 'action': 'edit', 'revision': editing!['revision']});
    }
    if (mounted) clear();
  }

  Widget button(String label, Future<void> Function() action) => TextButton(
      onPressed: busy ? null : () => perform(action), child: Text(label));

  String timing(_Item? schedule) {
    if (schedule == null) return '立即后台执行';
    final days =
        (schedule['weekdays'] as List).map((day) => '日一二三四五六'[day]).join('、');
    final repeat = switch (schedule['frequency']) {
      'daily' => '每天',
      'weekly' => '每周$days',
      _ => schedule['on'],
    };
    return "$repeat ${schedule['at'].substring(0, 5)} · ${schedule['timezone']}";
  }

  static const states = {
    'active': '已开启',
    'paused': '已暂停',
    'auto_paused': '自动暂停',
    'completed': '已结束',
    'running': '执行中',
    'queued': '排队中',
    'partial': '部分完成',
    'succeeded': '已完成',
    'failed': '失败',
    'cancelled': '已取消',
    'skipped': '无新增'
  };

  Widget task(_Item item) {
    final path = '/v1/tasks/${item['id']}';
    Future<void> change(String action) async {
      await widget.api.dio
          .patch(path, data: {'action': action, 'revision': item['revision']});
    }

    final active = item['status'] == 'active';
    return Card(
        child: ListTile(
      title: Text(item['plan']['instruction']),
      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text("${states[item['status']]} · ${timing(item['plan']['schedule'])}"),
        if (item['next_run_at'] != null)
          Text("下次执行 ${DateTime.parse(item['next_run_at']).toLocal()}"),
        Wrap(children: [
          button('试跑', () async {
            await widget.api.dio.post('$path/run-now',
                queryParameters: {'command_id': const Uuid().v4()});
          }),
          if (item['status'] != 'completed') ...[
            button(active ? '暂停' : '恢复',
                () => change(active ? 'pause' : 'resume')),
            TextButton(
                onPressed: busy
                    ? null
                    : () {
                        setState(() {
                          editing = item;
                          preview = null;
                          input.text = item['plan']['instruction'];
                        });
                        scroll.jumpTo(0);
                      },
                child: const Text('修改')),
          ],
          button('归档', () => change('archive')),
        ]),
      ]),
    ));
  }

  Widget run(_Item item) {
    final result = item['result'];
    final path = '/v1/task-runs/${item['id']}';
    Future<void> read() async {
      await widget.api.dio.post('$path/read');
    }

    return Card(
        child: ListTile(
            title: Text(item['plan']['instruction']),
            subtitle: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                    "${item['trigger'] == 'trial' ? '试跑 · ' : ''}${states[item['status']]} · ${DateTime.parse(item['created_at']).toLocal()}"),
                if (result['content'] != null)
                  Text("待复核 · ${result['content']}",
                      maxLines: 4, overflow: TextOverflow.ellipsis),
                for (final missing in result['missing'] ?? []) Text(missing),
                if (result['error'] != null)
                  Text(result['error'] == 'auth_revoked' ? '请检查授权' : '执行未完成'),
                Wrap(children: [
                  if (result['thread_id'] != null)
                    button('打开结果并续聊', () async {
                      await read();
                      if (mounted) Navigator.pop(context, result['thread_id']);
                    }),
                  if (item['finished_at'] == null)
                    button('取消执行', () async {
                      await widget.api.dio.post('$path/cancel');
                    })
                  else if (item['read_at'] == null)
                    button('标为已读', read),
                ]),
              ],
            )));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('任务'), actions: [
          IconButton(
              onPressed: refresh,
              icon: const Icon(Icons.refresh),
              tooltip: '刷新')
        ]),
        body: ListView(
            controller: scroll,
            padding: const EdgeInsets.all(16),
            children: [
              TextField(
                  controller: input,
                  enabled: !busy,
                  maxLines: 3,
                  maxLength: 1800,
                  onChanged: (_) => setState(() => preview = null),
                  decoration: const InputDecoration(
                      labelText: '任务要求',
                      hintText: '每周五下午四点整理一篇时评并设计两个讨论题',
                      border: OutlineInputBorder())),
              Wrap(children: [
                button(editing == null ? '预览任务' : '预览修改', propose),
                if (preview != null || editing != null)
                  TextButton(
                      onPressed: busy ? null : clear, child: const Text('取消'))
              ]),
              if (busy) const LinearProgressIndicator(),
              if (error != null) Text(error!),
              if (preview case final p?) ...[
                Text(p['content']),
                for (final goal in p['accepted'] ?? []) Text('✓ $goal'),
                for (final item in p['excluded'] ?? [])
                  Text("无法执行「${item['goal']}」 · ${item['reason']}"),
                if (p['proposal'] != null) ...[
                  Text(timing(p['schedule'])),
                  if (p['next_run_at'] != null)
                    Text("下次执行 ${DateTime.parse(p['next_run_at']).toLocal()}"),
                  button('确认执行以上可用事项', confirm),
                ]
              ],
              const Divider(),
              const Text('定时安排'),
              if (tasks.isEmpty) const Text('还没有定时任务'),
              ...tasks.map(task),
              const Divider(),
              const Text('最近执行'),
              if (runs.isEmpty) const Text('还没有执行记录'),
              ...runs.map(run),
            ]),
      );
}
