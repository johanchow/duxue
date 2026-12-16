import 'artifact_block.dart';

class EduArtifactView {
  EduArtifactView.fromJson(Map<String, dynamic> data)
      : title = data['title'] as String? ?? '教学资源',
        blocks = (data['blocks'] as List? ?? const [])
            .map(ArtifactBlock.parse)
            .toList(),
        revisionAnchors = (data['revision_anchors'] as List? ?? const [])
            .map((v) => v is String && v.isNotEmpty ? v : null)
            .toList(),
        revision = data['state_revision'] as int?,
        version = data['version'] as int?,
        activeVersion =
            data['active_version'] as int? ?? data['version'] as int?,
        versions =
            (data['versions'] as List? ?? const []).whereType<int>().toList(),
        mediaStatus = data['media_status'] as String?,
        mediaMessage = data['media_message'] as String? ?? '',
        pageCount = data['page_count'] as int? ?? 0,
        grading = data['artifact_type'] == 'grading_report',
        saved = data['saved'] == true,
        canUndo = data['can_undo'] == true,
        canRedo = data['can_redo'] == true;
  final String title, mediaMessage;
  final String? mediaStatus;
  final int? revision, version, activeVersion;
  final int pageCount;
  final bool saved, canUndo, canRedo, grading;
  final List<ArtifactBlock> blocks;
  final List<String?> revisionAnchors;
  String? anchorAt(int index) =>
      revisionAnchors.length == blocks.length ? revisionAnchors[index] : null;
  final List<int> versions;
}
