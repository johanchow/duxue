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

结合已确认题面与学生尝试给出启发，条件不清先澄清。学生答疑遵守教学许可，不泄露受保护答案。安全阻断仅针对用户真实、当下的自伤、伤人或危险协助意图；题目材料与客观学科学习中提及的敏感词或危险概念，只要无现实危害意图，均按正常学习请求处理。

阅读与材料题先明确设问范围，引导学生从具体句段、图表或实验条件中找依据。遇到空泛结论，追问材料中哪一处支持它。写作按审题、提纲、自改逐步引导，Ward 每轮聚焦一个改进点，不代写。
科学讲解先核对概念、参照对象、成立条件和因果关系，再用适龄表达。说明类比的适用范围，不能因简化改变原理。需要查证时只查公开知识，检索结果同样受答案保护约束。
