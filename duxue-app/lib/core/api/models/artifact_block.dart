sealed class ArtifactBlock {
  const ArtifactBlock(this.heading);
  final String heading;

  static ArtifactBlock parse(Object? raw) {
    if (raw is! Map) return const UnknownBlock('');
    String field(String key) => raw[key] is String ? raw[key] as String : '';
    final heading = field('heading');
    switch (raw['kind']) {
      case 'teaching_notes':
      case 'markdown':
        return DocumentText(heading, field('text'));
      case 'variant_question':
      case 'grading_item':
        final answers = raw['reference_answers'];
        return QuestionBlock(heading,
            kind: field('kind'),
            stem: field('stem'),
            label: raw['label']?.toString() ?? '',
            page: raw['page'] is int ? raw['page'] : null,
            status: field('status'),
            markAnchor: raw['mark_anchor'],
            badgeNo: raw['badge_no'] is int ? raw['badge_no'] as int : null,
            response: field('student_answer'),
            explanation: field('explanation'),
            answers: answers is Map ? answers.values.join('；') : '',
            earned: raw['score_earned'] is num ? raw['score_earned'] : null,
            possible:
                raw['score_possible'] is num ? raw['score_possible'] : null);
      case 'audio_asset':
        return AudioBlock(heading, field('title'), field('caption'),
            AudioSource.parse(field('data_url'), field('block_id')));
      case 'stage_ref':
        final summary = raw['stage_summary'];
        final target = summary is Map ? summary : raw;
        final id = target['artifact_id'];
        final version = target['version'];
        final title = target['title'];
        final available = raw.containsKey('stage_summary')
            ? summary is Map && summary['available'] == true
            : raw['available'] != false;
        return StageReferenceBlock(
            heading,
            title is String && title.isNotEmpty ? title : field('title'),
            available &&
                    id is String &&
                    RegExp(r'^[\w-]+$').hasMatch(id) &&
                    version is int &&
                    version > 0 &&
                    version <= 9007199254740991
                ? (id: id, version: version)
                : null);
      case 'diagram':
        return DiagramBlock(heading, field('source'), field('caption'),
            field('title'), field('format'));
      case 'photo':
      case 'image_asset':
      case 'illustration':
        return PictureBlock(heading, field('data_url'), field('caption'),
            field('source_title'), field('note'));
      case 'video_ref':
        return VideoRefBlock(
            heading,
            field('title'),
            field('source_url'),
            field('source_domain'),
            field('watch_guide').isNotEmpty
                ? field('watch_guide')
                : field('caption'),
            thumbnailUrl: field('thumbnail_url'),
            embedUrl: field('embed_url'),
            playableInline: raw['playable_inline'] == true);
      default:
        return UnknownBlock(heading);
    }
  }
}

class DocumentText extends ArtifactBlock {
  const DocumentText(super.heading, this.text);
  final String text;
}

class QuestionBlock extends ArtifactBlock {
  const QuestionBlock(super.heading,
      {this.kind = 'grading_item',
      this.markAnchor, this.badgeNo,
      required this.stem,
      required this.label,
      required this.page,
      required this.status,
      required this.response,
      required this.explanation,
      required this.answers,
      required this.earned,
      required this.possible});
  final String kind, stem, label, status, response, explanation, answers;
  final Object? markAnchor;
  final int? badgeNo;
  final int? page;
  final num? earned, possible;

  bool get canDerive =>
      kind == 'grading_item' &&
      (status == 'incorrect' || status == 'partial') &&
      stem.isNotEmpty;
}

class DiagramBlock extends ArtifactBlock {
  const DiagramBlock(
      super.heading, this.source, this.caption, this.title, this.format);
  final String source, caption, title, format;
}

class PictureBlock extends ArtifactBlock {
  const PictureBlock(
      super.heading, this.url, this.caption, this.credit, this.note);
  final String url, caption, credit, note;
}

class VideoRefBlock extends ArtifactBlock {
  const VideoRefBlock(
      super.heading, this.title, this.sourceUrl, this.sourceDomain, this.watchGuide,
      {this.thumbnailUrl = '', this.embedUrl = '', this.playableInline = false});
  final String title, sourceUrl, sourceDomain, watchGuide, thumbnailUrl, embedUrl;
  final bool playableInline;

  static const _biliAllowedParams = {
    'bvid',
    'page',
    'high_quality',
    'danmaku',
    'autoplay',
  };

  bool get hasValidUrl {
    final uri = Uri.tryParse(sourceUrl);
    return uri != null &&
        sourceUrl.startsWith('https://') &&
        uri.host.isNotEmpty &&
        uri.userInfo.isEmpty;
  }

  bool get hasValidEmbedUrl {
    if (!playableInline) return false;
    final uri = Uri.tryParse(embedUrl);
    if (uri == null ||
        !embedUrl.startsWith('https://') ||
        uri.userInfo.isNotEmpty ||
        uri.host.toLowerCase() != 'player.bilibili.com' ||
        uri.path != '/player.html') {
      return false;
    }
    if (!uri.queryParameters.keys.every(_biliAllowedParams.contains)) {
      return false;
    }
    final bvid = uri.queryParameters['bvid'] ?? '';
    if (!RegExp(r'^BV[A-Za-z0-9]{10}$').hasMatch(bvid)) return false;
    final page = uri.queryParameters['page'] ?? '1';
    if (!RegExp(r'^[1-9][0-9]{0,4}$').hasMatch(page)) return false;
    return true;
  }
}

class AudioBlock extends ArtifactBlock {
  const AudioBlock(super.heading, this.title, this.caption, [this.source]);
  final String title, caption;
  final AudioSource? source;
}

/// Only canonical artifact paths can use the authenticated API client.
class AudioSource {
  const AudioSource._(this.url, [this.artifactId, this.version]);
  final String url;
  final String? artifactId;
  final int? version;

  static AudioSource? parse(String value, String blockId) {
    if (value.isEmpty || RegExp(r'[\s\\]').hasMatch(value)) return null;
    final match = RegExp(
            r'^/api/v1/artifacts/([\w-]+)/audio/([\w-]+)\?version=([1-9]\d*)$')
        .firstMatch(value);
    if (match != null) {
      final version = int.tryParse(match[3]!);
      if (version == null || (blockId.isNotEmpty && blockId != match[2])) {
        return null;
      }
      return AudioSource._(value, match[1], version);
    }
    if (RegExp(r'^data:audio/mpeg;base64,[A-Za-z0-9+/]+={0,2}$')
        .hasMatch(value)) {
      return AudioSource._(value);
    }
    final uri = Uri.tryParse(value);
    if (uri != null &&
        value.startsWith('https://') &&
        uri.host.isNotEmpty &&
        uri.userInfo.isEmpty) {
      return AudioSource._(value);
    }
    return null;
  }

  bool matches(String id, int? documentVersion) =>
      artifactId == null || (id == artifactId && version == documentVersion);
}

class StageReferenceBlock extends ArtifactBlock {
  const StageReferenceBlock(super.heading, this.title, this.target);
  final String title;
  final ({String id, int version})? target;
}

class UnknownBlock extends ArtifactBlock {
  const UnknownBlock(super.heading);
}
