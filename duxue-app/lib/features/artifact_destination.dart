import 'package:flutter/material.dart';
import '../core/api/models/artifact_ref.dart';
import 'education_document.dart';
import 'guardian_courseware/guardian_courseware_page.dart';
import 'ward_creative_work.dart';

enum ArtifactRole { guardian, ward }

Widget artifactDestination(ArtifactRole role, ArtifactRef resource,
        {String? threadId}) =>
    switch ((role, resource.type)) {
      (ArtifactRole.ward, ArtifactType.creative) =>
        WardStoryPage(id: resource.id),
      (ArtifactRole.guardian, ArtifactType.courseware) =>
        GuardianCoursewarePage(
            initialCoursewareId: resource.id,
            initialVersion: resource.version,
            promptText: ''),
      (
        ArtifactRole.guardian,
        ArtifactType.lesson || ArtifactType.grading || ArtifactType.creative
      ) =>
        EducationDocumentPage(
            id: resource.id, version: resource.version, threadId: threadId),
      _ => Scaffold(
          appBar: AppBar(), body: const Center(child: Text('当前版本暂不支持此资源'))),
    };
