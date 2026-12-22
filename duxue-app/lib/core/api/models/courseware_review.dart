class CoursewareReview {
  CoursewareReview.fromView(Map<String, dynamic> view, Map version)
      : grade = version['delivery_grade'] ?? 'verified',
        notes = _strings(version['review_notes']),
        warnings = _strings(version['review_warnings'])
            .map((code) => _labels[code] ?? '有审校项待核对')
            .toSet()
            .toList(),
        accepted = version['version_no'] is int &&
            view['accepted_version'] == version['version_no'],
        current = version['version_no'] is int &&
            view['active_version'] == version['version_no'] &&
            view['state_revision'] is int,
        revision = (version['version_no'] ?? 0) > 1 &&
            view['history_controls']?['can_undo'] == true;

  final String grade;
  final List<String> notes, warnings;
  final bool accepted, current, revision;

  bool get fallback => grade == 'fallback_only';
  bool get draft => grade != 'verified';
  bool get canAccept => current && revision && !accepted;

  String get repairInstruction {
    final hints = [...notes, ...warnings].join('；');
    final text = '请按以下审校提示继续修复当前课件：${hints.isEmpty ? '修复互动演示并重新校验' : hints}';
    return String.fromCharCodes(text.runes.take(1200));
  }

  static List<String> _strings(Object? raw) => raw is List
      ? raw
          .whereType<String>()
          .map((s) => s.trim())
          .where((s) => s.isNotEmpty)
          .toList()
      : const [];

  static const _labels = {
    'html_sandbox_failed': '互动演示未通过运行检查',
    'pedagogical_review_failed': '教学内容待核对',
    'delivery_review_warning': '交付内容待核对',
    'partial_media_dropped': '部分素材不可用',
    'review_unavailable': '自动审校暂不可用',
    'budget_reached_with_draft': '已达到本轮生成上限',
  };
}
