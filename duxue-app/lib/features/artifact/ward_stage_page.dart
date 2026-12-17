import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../providers.dart';
import '../../shared/voice_composer.dart';
import 'delivery_page.dart';
import 'interactive_stage.dart';

/// The transcript opens the current branch. Delivery always reads a pinned version.
class WardStagePage extends ConsumerStatefulWidget {
  const WardStagePage({super.key, required this.id, this.threadId, this.onAsk});
  final String id;
  final String? threadId;
  final StageAsk? onAsk;

  @override
  ConsumerState<WardStagePage> createState() => _WardStagePageState();
}

class _WardStagePageState extends ConsumerState<WardStagePage> {
  Map<String, dynamic>? work;
  bool busy = false, editing = false;
  String? error, commandId, lastRequest;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final data = await ref.read(apiProvider).wardArtifact(widget.id);
      if (mounted) {
        setState(() {
          work = data;
          error = null;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          work = null;
          error = '无法读取作品，点击重试';
        });
      }
    }
  }

  Future<void> change(String action, [String? text]) async {
    if (busy || work == null) return;
    final revision = work!['state_revision'] as int;
    final signature = '$revision/$action/$text';
    if (lastRequest != signature) {
      lastRequest = signature;
      commandId = DateTime.now().microsecondsSinceEpoch.toString();
    }
    setState(() {
      busy = true;
      error = null;
      editing = false;
    });
    try {
      final data = await ref.read(apiProvider).changeWardArtifact(widget.id, {
        'action': action,
        'command_id': commandId,
        'expected_revision': revision,
        if (text != null) 'instruction': text.trim(),
      });
      if (mounted) {
        setState(() {
          work = data;
          lastRequest = null;
        });
      }
    } catch (e) {
      if (!mounted) return;
      if (e is DioException && [404, 409].contains(e.response?.statusCode)) {
        await load();
      }
      if (mounted && work != null) setState(() => error = '本次操作未完成，请检查当前版本后重试');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = work;
    if (data == null) {
      return Scaffold(
          appBar: AppBar(),
          body: Center(
              child: error == null
                  ? const CircularProgressIndicator()
                  : TextButton(onPressed: load, child: Text(error!))));
    }
    final version = data['active_version'] as int;
    return DeliveryPage(
        key: ValueKey(version),
        id: widget.id,
        version: version,
        study: true,
        stage: true,
        threadId: widget.threadId,
        onAsk: !busy && !editing && data['source_thread_id'] == widget.threadId
            ? widget.onAsk
            : null,
        stageControls:
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(data['title'] as String,
              style: Theme.of(context).textTheme.titleMedium),
          Wrap(children: [
            if (data['saved'] != true)
              TextButton(
                  onPressed: busy ? null : () => change('save'),
                  child: const Text('保存到作品库')),
            TextButton(
                onPressed:
                    busy ? null : () => setState(() => editing = !editing),
                child: Text(editing ? '取消修改' : '改一改')),
            IconButton(
                tooltip: '撤销',
                onPressed: !busy && data['can_undo'] == true
                    ? () => change('undo')
                    : null,
                icon: const Icon(Icons.undo)),
            IconButton(
                tooltip: '重做',
                onPressed: !busy && data['can_redo'] == true
                    ? () => change('redo')
                    : null,
                icon: const Icon(Icons.redo)),
          ]),
          if (busy) const LinearProgressIndicator(),
          if (error != null) Text(error!),
          if (editing)
            VoiceComposer(
                baseUrl: apiBaseUrl,
                tokens: ref.read(tokenStorageProvider),
                telemetry: ref.read(telemetryProvider),
                threadId: widget.threadId,
                showImageAction: false,
                onPickImage: () async {},
                holdToTalkText: '按住说说想怎么改',
                onVoiceFinal: (text) => change('revise', text)),
        ]));
  }
}
