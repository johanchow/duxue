import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import '../../core/api/models/artifact_block.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:xml/xml.dart';
import 'svg_markers.dart';
import 'chat_markdown.dart';

const gradingLabels = {
  'correct': '正确',
  'partial': '部分正确',
  'incorrect': '需订正',
  'needs_manual_review': '待人工复核',
  'verified': '已自验',
  'not_applicable': '开放题免自验',
};

class BlockRenderer extends StatelessWidget {
  const BlockRenderer(this.block,
      {super.key,
      required this.loadPicture,
      required this.openPicture,
      this.onPage,
      this.onDerive,
      this.openStage,
      this.audio,
      required this.mediaMessage});
  final ArtifactBlock block;
  final Future<Uint8List?> Function(PictureBlock) loadPicture;
  final ValueChanged<Uint8List> openPicture;
  final String mediaMessage;
  final ValueChanged<int>? onPage;
  final void Function(QuestionBlock, bool)? onDerive;
  final void Function(String id, int version)? openStage;
  final ({
    bool playing,
    bool loading,
    bool busy,
    String? message,
    VoidCallback play,
    VoidCallback save,
    VoidCallback share,
  })? audio;

  @override
  Widget build(BuildContext context) {
    final content = switch (block) {
      DocumentText b => ChatMarkdownBody(text: b.text),
      DiagramBlock b => Column(children: [
          _Diagram(b, key: ObjectKey(b)),
          if (b.caption.isNotEmpty) Text(b.caption),
        ]),
      QuestionBlock b =>
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (onPage != null && b.page != null)
            TextButton(
                onPressed: () => onPage!(b.page!),
                child: Text('${b.badgeNo == null ? "" : "#${b.badgeNo} · "}第 ${b.page} 页 · 第 ${b.label} 项'))
          else
            Text([if (b.page != null) '第 ${b.page} 页', '第 ${b.label} 项']
                .join(' · ')),
          ChatMarkdownBody(text: b.stem),
          if (b.response.isNotEmpty)
            ChatMarkdownBody(text: '学生作答：${b.response}'),
          Text(gradingLabels[b.status] ?? '判定状态未知'),
          if (b.earned != null || b.possible != null)
            Text('得分：${b.earned ?? "—"} / ${b.possible ?? "—"}'),
          if (b.status != 'correct') ChatMarkdownBody(text: b.explanation),
          if (b.answers.isNotEmpty)
            ExpansionTile(
                title: const Text('参考答案'),
                children: [ChatMarkdownBody(text: b.answers)]),
          if (b.canDerive)
            Wrap(children: [
              for (final lesson in [false, true])
                TextButton(
                    onPressed:
                        onDerive == null ? null : () => onDerive!(b, lesson),
                    child: Text(lesson ? '生成巩固题' : '制作讲解课件'))
            ]),
        ]),
      PictureBlock b => _Picture(b,
          key: ObjectKey(b),
          load: loadPicture,
          open: openPicture,
          message: mediaMessage),
      VideoRefBlock b =>
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.play_circle_outline, size: 20),
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                b.title.isEmpty ? '参考教学视频' : b.title,
                style: Theme.of(context).textTheme.titleSmall,
              ),
            ),
          ]),
          if (b.watchGuide.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(b.watchGuide),
            ),
          if (b.hasValidUrl || b.hasValidEmbedUrl)
            Wrap(spacing: 8, children: [
              if (b.hasValidEmbedUrl)
                FilledButton.icon(
                  onPressed: () => _openInlineVideo(context, b),
                  icon: const Icon(Icons.play_arrow, size: 18),
                  label: const Text('站内播放'),
                ),
              if (b.hasValidUrl)
                TextButton.icon(
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: b.sourceUrl));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('已复制参考视频链接')),
                      );
                    }
                  },
                  icon: const Icon(Icons.link),
                  label: Text(
                    '复制视频链接 · ${b.sourceDomain.isNotEmpty ? b.sourceDomain : Uri.parse(b.sourceUrl).host}',
                  ),
                ),
            ])
          else
            const Text('参考视频链接暂不可用'),
        ]),
      AudioBlock b =>
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(b.title.isEmpty ? '朗读音频' : b.title),
          if (b.caption.isNotEmpty) Text(b.caption),
          if (audio case final controls?) ...[
            Wrap(children: [
              TextButton.icon(
                  onPressed: controls.busy ? null : controls.play,
                  icon: Icon(controls.playing ? Icons.stop : Icons.play_arrow),
                  label: Text(controls.playing ? '停止' : '播放')),
              TextButton(
                  onPressed: controls.busy ? null : controls.save,
                  child: const Text('保存 MP3')),
              TextButton(
                  onPressed: controls.busy ? null : controls.share,
                  child: const Text('分享音频')),
            ]),
            if (controls.loading) const LinearProgressIndicator(),
            if (controls.message case final text?) Text(text),
          ] else
            const Text('音频暂不可用'),
        ]),
      StageReferenceBlock b =>
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(b.title.isEmpty ? '内嵌互动舞台' : b.title),
          if (b.target case final target? when openStage != null)
            TextButton.icon(
              onPressed: () => openStage!(target.id, target.version),
              icon: const Icon(Icons.open_in_new),
              label: Text('打开互动演示 · v${target.version}'),
            )
          else
            const Text('关联的互动舞台暂不可用'),
        ]),
      UnknownBlock() => const Text('当前版本暂不支持此内容'),
    };
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (block.heading.isNotEmpty)
            Text(block.heading, style: Theme.of(context).textTheme.titleMedium),
          content,
        ]));
  }
}

