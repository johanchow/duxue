import 'dart:async';
import 'interactive_stage.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';
import '../../core/api/models/artifact_delivery.dart';
import '../../providers.dart';

class DeliveryButton extends StatelessWidget {
  const DeliveryButton(
      {super.key,
      required this.id,
      required this.version,
      this.present = false,
      this.study = false});
  final String id;
  final int version;
  final bool present, study;
  @override
  Widget build(BuildContext context) {
    void open() {
      Navigator.push(
          context,
          MaterialPageRoute(
              builder: (_) =>
                  DeliveryPage(id: id, version: version, study: study)));
    }

    if (present) {
      return TextButton.icon(
          onPressed: open,
          icon: const Icon(Icons.fullscreen),
          label: const Text('全屏授课'));
    }
    return IconButton(
        onPressed: open,
        tooltip: study ? '自学' : '授课与分发',
        icon: Icon(study ? Icons.menu_book : Icons.co_present));
  }
}

class DeliveryPage extends ConsumerStatefulWidget {
  const DeliveryPage(
      {super.key,
      required this.id,
      required this.version,
      this.study = false,
      this.stage = false,
      this.stageControls,
      this.threadId,
      this.onAsk});
  final String? threadId;
  final StageAsk? onAsk;
  final Widget? stageControls;
  final bool stage;
  final String id;
  final int version;
  final bool study;
  @override
  ConsumerState<DeliveryPage> createState() => _DeliveryState();
}

class _DeliveryState extends ConsumerState<DeliveryPage>
    with WidgetsBindingObserver {
  DeliveryRequest get initial => widget.study
      ? DeliveryRequest(widget.id, widget.version,
          mode: 'study', audience: 'student', stage: widget.stage)
      : DeliveryRequest(widget.id, widget.version);
  late DeliveryRequest request = initial;
  final selected = <String>{};
  DeliveryView? view;
  Timer? timer;
  int epoch = 0;
  bool error = false, sharing = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    load();
  }

  @override
  void dispose() {
    timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      load();
    } else {
      timer?.cancel();
      setState(() {
        epoch++;
        view = null;
        selected.clear();
        sharing = false;
      });
    }
  }

  Future<void> load() async {
    final token = ++epoch;
    try {
      final next = await ref.read(apiProvider).delivery(request);
      if (!mounted || token != epoch) return;
      setState(() {
        view = next;
        error = false;
      });
      timer = Timer(const Duration(seconds: 30), load);
    } catch (_) {
      if (mounted && token == epoch) {
        setState(() {
          view = null;
          error = true;
          selected.clear();
        });
      }
    }
  }

  void change(DeliveryRequest next) {
    timer?.cancel();
    setState(() {
      view = null;
      error = false;
      request = next;
      selected.clear();
      sharing = false;
    });
    load();
  }

  void preview(String mode, {String audience = 'student', int reveal = 0}) {
    change(DeliveryRequest(widget.id, widget.version,
        mode: mode,
        audience: audience,
        approved: audience == 'teacher'
            ? const []
            : reveal > 0
                ? request.approved
                : selected.toList(),
        reveal: reveal));
  }

  Future<void> share(String format) async {
    final current = request;
    setState(() => sharing = true);
    try {
      final bytes = await ref.read(apiProvider).exportDelivery(current, format);
      if (!mounted || current != request || view == null) return;
      final box = context.findRenderObject() as RenderBox;
      await SharePlus.instance.share(ShareParams(files: [
        XFile.fromData(bytes,
            mimeType: format == 'pdf' ? 'application/pdf' : 'image/png')
      ], fileNameOverrides: [
        '${current.audience == "teacher" ? "教师用" : "学习材料"}-v${current.version}.$format'
      ], sharePositionOrigin: box.localToGlobal(Offset.zero) & box.size));
    } catch (_) {
      if (mounted && current == request) change(current);
    } finally {
      if (mounted && current == request) setState(() => sharing = false);
    }
  }

  Widget content(DeliveryBlock item) {
    if (item.image != null) {
      return Image.memory(item.image!, excludeFromSemantics: true);
    }
    if (item.text != null) {
      return Text(item.text!,
          style: TextStyle(
              fontSize: request.mode == 'present' ? 24 : 17, height: 1.6));
    }
    return const SizedBox(
        height: 100,
        child: Align(alignment: Alignment.bottomCenter, child: Divider()));
  }

  @override
  Widget build(BuildContext context) {
    final doc = view;
    final review = request.mode == 'prepare';
    return Scaffold(
        appBar: AppBar(
            title: Text(
                '${request.audience == "teacher" ? "教师用 · 请勿分发" : "学生用"} · v${request.version}'),
            actions: [
              if (!review && !widget.study)
                TextButton(
                    onPressed: () => change(initial), child: const Text('返回复核'))
            ]),
        body: SafeArea(
            child: doc == null
                ? Center(
                    child: error
                        ? TextButton(
                            onPressed: () => change(request),
                            child: const Text('无法核对版本或权限，重试'))
                        : const CircularProgressIndicator())
                : ListView(
                    key: ObjectKey(request),
                    padding: const EdgeInsets.all(16),
                    children: [
                        if (widget.stageControls case final controls?) controls,
                        Text(doc.title,
                            style: Theme.of(context).textTheme.titleLarge),
                        if (doc.html case final String html)
                          InteractiveStage(
                              html: html,
                              id: request.id,
                              version: request.version,
                              threadId: widget.threadId,
                              onAsk: widget.onAsk),
                        for (final warning in doc.warnings) Text(warning),
                        if (review) const Text('仅勾选可公开的片段。请逐项检查姓名、作答、答案和批注。'),
                        for (final item in doc.items)
                          if (review)
                            CheckboxListTile(
                                title: content(item),
                                value: selected.contains(item.id),
                                onChanged: (on) => setState(() {
                                      if (on == true) {
                                        selected.add(item.id!);
                                      } else {
                                        selected.remove(item.id);
                                      }
                                    }))
                          else
                            Padding(
                                padding:
                                    const EdgeInsets.symmetric(vertical: 8),
                                child: content(item)),
                        if (review && doc.items.isNotEmpty)
                          Wrap(children: [
                            for (final entry in const {
                              'present': '开始授课',
                              'study': '自学预览',
                              'print': '学生打印预览'
                            }.entries)
                              TextButton(
                                  onPressed: selected.isEmpty
                                      ? null
                                      : () => preview(entry.key),
                                  child: Text(entry.value)),
                            TextButton(
                                onPressed: () =>
                                    preview('print', audience: 'teacher'),
                                child: const Text('教师打印预览')),
                          ]),
                        if (request.mode == 'present' &&
                            doc.actions.contains('reveal_next'))
                          FilledButton(
                              onPressed: () => preview('present',
                                  reveal: request.reveal + 1),
                              child: const Text('展示下一步')),
                        if (request.mode == 'print')
                          for (final format in ['pdf', 'png'])
                            if (doc.actions.contains('export_$format'))
                              TextButton(
                                  onPressed:
                                      sharing ? null : () => share(format),
                                  child: Text('分享 ${format.toUpperCase()}')),
                      ])));
  }
}
