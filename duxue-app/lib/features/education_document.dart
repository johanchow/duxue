import 'artifact/delivery_page.dart';
import 'material_picker.dart';
import 'package:gal/gal.dart';
import 'package:dio/dio.dart';
import '../core/api/models/artifact_ref.dart';
import 'artifact_destination.dart';
import 'dart:io';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import '../core/api/models/artifact_block.dart';
import '../shared/renderers/block_registry.dart';
import 'chat_image_viewer.dart';
import '../shared/renderers/worksheet_marks.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../providers.dart';
import '../shared/voice_composer.dart';
import 'artifact/controllers/artifact_controller.dart';
import 'artifact/controllers/document_audio.dart';

class EducationDocumentPage extends ConsumerStatefulWidget {
  const EducationDocumentPage(
      {required this.id, this.version, this.threadId, super.key});
  final String id;
  final String? threadId;
  final int? version;
  @override
  ConsumerState<EducationDocumentPage> createState() => _DocumentState();
}

class _DocumentState extends ConsumerState<EducationDocumentPage> {
  late ArtifactKey resource = ArtifactKey(widget.id, widget.version);
  String? statusFilter;
  List<MaterialSelection> sources = const [];
  void selectBlock(int? index) {
    sources = const [];
    ref.read(artifactProvider(resource)).selectBlock(index);
  }

  int currentPage = 0;
  bool deriving = false;
  String? derivedThread, deriveSignature, deriveCommand;

