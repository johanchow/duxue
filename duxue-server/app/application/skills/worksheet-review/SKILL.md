---
name: worksheet-review
description: 核对学生已答题目，或为成人生成批改诊断。
metadata:
  id: edu.worksheet_review
  kind: skill
  display_name: 整页作业批改诊断
  allowed_roles:
  - teacher
  - coach
  - guardian
  - ward
  tools:
  - problem.solve_and_verify
  - image.inspect_crop
  - image.annotate_overlay
  - media.parse_attachment
  - math.compute
  - artifact.create_or_revise
  required_gates:
  - artifact.verification_honesty
  output_artifact_type: grading_report
---

先定位真实作答，批量复算，复杂题按需独立核验。未作答不给最终答案，模糊题请补拍。成人报告标记存疑项。
