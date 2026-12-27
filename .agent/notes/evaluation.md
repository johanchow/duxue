# 评估与记忆边界

2026-11-28 起，晚间客观报告独立交付。晚报根、不可变版本与家长收件箱保留。迁移 48 重命名报告表，49 清除已退场的主观自评表。“今日无可核验答疑”可正常交付。创作兴趣独立记录，作业和探索时长暂缓核算。见[评估设计](../../docs/technical/domain-evaluation.md)。

独立证据存放在版本的 source_vector。资源重开、原对话清空与每日证据归属分别验收。

2026-12-16 第五阶段。纯图片消息不填充默认话术，引用展开后的材料不能充当学生贡献。家长取图要绕开按对象键缓存的教学图片读取器，先检查绑定和原对话可见性，再对当前字节核对指纹。报告按本地日截止时刻读取同一批消息，避免可变的问题状态改写早期快照。口语纠正偏好读取最高版本，撤回也占版本。详见[教学证据](../../docs/technical/domain-tutoring.md#多模态教学证据目标扩展)、[晚报](../../docs/technical/domain-evaluation.md#教学证据与补充发布目标扩展)及[记忆](../../docs/technical/domain-memory.md#多来源事实与个性化使用目标扩展)。

- 2026-12-16　[晚报证据](../../docs/technical/domain-evaluation.md)回归要覆盖同一问题在引导前核验通过、引导后尚未通过的组合。仅按问题 ID 限制核验仍会混入首轮判定。
- 2026-12-27　重构 Memory 与公共课标目标设计，明确拆为两个 Domain：[Curriculum](../../docs/technical/domain-curriculum.md)（v1.1，不可变 `release_version` 联合主键、公共 `Subject → Concept → Learning Objective` 支持 `assesses` 多对多与 `requires` 先修 DAG、拆分不直接继承旧掌握度）与 [Memory & Understanding](../../docs/technical/domain-memory.md)（v3.1，清理退场的 `Planning`/`SelfReview` 遗留，L1 增 `EvidenceObservation` 解决综合题步骤归因与全量证据直查、L2 严拆 `ObservedPerformance / EstimatedMastery(uncalibrated) / Presentation` 并记录 `StateHistory` 同档位计数快照、`WardClaim` 承接诊断假设跨天验证与教学干预分级、L3 Knowledge Wiki 增 `invalidated_at` 失效抑制且线上只走确定性 Lint 门禁）。同步修正 [prd-memory.md](../../docs/product/prd-memory.md) 中读学Eye 归属行为域与覆盖率口径。
