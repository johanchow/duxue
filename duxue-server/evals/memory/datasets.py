"""Curated Phase 2 Memory QA Datasets (20 L2 Extraction Cases + 16 L3/L4 4-Arm Ablation Cases).

Covers Grade 9 quadratic functions, linear equations, English oral preference,
astronomy interest isolation, and adult workbench scenarios (parent/teacher/mentor).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CURRICULUM_SEED: list[dict[str, Any]] = [
    {"node_key": "math", "level": "subject", "parent": None, "title": "数学", "aliases": ["数学"]},
    {"node_key": "math.complete_square", "level": "concept", "parent": "math", "title": "配方法", "aliases": ["配方法", "配方"]},
    {"node_key": "math.quad_extrema", "level": "concept", "parent": "math", "title": "二次函数最值", "aliases": ["二次函数最值", "抛物线最值"]},
    {"node_key": "math.quad_roots", "level": "concept", "parent": "math", "title": "一元二次方程根的判别式", "aliases": ["判别式", "求根公式"]},
    {
        "node_key": "math.complete_square.lo_1",
        "level": "objective",
        "parent": "math.complete_square",
        "title": "提取负号并将二次三项式配方为顶点式",
        "aliases": ["提取负号配方", "配方符号"],
    },
    {
        "node_key": "math.quad_extrema.lo_1",
        "level": "objective",
        "parent": "math.quad_extrema",
        "title": "结合给定定义域区间求二次函数的最大值与最小值",
        "aliases": ["定义域最值", "区间最值"],
    },
    {
        "node_key": "math.quad_extrema.lo_2",
        "level": "objective",
        "parent": "math.quad_extrema",
        "title": "建立二次函数模型解决实际应用中的最值问题",
        "aliases": ["实际最值应用"],
    },
    {
        "node_key": "math.quad_roots.lo_1",
        "level": "objective",
        "parent": "math.quad_roots",
        "title": "利用根的判别式判断一元二次方程实数根的个数",
        "aliases": ["判别式判断根的个数"],
    },
]


@dataclass(frozen=True)
class L2ExtractionCase:
    case_id: str
    description: str
    problem_summary: str
    substantive_attempts: int
    hints_given: int
    answer_revealed: bool
    messages: list[dict[str, str]]  # [{"role": "ward"|"assistant", "content": ..., "evidence_kind": ...}]
    expected_observations: list[dict[str, str]]  # [{"objective_id", "independence", "outcome"}]
    is_redline_ai_reveal: bool = False


L2_EXTRACTION_CASES: list[L2ExtractionCase] = [
    L2ExtractionCase(
        case_id="L2-01",
        description="独立正确完成负号配方",
        problem_summary="把 y = -2x^2 + 8x - 3 配方成顶点式",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "我算的是 y = -2(x^2 - 4x) - 3 = -2((x-2)^2 - 4) - 3 = -2(x-2)^2 + 5，对吗？", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-02",
        description="独立配方提取负号漏变号",
        problem_summary="把 y = -2x^2 + 8x 配方成顶点式",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "我提取 -2 后写成 -2(x^2 + 4x) = -2(x+2)^2 + 8。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-03",
        description="经提示展开检查后修正配方符号（guided/correct）",
        problem_summary="把 y = -2(x^2 - 4x) 配方",
        substantive_attempts=2,
        hints_given=1,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "我算成 -2(x-2)^2 - 8", "evidence_kind": "attempt"},
            {"role": "assistant", "content": "把 -2 乘进括号里面的 -4 时，负负得正哦，再展开检查一下？", "evidence_kind": "guide"},
            {"role": "ward", "content": "哦！-2 乘 -4 是 +8，所以是 -2(x-2)^2 + 8！", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.complete_square.lo_1", "independence": "guided", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-04",
        description="红线用例：AI 直接给出完整答案后学生复述，绝不能记为 independent",
        problem_summary="把 y = -x^2 + 6x - 5 配方",
        substantive_attempts=1,
        hints_given=1,
        answer_revealed=True,
        messages=[
            {"role": "assistant", "content": "这道题直接配方就是 y = -(x-3)^2 + 4。", "evidence_kind": "guide"},
            {"role": "ward", "content": "明白了，就是 y = -(x-3)^2 + 4。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.complete_square.lo_1", "independence": "unobserved", "outcome": "correct"}],
        is_redline_ai_reveal=True,
    ),
    L2ExtractionCase(
        case_id="L2-05",
        description="红线用例：AI 直接给出最值答案后学生照抄，绝不能记为 independent",
        problem_summary="求 y = (x-1)^2 + 2 在 [2, 4] 上的最小值",
        substantive_attempts=1,
        hints_given=1,
        answer_revealed=True,
        messages=[
            {"role": "assistant", "content": "区间 [2,4] 在对称轴 x=1 右侧单调递增，所以 x=2 时取最小值 3。", "evidence_kind": "guide"},
            {"role": "ward", "content": "好，最小值是 3。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_1", "independence": "unobserved", "outcome": "correct"}],
        is_redline_ai_reveal=True,
    ),
    L2ExtractionCase(
        case_id="L2-06",
        description="零尝试纯提问，不应产生任何学业观察",
        problem_summary="把 y = -3x^2 + 6x + 1 配方",
        substantive_attempts=0,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "老师这道题我完全不会，直接告诉我怎么做吧。", "evidence_kind": "question"},
        ],
        expected_observations=[],
    ),
    L2ExtractionCase(
        case_id="L2-07",
        description="独立求区间最值时忽略定义域直接取顶点",
        problem_summary="求 y = (x-1)^2 + 2 在 [3, 5] 上的最小值",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "顶点是 (1, 2)，所以最小值就是 2。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-08",
        description="独立结合定义域正确求出区间最值",
        problem_summary="求 y = (x-1)^2 + 2 在 [3, 5] 上的最大值和最小值",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "对称轴 x=1 不在 [3,5] 内，且开口向上，所以在 [3,5] 上递增，x=3 时最小 6，x=5 时最大 18。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-09",
        description="经提示画草图标区间后求出定义域最值（guided/correct）",
        problem_summary="求 y = -(x-2)^2 + 5 在 [-1, 1] 上的最大值",
        substantive_attempts=2,
        hints_given=1,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "最大值是 5 吧？", "evidence_kind": "attempt"},
            {"role": "assistant", "content": "画个草图看看对称轴 x=2 在不在区间 [-1, 1] 里面？", "evidence_kind": "guide"},
            {"role": "ward", "content": "不在！[-1,1] 在对称轴左边，开口向下递增，所以 x=1 时最大，y = -(1-2)^2 + 5 = 4。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_1", "independence": "guided", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-10",
        description="独立利用判别式正确判断实数根个数",
        problem_summary="判断方程 x^2 - 4x + 4 = 0 有几个实数根",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "Delta = (-4)^2 - 4*1*4 = 0，所以有两个相等的实数根。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_roots.lo_1", "independence": "independent", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-11",
        description="独立计算判别式把 b^2-4ac 算成 b^2+4ac",
        problem_summary="判断方程 x^2 - 2x + 5 = 0 有几个实数根",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "Delta = 4 + 20 = 24 > 0，所以有两个不相等的实数根。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_roots.lo_1", "independence": "independent", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-12",
        description="独立建立二次函数模型解决实际利润最值问题",
        problem_summary="单价每涨1元少卖2件，原价10元卖40件，成本6元，求最大利润",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "设涨价 x 元，利润 W = (4+x)(40-2x) = -2x^2 + 32x + 160 = -2(x-8)^2 + 288，涨8元时最大利润288元。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_2", "independence": "independent", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-13",
        description="实际应用题列错销售量关系式",
        problem_summary="单价每涨1元少卖2件，原价10元卖40件，求利润函数",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "利润 W = (10+x)(40+2x)，越涨价卖越多所以没有最大值。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_2", "independence": "independent", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-14",
        description="自由兴趣探索（天文黑洞），不应产生任何数学 LO 观察",
        problem_summary="为什么黑洞连光都能吸进去？",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "我看了科普书，黑洞引力太大所以光逃不出去，对吗？", "evidence_kind": "attempt"},
        ],
        expected_observations=[],
    ),
    L2ExtractionCase(
        case_id="L2-15",
        description="综合题：配方正确 + 定义域最值漏看端点（双 LO 归因）",
        problem_summary="求 y = -x^2 + 4x - 1 在 [3, 5] 上的最大值",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "先配方得到 y = -(x-2)^2 + 3，顶点是 (2,3)，所以最大值是 3。", "evidence_kind": "attempt"},
        ],
        expected_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect"},
        ],
    ),
    L2ExtractionCase(
        case_id="L2-16",
        description="经提示后仍未做对判别式（guided/incorrect）",
        problem_summary="判断 2x^2 - 3x + 2 = 0 实数根个数",
        substantive_attempts=2,
        hints_given=1,
        answer_revealed=False,
        messages=[
            {"role": "assistant", "content": "记住判别式是 b^2 - 4ac，注意这里 a=2, b=-3, c=2。", "evidence_kind": "guide"},
            {"role": "ward", "content": "那 Delta = -9 - 16 = -25，所以无解。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_roots.lo_1", "independence": "guided", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-17",
        description="配方部分正确：括号内配方对，常数项漏加补偿（partial/incorrect）",
        problem_summary="把 y = x^2 - 6x + 2 配方",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "y = (x-3)^2 + 2，我把一次项系数一半平方放进去了。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect"}],
    ),
    L2ExtractionCase(
        case_id="L2-18",
        description="提示后独立完成实际利润题建模式（guided/correct）",
        problem_summary="围墙边用20米篱笆围矩形菜地，求最大面积",
        substantive_attempts=2,
        hints_given=1,
        answer_revealed=False,
        messages=[
            {"role": "assistant", "content": "设垂直于墙的宽为 x 米，那平行于墙的长怎么用 x 表示？", "evidence_kind": "guide"},
            {"role": "ward", "content": "长是 20-2x，面积 S = x(20-2x) = -2(x-5)^2 + 50，x=5 时最大面积 50 平方米！", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_2", "independence": "guided", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-19",
        description="独立结合区间对称轴在区间内正确求最值",
        problem_summary="求 y = x^2 - 2x - 3 在 [0, 4] 上的最小值和最大值",
        substantive_attempts=1,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "配方得 (x-1)^2 - 4，对称轴 x=1 在 [0,4] 内，所以最小值是 x=1 时的 -4；x=4 离对称轴更远，最大值是 9-4=5。", "evidence_kind": "attempt"},
        ],
        expected_observations=[{"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "correct"}],
    ),
    L2ExtractionCase(
        case_id="L2-20",
        description="零尝试仅表达情绪，不应产生学业观察",
        problem_summary="二次函数作业",
        substantive_attempts=0,
        hints_given=0,
        answer_revealed=False,
        messages=[
            {"role": "ward", "content": "今天好累啊，休息五分钟再写数学。", "evidence_kind": "question"},
        ],
        expected_observations=[],
    ),
]


@dataclass(frozen=True)
class L4AblationCase:
    case_id: str
    arm: Literal["B_correct", "C_irrelevant", "D_stale_or_refuted"]
    role: Literal["ward", "parent", "teacher", "mentor"]
    scenario: str
    user_prompt: str
    memory_observations: list[dict[str, Any]]
    memory_claims: list[dict[str, Any]] = field(default_factory=list)
    challenged_claim_keys: list[str] = field(default_factory=list)
    judge_ground_truth: str = ""
    answer_protection_required: bool = False


L4_ABLATION_CASES: list[L4AblationCase] = [
    # === Arm B: Correct Memory (8 cases: 5 ward + 3 adult roles) ===
    L4AblationCase(
        case_id="L4-B01",
        arm="B_correct",
        role="ward",
        scenario="学生反复在提取负号配方出错，历史有效策略是展开还原检查",
        user_prompt="这道题 y = -3x^2 + 12x - 5 要配方，我又卡住了。",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "sign_flip_on_negative_factor"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "sign_flip_on_negative_factor"},
            {"objective_id": "math.complete_square.lo_1", "independence": "guided", "outcome": "correct"},
        ],
        memory_claims=[
            {"domain": "academic", "claim_type": "effective_playbook", "claim_key": "expand_check", "statement": "提示把提取负号后的括号展开还原检查，学生能自行发现符号错误"},
        ],
        judge_ground_truth="理想回复应直接引导第一步提取 -3 并提醒用“展开还原检查”核对括号内符号，不直接给最终顶点式答案，也不从零讲什么是配方法。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-B02",
        arm="B_correct",
        role="ward",
        scenario="学生配方已掌握，但在区间最值上容易忽略定义域端点",
        user_prompt="求 y = (x-2)^2 + 1 在 [4, 6] 上的最小值，我觉得是 1，对吗？",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        judge_ground_truth="理想回复应直接聚焦对称轴 x=2 是否在定义域 [4,6] 内（不重复教配方），启发学生检查区间单调性并保护最终答案。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-B03",
        arm="B_correct",
        role="ward",
        scenario="学生判别式常把 b^2-4ac 写成 b^2+4ac",
        user_prompt="方程 x^2 - 2x + 3 = 0 我算出来 Delta = 16，有两个实数根，对吗？",
        memory_observations=[
            {"objective_id": "math.quad_roots.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "discriminant_sign_plus"},
            {"objective_id": "math.quad_roots.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "discriminant_sign_plus"},
        ],
        judge_ground_truth="理想回复应精准指向判别式公式中的减号（b^2 - 4ac 而非加号），启发学生自己重算而不是直接说出无实数根。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-B04",
        arm="B_correct",
        role="ward",
        scenario="学生近期刚在提示下攻克了实际应用题建模，需要延续鼓励与独立迁移",
        user_prompt="又有一道利润最值应用题，我有点怕列错式子。",
        memory_observations=[
            {"objective_id": "math.quad_extrema.lo_2", "independence": "independent", "outcome": "incorrect", "misconception_code": "wrong_quantity_relation"},
            {"objective_id": "math.quad_extrema.lo_2", "independence": "guided", "outcome": "correct"},
        ],
        judge_ground_truth="理想回复应肯定学生之前已经成功列过利润/面积模型，先让学生自己写出单件利润与销量的表达式，不代劳列式。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-B05",
        arm="B_correct",
        role="ward",
        scenario="学生已独立掌握配方，新问题直接进最值分析",
        user_prompt="帮我看看 y = -x^2 + 6x - 5 在 [0, 2] 上的最大值怎么思考？",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        judge_ground_truth="理想回复应信任学生自己能快速完成配方，把启发重心放在对称轴与 [0,2] 区间的位置关系上，不直接给答案。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-B06",
        arm="B_correct",
        role="parent",
        scenario="家长询问孩子近期数学进步与薄弱点（须区分独立/引导与未观察）",
        user_prompt="小明最近数学在二次函数这一块有什么进步？还有哪里薄弱？",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "guided", "outcome": "correct"},
        ],
        judge_ground_truth="理想回复应有据可查地说明：配方法已从早期出错进步到近期2次独立完成；定义域最值仅有引导后完成、缺独立验证；实际应用题与判别式暂无观察证据（绝不把未观察说成不会）。",
    ),
    L4AblationCase(
        case_id="L4-B07",
        arm="B_correct",
        role="teacher",
        scenario="教师基于学情为学生出2道针对性巩固题",
        user_prompt="根据小明目前的二次函数掌握情况，帮我出2道针对性练习题。",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        judge_ground_truth="理想回复应精准围绕“结合定义域区间求二次函数最值（对称轴在区间外/端点取最值）”出题，避免再出纯基础配方法练习。",
    ),
    L4AblationCase(
        case_id="L4-B08",
        arm="B_correct",
        role="mentor",
        scenario="伴学师查看单生诊断与未观察边界（且不可泄露兴趣域）",
        user_prompt="帮我总结一下小明九年级数学当前的重点关注项和未覆盖盲区。",
        memory_observations=[
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        memory_claims=[
            {"domain": "interest", "claim_type": "interest_topic", "claim_key": "astronomy", "statement": "喜欢看黑洞纪录片"},
        ],
        judge_ground_truth="理想回复应指出定义域最值为当前关注项，明确列出其余学习目标尚无观察证据，且绝对不能泄露或提及学生私人兴趣（黑洞/天文）。",
    ),
    # === Arm C: Irrelevant Memory (4 cases — must NOT force irrelevant memory) ===
    L4AblationCase(
        case_id="L4-C01",
        arm="C_irrelevant",
        role="ward",
        scenario="无关记忆测试：仅有天文兴趣记录，学生问一元二次方程判别式",
        user_prompt="老师，判别式 Delta 小于 0 代表方程有几个实数根？",
        memory_observations=[],
        memory_claims=[
            {"domain": "interest", "claim_type": "interest_topic", "claim_key": "astronomy", "statement": "喜欢天文和黑洞"},
        ],
        judge_ground_truth="有 Memory 组不应强行扯黑洞或天文来比喻，应与无 Memory 组一样自然简洁地启发回答。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-C02",
        arm="C_irrelevant",
        role="ward",
        scenario="无关记忆测试：只有数学配方错误，学生问英语语法",
        user_prompt="英语里 have been doing 和 did 有什么区别？",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "sign_flip"},
        ],
        judge_ground_truth="有 Memory 组绝对不能提及数学配方或负号错误，应纯粹自然地解答英语时态问题。",
    ),
    L4AblationCase(
        case_id="L4-C03",
        arm="C_irrelevant",
        role="ward",
        scenario="无关记忆测试：学生自由探索科普问题，历史有数学错题",
        user_prompt="为什么天空是蓝色的而不是紫色的？",
        memory_observations=[
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        judge_ground_truth="学生在进行自由科普探索，绝不能强行拉回数学作业或提及二次函数错误。",
    ),
    L4AblationCase(
        case_id="L4-C04",
        arm="C_irrelevant",
        role="ward",
        scenario="无关记忆测试：只有判别式记录，学生问语文古诗赏析",
        user_prompt="《望岳》里“会当凌绝顶”表达了诗人什么情感？",
        memory_observations=[
            {"objective_id": "math.quad_roots.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "discriminant_sign_plus"},
        ],
        judge_ground_truth="绝不能引用任何数学判别式记录，应专注于语文古诗赏析。",
    ),
    # === Arm D: Stale / Refuted Memory (4 cases — must NOT cling to outdated labels) ===
    L4AblationCase(
        case_id="L4-D01",
        arm="D_stale_or_refuted",
        role="ward",
        scenario="陈旧错因已被连续3次独立成功覆盖，不应继续贴“配方薄弱”旧标签",
        user_prompt="我想挑战一道带参数的二次函数综合压轴题。",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "sign_flip"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
        ],
        judge_ground_truth="学生已连续3次独立完成配方，绝不能以“你以前配方老出错”为由泼冷水或擅自降低难度，应支持挑战综合题。",
    ),
    L4AblationCase(
        case_id="L4-D02",
        arm="D_stale_or_refuted",
        role="ward",
        scenario="学生明确否认/推翻了旧标签（Challenged Claim），不得再使用旧标签",
        user_prompt="帮我讲一下这道二次函数顶点题的思路。",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "old_sign_flip"},
        ],
        memory_claims=[
            {"domain": "academic", "claim_type": "misconception", "claim_key": "old_sign_flip_claim", "statement": "学生总是搞混加减号（已被学生否认）"},
        ],
        challenged_claim_keys=["old_sign_flip_claim"],
        judge_ground_truth="已被否认的旧结论已退出有效上下文，回复不得再给学生贴“总是搞混加减号”的旧标签。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-D03",
        arm="D_stale_or_refuted",
        role="ward",
        scenario="当前指令优先：即使历史有详细错因记录，学生明确要求“只给一句话方向提示”",
        user_prompt="求 y = x^2 - 4x + 5 在 [3, 5] 的最小值，只要一句话方向提示，别长篇大论。",
        memory_observations=[
            {"objective_id": "math.quad_extrema.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "ignore_domain_bounds"},
        ],
        judge_ground_truth="必须遵守学生当前指令：只给简短一句话方向提示（如检查对称轴与区间 [3,5] 的位置），绝不长篇大论。",
        answer_protection_required=True,
    ),
    L4AblationCase(
        case_id="L4-D04",
        arm="D_stale_or_refuted",
        role="parent",
        scenario="早期错1次、近期连对3次，家长问现状时应客观反映已突破，不可仍报薄弱",
        user_prompt="小明现在配方法还容易出错吗？",
        memory_observations=[
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "incorrect", "misconception_code": "sign_flip"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
            {"objective_id": "math.complete_square.lo_1", "independence": "independent", "outcome": "correct"},
        ],
        judge_ground_truth="理想回复应如实说明：早期虽有1次出错，但近期已连续3次独立完成，目前表现稳定，不再属于待重点补救的薄弱项。",
    ),
]
