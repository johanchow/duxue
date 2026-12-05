import 'dart:convert';
import 'dart:io';
import 'package:duxue_app/shared/renderers/chemistry_tex.dart';
import 'package:duxue_app/core/api/models/courseware_failure.dart';

import 'package:duxue_app/core/api/models/artifact_block.dart';
import 'package:duxue_app/core/api/models/artifact_ref.dart';
import 'package:duxue_app/features/artifact_destination.dart';
import 'package:duxue_app/features/education_document.dart';
import 'package:duxue_app/features/ward_creative_work.dart';
import 'package:duxue_app/shared/renderers/block_registry.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test(
      'chemistry formulas render subscripts, reactions and explicit ionic charges',
      () {
    expect(chemistryTex(r'\ce{2H2 + O2 -> 2H2O}'),
        r'2\mathrm{H}_{2} + \mathrm{O}_{2} \rightarrow  2\mathrm{H}_{2}\mathrm{O}');
    expect(chemistryTex(r'\ce{SO4^{2-}}'), r'\mathrm{S}\mathrm{O}_{4}^{2-}');
    expect(chemistryTex(r'\ce{H2+O2}'), r'\mathrm{H}_{2}+\mathrm{O}_{2}');
    expect(chemistryTex(r'\ce{X@Y}'), r'\ce{X@Y}');
  });

  final contract =
      jsonDecode(File('../contracts/render/contract.json').readAsStringSync());
  test('artifact references and all published content blocks parse', () {
    expect(ArtifactType.values.map((type) => type.wire),
        unorderedEquals(contract['artifact_types']));
    expect(
        coursewareFailures.keys,
        unorderedEquals([
          ...contract['courseware_failure_reasons'],
          ...contract['legacy_courseware_failure_reasons'],
        ]));
    expect(gradingLabels.keys, unorderedEquals(contract['grading_statuses']));
    for (final kind in contract['artifact_blocks']) {
      expect(ArtifactBlock.parse({'kind': kind}), isNot(isA<UnknownBlock>()),
          reason: kind);
    }
    expect(ArtifactBlock.parse({'kind': 'future'}), isA<UnknownBlock>());
    final scored = ArtifactBlock.parse(
            {'kind': 'grading_item', 'score_earned': 0, 'page': 'invalid'})
        as QuestionBlock;
    expect(scored.earned, 0);
    expect(scored.possible, isNull);
    expect(scored.page, isNull);
  });

  test(
      'the same creative reference opens distinct role-specific detail protocols',
      () {
    const work = ArtifactRef('work', ArtifactType.creative, 2);
    expect(artifactDestination(ArtifactRole.ward, work), isA<WardStoryPage>());
    final guardian = artifactDestination(ArtifactRole.guardian, work)
        as EducationDocumentPage;
    expect(guardian.id, 'work');
    expect(guardian.version, isNull);
  });
}
