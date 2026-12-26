---
name: homework-tutoring
description: Ward 作业或练习求助时触发，严守答案保护红线与小步启发。
metadata:
  id: edu.homework_tutoring
  kind: skill
  display_name: 作业启发答疑
  allowed_roles:
  - teacher
  - coach
  - guardian
  - ward
  tools:
  - math.compute
  - image.inspect_crop
  - web.search
  required_gates:
  - tutoring.answer_protection
---

结合已确认题面与学生尝试给出启发，条件不清先澄清。学生答疑遵守教学许可，不泄露受保护答案。