class _Diagram extends StatefulWidget {
  const _Diagram(this.block, {super.key});
  final DiagramBlock block;
  @override
  State<_Diagram> createState() => _DiagramState();
}

class _DiagramState extends State<_Diagram> {
  late final String? svg = readSvg(widget.block.source);

  // Document diagrams use the server's document budget and original viewBox.
  String? readSvg(String source) {
    if (source.isEmpty || source.length > 120000) return null;
    try {
      final doc = XmlDocument.parse(source);
      if (doc.doctypeElement != null || doc.rootElement.name.local != 'svg') {
        return null;
      }
      for (final node in doc.descendants.whereType<XmlElement>()) {
        if (const {
          'image',
          'script',
          'foreignobject',
          'iframe',
          'object',
          'embed',
          'audio',
          'video'
        }.contains(node.name.local.toLowerCase())) {
          return null;
        }
        for (final attr in node.attributes) {
          final name = attr.name.local.toLowerCase();
          if (name.startsWith('on') ||
              (const {'href', 'src'}.contains(name) &&
                  !attr.value.startsWith('#'))) {
            return null;
          }
        }
      }
      return expandSvgMarkers(source);
    } on XmlException {
      return null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final b = widget.block;
    if (b.source.trim().isNotEmpty &&
        b.format.isNotEmpty &&
        b.format != 'svg') {
      return SelectableText(b.source);
    }
    const fallback = Text('结构图暂不可用');
    final source = svg;
    return source == null
        ? fallback
        : SvgPicture.string(source,
            semanticsLabel: b.title.isEmpty ? '结构图' : b.title,
            errorBuilder: (_, error, stack) => fallback);
  }
}

class _Picture extends StatefulWidget {
  const _Picture(this.block,
      {super.key,
      required this.load,
      required this.open,
      required this.message});
  final PictureBlock block;
  final Future<Uint8List?> Function(PictureBlock) load;
  final ValueChanged<Uint8List> open;
  final String message;

  @override
  State<_Picture> createState() => _PictureState();
}

class _PictureState extends State<_Picture> {
  late final bytes = widget.load(widget.block);

  @override
  Widget build(BuildContext context) => FutureBuilder<Uint8List?>(
      future: bytes,
      builder: (context, snapshot) => Column(children: [
            if (snapshot.data case final data?)
              GestureDetector(
                  onTap: () => widget.open(data),
                  child: Image.memory(data,
                      cacheWidth: 720,
                      errorBuilder: (context, error, stack) =>
                          const Text('图片暂不可用')))
            else if (snapshot.connectionState == ConnectionState.waiting)
              const LinearProgressIndicator()
            else
              Text(widget.message.isNotEmpty
                  ? widget.message
                  : widget.block.note.isEmpty
                      ? '图片暂不可用'
                      : widget.block.note),
            if (widget.block.caption.isNotEmpty) Text(widget.block.caption),
            if (widget.block.credit.isNotEmpty)
              Text('来源　${widget.block.credit}'),
          ]));
}

void _openInlineVideo(BuildContext context, VideoRefBlock block) {
  if (!block.hasValidEmbedUrl) return;
  final uri = Uri.parse(block.embedUrl);
  final allowedHost = uri.host.toLowerCase();
  final controller = WebViewController()
    ..setJavaScriptMode(JavaScriptMode.unrestricted)
    ..setNavigationDelegate(NavigationDelegate(
      onNavigationRequest: (req) {
        final target = Uri.tryParse(req.url);
        if (target != null &&
            target.scheme == 'https' &&
            target.host.toLowerCase() == allowedHost) {
          return NavigationDecision.navigate;
        }
        return NavigationDecision.prevent;
      },
    ))
    ..loadRequest(uri);
  showDialog<void>(
    context: context,
    builder: (dialogContext) => Dialog(
      insetPadding: const EdgeInsets.all(16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    block.title.isEmpty ? '参考教学视频' : block.title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(dialogContext).textTheme.titleSmall,
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.close),
                  onPressed: () => Navigator.of(dialogContext).pop(),
                ),
              ],
            ),
          ),
          AspectRatio(
            aspectRatio: 16 / 9,
            child: WebViewWidget(controller: controller),
          ),
        ],
      ),
    ),
  );
}
