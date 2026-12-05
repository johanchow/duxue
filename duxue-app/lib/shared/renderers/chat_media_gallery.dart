import 'package:flutter/material.dart';

import '../../core/api/models/chat_media.dart';

/// L3 generic renderer for inline chat media (`reply.media[]`).
class ChatMediaGallery extends StatelessWidget {
  const ChatMediaGallery({super.key, required this.media});

  final Object? media;

  @override
  Widget build(BuildContext context) {
    final items = ChatMediaItem.parseList(media);
    if (items.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var i = 0; i < items.length; i++)
          Padding(
            padding: EdgeInsets.only(top: i == 0 ? 0 : 10),
            child: _ChatMediaCard(item: items[i]),
          ),
      ],
    );
  }
}

class _ChatMediaCard extends StatelessWidget {
  const _ChatMediaCard({required this.item});

  final ChatMediaItem item;

  void _openLightbox(BuildContext context) {
    if (item.imageBytes == null && (item.url == null || !item.url!.startsWith('https://'))) {
      return;
    }
    showDialog<void>(
      context: context,
      builder: (_) => Dialog(
        backgroundColor: Colors.black87,
        insetPadding: const EdgeInsets.all(16),
        child: Stack(
          children: [
            InteractiveViewer(
              minScale: 0.8,
              maxScale: 4.0,
              child: Center(
                child: item.imageBytes != null
                    ? Image.memory(item.imageBytes!, fit: BoxFit.contain)
                    : Image.network(item.url!, fit: BoxFit.contain),
              ),
            ),
            Positioned(
              top: 8,
              right: 8,
              child: IconButton(
                icon: const Icon(Icons.close, color: Colors.white),
                onPressed: () => Navigator.of(context).pop(),
              ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (item.kind == ChatMediaKind.image &&
        (item.imageBytes != null ||
            (item.url != null && item.url!.startsWith('https://')))) {
      return Container(
        decoration: BoxDecoration(
          color: const Color(0xFFF8FAFC),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: const Color(0xFFE2E8F0)),
        ),
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            GestureDetector(
              onTap: () => _openLightbox(context),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 280),
                child: SizedBox(
                  width: double.infinity,
                  child: item.imageBytes != null
                      ? Image.memory(
                          item.imageBytes!,
                          fit: BoxFit.cover,
                          errorBuilder: (_, __, ___) => const Padding(
                            padding: EdgeInsets.all(16),
                            child: Text('图片解码失败'),
                          ),
                        )
                      : Image.network(
                          item.url!,
                          fit: BoxFit.cover,
                          errorBuilder: (_, __, ___) => const Padding(
                            padding: EdgeInsets.all(16),
                            child: Text('图片加载失败'),
                          ),
                        ),
                ),
              ),
            ),
            if (item.title != null || item.sourceTitle != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (item.title != null)
                      Text(
                        item.title!,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    if (item.sourceTitle != null)
                      Text(
                        '来源：${item.sourceTitle!}',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: const Color(0xFF64748B),
                        ),
                      ),
                  ],
                ),
              ),
          ],
        ),
      );
    }

    final icon = switch (item.kind) {
      ChatMediaKind.audio => Icons.audiotrack_outlined,
      ChatMediaKind.video => Icons.play_circle_outline,
      _ => Icons.link_outlined,
    };
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFFF8FAFC),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: const Color(0xFFE2E8F0)),
      ),
      child: Row(
        children: [
          Icon(icon, size: 20, color: const Color(0xFF334155)),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.title ?? item.sourceTitle ?? '参考媒体（${item.rawKind}）',
                  style: theme.textTheme.bodyMedium,
                ),
                if (item.sourceTitle != null && item.title != null)
                  Text(
                    '来源：${item.sourceTitle!}',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: const Color(0xFF64748B),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
