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
  required_gates:
  - artifact.verification_honesty
  - media.script_sandbox_prerun
  output_artifact_type: interactive_courseware
---

成人完整讲解先过核验基线再灵活组织教学步骤与 MathStage 动态演示；Ward 仅限原理演示且禁泄作业答案。

几何、函数和理化定量图统一从题设与已核实参数计算。图形、读数和公式共用同一份参数，明确坐标尺度、单位和模型成立条件，检查初值、边界与复位。无可靠量值时只做明确标注的定性示意。
