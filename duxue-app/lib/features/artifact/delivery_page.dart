import 'dart:async';
import 'interactive_stage.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';
import '../../core/api/models/artifact_delivery.dart';
import '../../core/api/models/courseware_problem.dart';
import 'courseware_problem_card.dart';
import '../../providers.dart';

class DeliveryButton extends StatelessWidget {
  const DeliveryButton(
      {super.key,
      required this.id,
      required this.version,
      this.problem,
      this.present = false,
      this.study = false});
  final String id;
  final int version;
  final bool present, study;
  final CoursewareProblem? problem;
  @override
  Widget build(BuildContext context) {
    void open() {
      Navigator.push(
          context,
          MaterialPageRoute(
              builder: (_) => DeliveryPage(
                  id: id, version: version, study: study, problem: problem)));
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
      this.problem,
      this.stageControls,
      this.threadId,
      this.onAsk});
  final String? threadId;
  final CoursewareProblem? problem;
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
  String? approvedStage;
  bool comparing = false;
  bool hasStaticAlternative = false;

  @override
  void didUpdateWidget(DeliveryPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.id != oldWidget.id ||
        widget.version != oldWidget.version ||
        widget.stage != oldWidget.stage ||
        widget.study != oldWidget.study) {
      change(initial);
    }
  }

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
        approvedStage = null;
        comparing = false;
        if (!widget.study && request.interactive) request = initial;
        sharing = false;
      });
    }
  }

  Future<void> load() async {
    timer?.cancel();
    final token = ++epoch;
    try {
      final next = await ref.read(apiProvider).delivery(request);
      if (!mounted || token != epoch) return;
      setState(() {
        if (request.previewStage &&
            (next.stageId != view?.stageId || next.html != view?.html)) {
          approvedStage = null;
        }
        selected.retainAll(next.items.map((item) => item.id));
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
          comparing = false;
          approvedStage = null;
        });
      }
    }
  }

  void change(DeliveryRequest next) {
    timer?.cancel();
    setState(() {
      hasStaticAlternative =
          next.previewStage && (view?.items.isNotEmpty ?? false);
      view = null;
      error = false;
      request = next;
      selected.clear();
      approvedStage = null;
      comparing = false;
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
    final review = request.mode == 'prepare' && !request.previewStage;
    final source = widget.problem;
    final problem = !widget.study &&
            doc != null &&
            source?.id == request.id &&
            source?.version == request.version
        ? source
        : null;
    return Scaffold(
        appBar: AppBar(
            title: Text(
                '${request.audience == "teacher" ? "教师用 · 请勿分发" : "学生用"} · v${request.version}'),
            actions: [
              if (problem != null)
                IconButton(
                    tooltip: comparing ? '收起原题' : '查看原题',
                    onPressed: () => setState(() => comparing = !comparing),
                    icon:
                        Icon(comparing ? Icons.close : Icons.article_outlined)),
              if (!review && !widget.study)
                TextButton(
                    onPressed: () => change(initial), child: const Text('返回复核'))
            ]),
        body: SafeArea(
            child: doc == null
                ? Center(
                    child: error
                        ? TextButton(
                            onPressed: () =>
                                change(request.interactive ? initial : request),
                            child: Text(!widget.study && request.interactive
                                ? '互动内容已变化或不可用，请重新复核'
                                : '无法核对版本或权限，重试'))
                        : const CircularProgressIndicator())
                : Column(children: [
                    if (comparing && problem != null)
                      ConstrainedBox(
                          constraints: BoxConstraints(
                              maxHeight:
                                  MediaQuery.sizeOf(context).height * .36),
                          child: SingleChildScrollView(
                              primary: false,
                              child: CoursewareProblemCard(problem,
                                  comparing: true))),
                    Expanded(
                        key: ObjectKey(request),
                        child: ListView(
                            key: ObjectKey(request),
                            padding: const EdgeInsets.all(16),
                            children: [
                              if (widget.stageControls case final controls?)
                                controls,
                              Text(doc.title,
                                  style:
                                      Theme.of(context).textTheme.titleLarge),
                              if (doc.html case final String html)
                                InteractiveStage(
                                    html: html,
                                    teaching: doc.teaching,
                                    id: request.id,
                                    version: request.version,
                                    threadId: widget.threadId,
                                    onAsk: widget.onAsk),
                              for (final warning in doc.warnings) Text(warning),
                              if (review && doc.stageAvailable)
                                FilledButton.tonal(
                                    onPressed: () => change(DeliveryRequest(
                                        widget.id, widget.version,
                                        previewStage: true)),
                                    child: const Text('复核互动演示')),
                              if (request.previewStage &&
                                  doc.stageId != null) ...[
                                const Text(
                                    '请检查所有互动状态，包括隐藏答案、姓名和批注。批准后将展示整份互动内容，不包含静态片段。'),
                                if (approvedStage == doc.stageId) ...[
                                  const Text('已批准整份互动演示'),
                                  FilledButton(
                                      onPressed: () {
                                        if (view?.stageId != doc.stageId ||
                                            approvedStage != doc.stageId) {
                                          return;
                                        }
                                        change(DeliveryRequest(
                                            widget.id, widget.version,
                                            mode: 'present',
                                            audience: 'student',
                                            stageId: approvedStage));
                                      },
                                      child: const Text('开始授课')),
                                ] else
                                  FilledButton(
                                      onPressed: () {
                                        if (view?.stageId == doc.stageId &&
                                            view?.html == doc.html) {
                                          setState(() =>
                                              approvedStage = doc.stageId);
                                        }
                                      },
                                      child: const Text('批准整份互动演示')),
                                if (hasStaticAlternative)
                                  TextButton(
                                      onPressed: () => change(initial),
                                      child: const Text('改用静态片段')),
                              ],
                              if (review && doc.items.isNotEmpty)
                                const Text('仅勾选可公开的片段。请逐项检查姓名、作答、答案和批注。'),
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
                                      padding: const EdgeInsets.symmetric(
                                          vertical: 8),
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
                                        onPressed: sharing
                                            ? null
                                            : () => share(format),
                                        child:
                                            Text('分享 ${format.toUpperCase()}')),
                            ]))
                  ])));
  }
}
