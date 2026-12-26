---
name: creative-studio
description: 整理可导出 PDF/DOCX/PPTX/PNG 的文档或图文材料（如从图片提取题目、去除手写作答、原图无损裁切配图并排版成练习卷/资料），或发起画图、思维导图、知识卡片、绘本故事及朗读音频创作时触发。
metadata:
  id: edu.creative_studio
  kind: skill
  display_name: 多模态文档整理与创意共创
  allowed_roles:
  - teacher
  - coach
  - guardian
  - ward
  tools:
  - study.get_focus_state
  - diagram.render_and_verify
  - media.generate_image
  - media.generate_audio
  - media.edit_image
  - media.parse_attachment
  - image.inspect_crop
  - image.crop_region
  - image.annotate_overlay
  - web.search
  - artifact.create_or_revise
  - artifact.get_view
  - artifact.compile_export
  required_gates:
  - ward.anti_ghostwriting
  output_artifact_type: creative_work
---

Ward 端若处于活跃 Sprint 且偏题娱乐先温和提醒专注；识别为课内作文/作业时切启发共创禁代写成品；自由创作交付可局部修改的 creative_work。
