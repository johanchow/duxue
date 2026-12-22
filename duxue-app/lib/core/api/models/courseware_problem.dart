/// Only the original material, never teacher answers or verification notes.
class CoursewareProblem {
  const CoursewareProblem._(
      this.id, this.version, this.stem, this.questions, this.photoCount);
  final String id, stem;
  final int? version;
  final List<String> questions;
  final int photoCount;

  static CoursewareProblem? fromView(String? id, Map<String, dynamic>? view) {
    if (id == null || view == null || view['courseware_id'] != id) return null;
    final source = view['problem_source'];
    final summary = view['verification_summary'];
    final current = view['current_version'];
    final version = current is Map ? current['version_no'] : null;
    final count =
        (source is Map ? source['photo_count'] : null) ?? view['photo_count'];
    final photos = count is int && count > 0 ? count : 0;
    String text(Object? value) => value is String ? value.trim() : '';
    var stem = source is Map ? text(source['stem_text']) : '';
    if (stem.isEmpty &&
        summary is Map &&
        summary['subject'] != 'principle_demo') {
      stem = text(summary['stem_text']);
    }
    final parts = source is Map ? source['subquestions'] : null;
    final questions = [
      if (parts is List)
        for (final part in parts.whereType<Map>())
          if (text(part['label']).isNotEmpty)
            '${text(part['label'])} ${text(part['goal'])}'.trim()
    ];
    if (stem.isEmpty &&
        photos == 0 &&
        (questions.isEmpty || view['teaching_mode'] == 'concept_exploration')) {
      return null;
    }
    return CoursewareProblem._(
        id, version is int ? version : null, stem, questions, photos);
  }
}
