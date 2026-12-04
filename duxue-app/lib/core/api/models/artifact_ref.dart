enum ArtifactType {
  courseware('interactive_courseware', '互动课件'),
  grading('grading_report', '批改诊断'),
  lesson('lesson_pack', '备课包'),
  creative('creative_work', '图解与创作');

  const ArtifactType(this.wire, this.label);
  final String wire, label;
}

class ArtifactRef {
  const ArtifactRef(this.id, this.type, this.version);
  final String id;
  final ArtifactType? type;
  final int? version;

  static ArtifactRef? parse(Map row) {
    final id = row['artifact_id'] ?? row['courseware_id'];
    if (id is! String || id.isEmpty) return null;
    final wire = row['artifact_type'] ??
        (row['courseware_id'] != null ? 'interactive_courseware' : null);
    return ArtifactRef(
        id,
        ArtifactType.values.where((v) => v.wire == wire).firstOrNull,
        row['version'] is int ? row['version'] as int : null);
  }
}
