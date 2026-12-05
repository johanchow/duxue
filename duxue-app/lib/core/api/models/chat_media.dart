import 'dart:convert';
import 'dart:typed_data';

/// L0 Shared Contract for extensible inline chat media (image / audio / video / unknown).
enum ChatMediaKind { image, audio, video, unknown }

class ChatMediaItem {
  const ChatMediaItem({
    required this.kind,
    required this.rawKind,
    this.url,
    this.imageBytes,
    this.posterUrl,
    this.title,
    this.sourceTitle,
    this.sourceUrl,
    this.durationMs,
    this.mimeType,
  });

  final ChatMediaKind kind;
  final String rawKind;
  final String? url;
  final Uint8List? imageBytes;
  final String? posterUrl;
  final String? title;
  final String? sourceTitle;
  final String? sourceUrl;
  final int? durationMs;
  final String? mimeType;

  static bool _isSafeMediaUrl(String value) =>
      value.startsWith('https://') ||
      value.startsWith('data:image/') ||
      value.startsWith('data:audio/') ||
      value.startsWith('/api/');

  static bool _isSafeHttpLink(String value) =>
      value.startsWith('https://') || value.startsWith('http://');

  static final Map<String, Uint8List> _decodedImageCache = <String, Uint8List>{};
  static const int _maxCachedImages = 48;

  static Uint8List? _decodeDataImage(String url) {
    if (!url.startsWith('data:image/')) return null;
    final cached = _decodedImageCache[url];
    if (cached != null) return cached;
    final comma = url.indexOf(',');
    if (comma < 0) return null;
    try {
      final bytes = base64Decode(url.substring(comma + 1));
      if (_decodedImageCache.length >= _maxCachedImages) {
        _decodedImageCache.remove(_decodedImageCache.keys.first);
      }
      _decodedImageCache[url] = bytes;
      return bytes;
    } catch (_) {
      return null;
    }
  }

  static ChatMediaItem? parse(Object? raw) {
    if (raw is! Map) return null;
    final rawKind = (raw['kind'] as String? ?? '').trim();
    if (rawKind.isEmpty) return null;
    final kind = switch (rawKind) {
      'image' => ChatMediaKind.image,
      'audio' => ChatMediaKind.audio,
      'video' => ChatMediaKind.video,
      _ => ChatMediaKind.unknown,
    };
    final rawUrl = raw['url'] as String?;
    final url = rawUrl != null && _isSafeMediaUrl(rawUrl) ? rawUrl : null;
    final rawPoster = raw['poster_url'] as String?;
    final posterUrl =
        rawPoster != null && _isSafeMediaUrl(rawPoster) ? rawPoster : null;
    final rawSource = raw['source_url'] as String?;
    final sourceUrl =
        rawSource != null && _isSafeHttpLink(rawSource) ? rawSource : null;
    if (url == null && sourceUrl == null) return null;

    final imageBytes =
        kind == ChatMediaKind.image && url != null ? _decodeDataImage(url) : null;
    final title = (raw['title'] as String?)?.trim();
    final sourceTitle = (raw['source_title'] as String?)?.trim();
    final duration = raw['duration_ms'];
    final durationMs =
        duration is num && duration > 0 ? duration.round() : null;
    final mimeType = (raw['mime_type'] as String?)?.trim();

    return ChatMediaItem(
      kind: kind,
      rawKind: rawKind,
      url: url,
      imageBytes: imageBytes,
      posterUrl: posterUrl,
      title: title != null && title.isNotEmpty ? title : null,
      sourceTitle:
          sourceTitle != null && sourceTitle.isNotEmpty ? sourceTitle : null,
      sourceUrl: sourceUrl,
      durationMs: durationMs,
      mimeType: mimeType != null && mimeType.isNotEmpty ? mimeType : null,
    );
  }

  static List<ChatMediaItem> parseList(Object? raw) {
    if (raw is! List) return const [];
    return [
      for (final entry in raw)
        if (parse(entry) case final item?) item,
    ];
  }
}