  Future<void> derive(QuestionBlock question, ArtifactType kind) async {
    if (deriving) return;
    final doc = ref.read(artifactProvider(resource)).doc!;
    final signature =
        '${doc.version}/${question.page}/${question.label}/${question.stem}/${kind.wire}';
    if (deriveSignature != signature) {
      deriveSignature = signature;
      deriveCommand = DateTime.now().microsecondsSinceEpoch.toString();
    }
    setState(() => deriving = true);
    try {
      final api = ref.read(apiProvider);
      derivedThread ??= widget.threadId ??
          (await api.createConversation())['thread_id'] as String;
      final page = question.page;
      if (doc.version == null) throw StateError('missing version');
      final options = await api.materialOptions(widget.id, doc.version);
      final index = doc.blocks.indexOf(question);
      final part = (options['parts'] as List).firstWhere((p) => p['index'] == index);
      final materials = [Map<String, dynamic>.from(part['ref'] as Map)];
      if (page != null && page > 0 && page <= doc.pageCount) {
        final image = (options['images'] as List).firstWhere((i) => i['page'] == page);
        materials.add(Map<String, dynamic>.from(image['ref'] as Map));
      }
      final action = kind == ArtifactType.lesson ? '生成两道巩固题' : '制作讲解课件';
      final answer = await api.guardianExperienceTurn(
          mode: 'guardian_explain',
          threadId: derivedThread,
          commandId: deriveCommand,
          requestedArtifact: kind.wire,
          content: '请根据选中材料$action。',
          materialRefs: materials);
      final refs = [...(answer['artifacts'] as List? ?? []), answer];
      final target = refs
          .whereType<Map>()
          .map(ArtifactRef.parse)
          .whereType<ArtifactRef>()
          .where((r) => r.type == kind)
          .firstOrNull;
      if (target == null) throw StateError('missing derived resource');
      deriveSignature = null;
      if (mounted) {
        await Navigator.push(
            context,
            MaterialPageRoute(
                builder: (_) => artifactDestination(
                    ArtifactRole.guardian, target,
                    threadId: derivedThread)));
      }
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(materialError(error) ?? '派生资源未完成，请重试')));
      }
    } finally {
      if (mounted) setState(() => deriving = false);
    }
  }

  bool exporting = false;

  Future<void> share(String format) async {
    if (exporting) return;
    setState(() => exporting = true);
    try {
      final bytes = await ref
          .read(apiProvider)
          .exportArtifact(widget.id, format == 'gallery' ? 'png' : format,
              version: ref.read(artifactProvider(resource)).doc?.version);
      if (format == 'gallery') {
        await Gal.putImageBytes(bytes,
            name: '知芽-${DateTime.now().millisecondsSinceEpoch}');
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(const SnackBar(content: Text('已保存到相册')));
        }
        return;
      }
      final root = await getTemporaryDirectory();
      final folder = await root.createTemp('duxue-export-');
      final file =
          await File('${folder.path}/教学资源.$format').writeAsBytes(bytes);
      if (!mounted) return;
      final box = context.findRenderObject() as RenderBox;
      await SharePlus.instance.share(ShareParams(
          files: [XFile(file.path)],
          sharePositionOrigin: box.localToGlobal(Offset.zero) & box.size));
    } catch (error) {
      final status = error is DioException ? error.response?.statusCode : null;
      final message = switch (status) {
        409 => '图片素材尚未就绪，请稍后重试',
        422 => '这份资源不支持所选导出格式',
        _ => format == 'gallery' ? '保存失败，请检查相册权限后重试' : '导出失败，请检查资源状态后重试',
      };
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(message)));
      }
    } finally {
      if (mounted) setState(() => exporting = false);
    }
  }

  final edit = TextEditingController();
  final editFocus = FocusNode();
  bool keyboard = false;

  @override
  void didUpdateWidget(EducationDocumentPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.id != widget.id || oldWidget.version != widget.version) {
      resource = ArtifactKey(widget.id, widget.version);
      sources = const [];
      currentPage = 0;
      statusFilter = null;
      edit.clear();
      keyboard = false;
    }
  }

  @override
  void dispose() {
    edit.dispose();
    editFocus.dispose();
    super.dispose();
  }

  Future<void> change(String action, [String? instruction]) async {
    final text = (instruction ?? edit.text).trim();
    if (action == 'revise' && text.isEmpty) return;
    if (action == 'revise') editFocus.unfocus();
    final ok = await ref
        .read(artifactProvider(resource))
        .change(action, text, sources: sources.map((s) => s.ref).toList());
    if (mounted && ok && action == 'revise') {
      edit.clear();
    }
  }

  @override
  Widget build(BuildContext context) {
    final controller = ref.watch(artifactProvider(resource));
    final data = controller.doc;
    final audio = data == null ? null : ref.watch(documentAudioProvider(data));
    final busy = controller.busy;
    final error = controller.error;
    final wideReview = MediaQuery.sizeOf(context).width >= 860 &&
        data?.grading == true && data!.pageCount > 0;
    List<WorksheetMark> pageMarks(int page) => [
      for (final q in data!.blocks.whereType<QuestionBlock>())
        if (q.page == page + 1 && q.kind == 'grading_item')
          WorksheetMark(q.status, q.label, [
            gradingLabels[q.status] ?? '需复核', q.explanation,
            if (q.status != 'needs_manual_review' && q.answers.isNotEmpty) '参考答案　${q.answers}',
          ].where((s) => s.isNotEmpty).join('\n'), WorksheetMark.point(q.markAnchor), q.badgeNo),
    ];
    Widget markedPage() => WorksheetPage(
      key: ValueKey((widget.id, data!.version, currentPage)),
      load: () => ref.read(apiProvider).artifactImage(widget.id, currentPage),
      marks: pageMarks(currentPage),
    );
    void showPage(int page) {
      if (data == null || page < 0 || page >= data.pageCount) return;
      setState(() => currentPage = page);
      if (wideReview) return;
      final api = ref.read(apiProvider);
      Navigator.push(
          context,
          MaterialPageRoute(
              builder: (_) => ChatImageViewer(
                  imageCount: data.pageCount,
                  initialIndex: page,
                  marks: pageMarks,
                  loadImage: (i) => api.artifactImage(widget.id, i))));
    }

    final scheme = Theme.of(context).colorScheme;
    final list = ListView(padding: const EdgeInsets.all(16), children: [
      if (data != null) ...[
        if (data.versions.isNotEmpty)
          DropdownButton<int>(
              value: data.version,
              items: [
                for (final version in {
                  ...data.versions,
                  if (data.version != null) data.version!
                })
                  DropdownMenuItem(value: version, child: Text('v$version'))
              ],
              onChanged: busy ? null : controller.selectVersion),
        if (data.grading && data.pageCount > 0)
          Wrap(children: [
            for (var page = 0; page < data.pageCount; page++)
              TextButton(
                  child: Text('原卷第 ${page + 1} 页'),
                  onPressed: () => showPage(page))
          ]),
        if (!wideReview && data.grading && currentPage < data.pageCount)
          markedPage(),
        if (data.grading)
          Wrap(children: [
            for (final status in [
              null,
              'correct',
              'partial',
              'incorrect',
              'needs_manual_review'
            ])
              ChoiceChip(
                  selected: status == statusFilter,
                  label: Text(
                      '${gradingLabels[status] ?? "全部"} ${data.blocks.whereType<QuestionBlock>().where((q) => status == null || q.status == status).length}'),
                  onSelected: (_) => setState(() => statusFilter = status))
          ]),
        for (final (index, block) in data.blocks.indexed)
          if (statusFilter == null ||
              block is! QuestionBlock ||
              block.status == statusFilter) ...[
            if (!controller.historical && data.anchorAt(index) != null)
              Align(alignment: Alignment.centerLeft, child: TextButton(
                onPressed: busy || {'queued', 'running'}.contains(data.mediaStatus)
                    ? null : () => selectBlock(index),
                child: Text('只改第 ${index + 1} 段'))),
            BlockRenderer(block,
                openStage: (id, version) async {
                  await audio?.stop();
                  if (!context.mounted || controller.doc != data ||
                      ModalRoute.of(context)?.isCurrent != true) {
                    return;
                  }
                  await Navigator.push(context, MaterialPageRoute(
                      builder: (_) => DeliveryPage(id: id, version: version)));
                },
                audio: block is AudioBlock && audio != null &&
                        block.source?.matches(widget.id, data.version) == true
                    ? (
                        playing: audio.playing == block,
                        loading: audio.loading == block,
                        busy: audio.loading != null,
                        message: audio.feedback == block ? audio.message : null,
                        play: () => audio.run(block),
                        save: () => audio.run(block, save: true),
                        share: () {
                          final box = context.findRenderObject() as RenderBox;
                          audio.run(block, shareAt:
                              box.localToGlobal(Offset.zero) & box.size);
                        },
                      )
                    : null,
                onPage:
                    data.pageCount > 0 ? (page) => showPage(page - 1) : null,
                onDerive: deriving
                    ? null
                    : (q, lesson) => derive(q,
                        lesson ? ArtifactType.lesson : ArtifactType.courseware),
                loadPicture: controller.picture,
                mediaMessage: controller.progressMessage,
                openPicture: (bytes) => Navigator.push(
                    context,
                    MaterialPageRoute(
                        builder: (_) => ChatImageViewer(
                            imageCount: 1,
                            initialIndex: 0,
                            loadImage: (_) async => bytes)))),
        ],
        if (!controller.historical) ...[
          Wrap(children: [
            PopupMenuButton<String>(
                tooltip: '导出教师原稿',
                enabled: !exporting &&
                    !{'queued', 'running', 'failed', 'incomplete'}
                        .contains(data.mediaStatus),
                icon: const Icon(Icons.ios_share),
                onSelected: share,
                itemBuilder: (_) => [
                      for (final fmt in [
                        'pdf',
                        'docx',
                        'pptx',
                        'png',
                        'gallery',
                        if (data.blocks.whereType<DiagramBlock>().isNotEmpty)
                          'svg'
                      ])
                        PopupMenuItem(
                            value: fmt,
                            child: Text(fmt == "gallery"
                                ? "教师原稿保存到相册"
                                : "教师原稿 ${fmt.toUpperCase()}"))
                    ]),
            TextButton(
                onPressed: busy || data.saved ? null : () => change('save'),
                child: Text(data.saved ? '已保存' : '保存到我的资源库')),
            TextButton(
                onPressed: !busy && data.canUndo ? () => change('undo') : null,
                child: const Text('撤销')),
            TextButton(
                onPressed: !busy && data.canRedo ? () => change('redo') : null,
                child: const Text('重做'))
          ]),
        ],
      ],
    ]);

    final details = Column(children: [
      if (busy || (data == null && error == null)) ...[
        const LinearProgressIndicator(minHeight: 3),
        Container(
          width: double.infinity,
          color: scheme.primaryContainer.withValues(alpha: 0.45),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(children: [
            SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(
                strokeWidth: 2,
                color: scheme.primary,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                busy ? '正在处理修订，请稍候…' : '正在加载资源…',
                style: TextStyle(fontSize: 13, color: scheme.onPrimaryContainer),
              ),
            ),
          ]),
        ),
      ],
      if (error != null)
        Material(
          color: scheme.errorContainer,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
            child: Row(children: [
              Expanded(
                child: Text(error,
                    style: TextStyle(color: scheme.onErrorContainer)),
              ),
              TextButton(
                  onPressed: busy ? null : controller.load,
                  child: const Text('重试')),
            ]),
          ),
        ),
      Expanded(child: list),
      if (controller.selectedIndex case final int index)
        Row(children: [
          InputChip(label: Text('只改第 ${index + 1} 段'),
            onDeleted: busy ? null : () => selectBlock(null)),
          Expanded(child: MaterialBar(api: ref.read(apiProvider), value: sources,
            onChanged: busy ? null : (value) => setState(() => sources = value))),
        ]),
      if (data != null && !controller.historical)
        SafeArea(
          top: false,
          child: Container(
            decoration: BoxDecoration(
              color: Theme.of(context).scaffoldBackgroundColor,
              border: Border(
                top: BorderSide(color: scheme.outlineVariant.withValues(alpha: 0.5)),
              ),
            ),
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
            child: keyboard
                ? Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                    IconButton(
                      tooltip: '切换语音',
                      onPressed: busy
                          ? null
                          : () {
                              editFocus.unfocus();
                              setState(() => keyboard = false);
                            },
                      icon: const Icon(Icons.mic_none),
                    ),
                    Expanded(
                      child: TextField(
                        controller: edit,
                        focusNode: editFocus,
                        enabled: !busy,
                        minLines: 1,
                        maxLines: 4,
                        textInputAction: TextInputAction.send,
                        onSubmitted: (_) => busy ? null : change('revise'),
                        decoration: const InputDecoration(
                          labelText: '修订要求',
                          isDense: true,
                        ),
                      ),
                    ),
                    IconButton(
                      tooltip: '发送修订',
                      onPressed: busy ? null : () => change('revise'),
                      icon: const Icon(Icons.send),
                    ),
                  ])
                : VoiceComposer(
                    baseUrl: apiBaseUrl,
                    tokens: ref.read(tokenStorageProvider),
                    telemetry: ref.read(telemetryProvider),
                    enabled: !busy,
                    showImageAction: false,
                    onPickImage: () async {},
                    onVoiceFinal: (text) => change('revise', text),
                    helperText: '轻点打字 · 按住说话提出修订要求',
                    onTap: () {
                      setState(() => keyboard = true);
                      editFocus.requestFocus();
                    },
                  ),
          ),
        ),
    ]);
    return Scaffold(
        appBar: AppBar(title: Text(data?.title ?? '教学资源'), actions: [
          if (data?.version != null) DeliveryButton(id: widget.id, version: data!.version!),
          if (data?.version != null) MaterialSources(api: ref.read(apiProvider), id: widget.id, version: data!.version!),
        ]),
        body: wideReview
            ? Row(children: [
                Expanded(child: ListView(padding: const EdgeInsets.all(16), children: [markedPage()])),
                Expanded(child: details),
              ])
            : details);
  }
}
