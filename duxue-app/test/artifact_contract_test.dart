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
    for (final kind in [
      ...contract['artifact_blocks'],
      ...contract['reference_blocks']
    ]) {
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

  test('共享样本绑定准确的音频路径、舞台版本和不可用状态', () {
    final samples = contract['block_samples'];
    final audio = ArtifactBlock.parse(samples['audio']) as AudioBlock;
    expect(audio.source!.url, samples['audio']['data_url']);
    expect(audio.source!.version, 3);
    expect(audio.source!.matches('other', 3), isFalse);
    expect(audio.source!.matches(audio.source!.artifactId!, 2), isFalse);
    for (final url in [
      '//example.com',
      'https://x:y@example.org/a.mp3',
      'http://example.org/a.mp3',
      '/api/v1/private',
      '/api/../outside',
      'data:text/html;base64,YQ==',
      '/api/v1/artifacts/sample/audio/x?version=0'
    ]) {
      expect(AudioSource.parse(url, ''), isNull);
    }
    expect(
        AudioSource.parse('https://cdn.example.org/read.mp3', '')!.artifactId,
        isNull);
    expect(AudioSource.parse(audio.source!.url, 'other'), isNull);
    final stage = ArtifactBlock.parse(samples['stage']) as StageReferenceBlock;
    expect(stage.target, (id: samples['stage']['artifact_id'], version: 2));
    for (final raw in [
      samples['missing_stage'],
      {...samples['stage'], 'stage_summary': {}},
      for (final version in [0, -1, 2.5, '2'])
        {
          ...samples['stage'],
          'stage_summary': {
            ...samples['stage']['stage_summary'],
            'version': version
          }
        }
    ]) {
      expect((ArtifactBlock.parse(raw) as StageReferenceBlock).target, isNull);
    }
    final video = ArtifactBlock.parse(samples['video']) as VideoRefBlock;
    expect(video.hasValidUrl, isTrue);
    expect(video.hasValidEmbedUrl, isTrue);
    expect(video.sourceDomain, 'www.bilibili.com');
    expect(
      (ArtifactBlock.parse({'kind': 'video_ref', 'source_url': 'javascript:alert(1)', 'embed_url': 'https://evil.example/embed'})
              as VideoRefBlock)
          .hasValidEmbedUrl,
      isFalse,
    );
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
