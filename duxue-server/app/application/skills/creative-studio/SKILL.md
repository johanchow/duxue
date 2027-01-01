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

对于真人实操或真实实拍更清晰的长尾知识探索，仅成人可调用 `web.search`（`mode="video"`），成人文档仅提交本轮返回的 `video_ref` 和 watch_guide，来源由服务端填充，仅基于检索摘要撰写导看要点，严禁编造 URL 或视频内时间点。

按量绘图优先使用 diagram.render_and_verify。交付 diagram 块时保留 format="parametric"，source 是原始 JSON 字符串，由服务端重算。三边对应 BC、CA、AB，示例 {"kind":"triangle","a":3,"b":4,"c":5}。等高无阻力斜抛用 {"kind":"projectile","speed":10,"angle":45,"gravity":9.8}（米、秒、度）。完全溶解且无损耗时用 {"kind":"solution","solute":10,"solvent":90}（克）。先核对模型适用条件与单位，禁止补造缺失参数或提前展示受保护答案。未覆盖的图只作示意并注明比例限制。
