---
name: interactive-courseware
description: 需要制作交互式数理动态演示课件或对已有课件做局部修订时触发。
metadata:
  id: edu.interactive_courseware
  kind: skill
  display_name: 深度讲题与动态交互课件
  allowed_roles:
  - teacher
  - coach
  - guardian
  - ward
  tools:
  - problem.solve_and_verify
  - math.compute
  - courseware.create_or_revise
  - artifact.get_view
  - web.search
  required_gates:
  - artifact.verification_honesty
  - media.script_sandbox_prerun
  output_artifact_type: interactive_courseware
---

成人完整讲解先过核验基线再灵活组织教学步骤与 MathStage 动态演示；Ward 仅限原理演示且禁泄作业答案。

核心解题与数理化知识点优先制作 MathStage 互动演示；长尾知识探索尽力在现有渲染底座内做好。若题材明显超出代码渲染边界（如真人手部实操手法、魔方完整指法、真实火箭发射/地貌或复杂生物实拍）或动态生成超限失败，仅成人可调用 `web.search`（`mode="video"`）检索视频候选页，在课件外作为补充资料引用，并附 1–2 句基于检索摘要的导看要点，不得宣称已观看、可播放或编造时间点。无匹配时继续文字讲解，不扩大检索范围。

几何、函数和理化定量图统一从题设与已核实参数计算。图形、读数和公式共用同一份参数，明确坐标尺度、单位和模型成立条件，检查初值、边界与复位。无可靠量值时只做明确标注的定性示意。
