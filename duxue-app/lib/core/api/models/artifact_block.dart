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
            response: field('student_answer'),
            explanation: field('explanation'),
            answers: answers is Map ? answers.values.join('；') : '',
            earned: raw['score_earned'] is num ? raw['score_earned'] : null,
            possible:
                raw['score_possible'] is num ? raw['score_possible'] : null);
      case 'audio_asset':
        return AudioBlock(heading, field('title'), field('caption'));
      case 'diagram':
        return DiagramBlock(
            heading, field('source'), field('caption'), field('title'), field('format'));
      case 'photo':
      case 'image_asset':
      case 'illustration':
        return PictureBlock(heading, field('data_url'), field('caption'),
            field('source_title'), field('note'));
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
  final int? page;
  final num? earned, possible;

  bool get canDerive =>
      kind == 'grading_item' &&
      (status == 'incorrect' || status == 'partial') &&
      stem.isNotEmpty;
}

class DiagramBlock extends ArtifactBlock {
  const DiagramBlock(super.heading, this.source, this.caption, this.title, this.format);
  final String source, caption, title, format;
}

class PictureBlock extends ArtifactBlock {
  const PictureBlock(
      super.heading, this.url, this.caption, this.credit, this.note);
  final String url, caption, credit, note;
}

class AudioBlock extends ArtifactBlock {
  const AudioBlock(super.heading, this.title, this.caption);
  final String title, caption;
}

class UnknownBlock extends ArtifactBlock {
  const UnknownBlock(super.heading);
}
