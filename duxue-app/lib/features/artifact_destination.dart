import 'package:flutter/material.dart';
import '../core/api/models/artifact_ref.dart';
import 'education_document.dart';
import 'artifact/interactive_stage.dart';
import 'artifact/ward_stage_page.dart';
import 'guardian_courseware/guardian_courseware_page.dart';
import 'ward_creative_work.dart';

enum ArtifactRole { guardian, ward }

Widget artifactDestination(ArtifactRole role, ArtifactRef resource,
        {String? threadId, StageAsk? onAsk, PickedAsk? onPickedAsk}) =>
    switch ((role, resource.type)) {
      (ArtifactRole.ward, ArtifactType.courseware) =>
        WardStagePage(id: resource.id, threadId: threadId, onAsk: onAsk),
      (ArtifactRole.ward, ArtifactType.creative) =>
        WardStoryPage(id: resource.id),
      (ArtifactRole.guardian, ArtifactType.courseware) =>
        GuardianCoursewarePage(
            threadId: threadId,
            onAsk: onAsk,
            onPickedAsk: onPickedAsk,
            initialCoursewareId: resource.id,
            initialVersion: resource.version,
            promptText: ''),
      (
        ArtifactRole.guardian,
        ArtifactType.lesson || ArtifactType.grading || ArtifactType.creative
      ) =>
        EducationDocumentPage(id: resource.id, threadId: threadId),
      _ => Scaffold(
          appBar: AppBar(), body: const Center(child: Text('当前版本暂不支持此资源'))),
    };
