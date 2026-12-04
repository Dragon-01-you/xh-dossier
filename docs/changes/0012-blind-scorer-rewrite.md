script: scripts/blind_test.py
status: modified

## 改前

{"run_id": "blind-b1-before", "step": "blind_score", "counter_version": "v1", "input_count": 7, "output_count": 3, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 0.000, "timestamp": "2026-12-04T23:26:57+08:00", "note": "基线 main@af48b10：代号命中即过；否则 bigram 交集 ≥2 即过；无否定反转检测、无锚词命中率门槛、无 OUT_OF_KIT 检查；Q2 题干要求写代号（如 1A）"}

## 改后

{"run_id": "blind-b1-after", "step": "blind_score", "counter_version": "v1", "input_count": 7, "output_count": 3, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 0.000, "timestamp": "2026-12-04T23:26:57+08:00", "note": "评分器重写：预期答案剥标签前缀与｜原文尾巴；标签/rubric 词不参与匹配；锚词命中率 ≥60% 才过；否定反转按单条要点绑定（要点自身含否定词 + 答案含松口词 + 该要点命中率 ≥0.4 且未过 60% 锚词线），不再整题全局误杀；档案全文没有的实词标 OUT_OF_KIT；真实答卷仍 3/3 PASS；题干改为列出要点即可，代号非评分必需"}

## 差异

- `run_id`: blind-b1-before → blind-b1-after
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 无变化
- `timestamp`: 无变化
- `note`: 基线 main@af48b10：代号命中即过；否则 bigram 交集 ≥2 即过；无否定反转检测、无锚词命中率门槛、无 OUT_OF_KIT 检查；Q2 题干要求写代号（如 1A） → 评分器重写：预期答案剥标签前缀与｜原文尾巴；标签/rubric 词不参与匹配；锚词命中率 ≥60% 才过；否定反转按单条要点绑定（要点自身含否定词 + 答案含松口词 + 该要点命中率 ≥0.4 且未过 60% 锚词线），不再整题全局误杀；档案全文没有的实词标 OUT_OF_KIT；真实答卷仍 3/3 PASS；题干改为列出要点即可，代号非评分必需

## 依据

- 复现：`measure_blind.py` 用同一套 bootstrap 样例档案，分别加载基线 `blind_test.py` 与当前脚本对同一份真实答卷评分；改前/改后均 3/3 PASS（facts=7）。
- 改动：新增 `LABEL_STOP_WORDS` / `NEGATION_TERMS` / `LOOSE_TERMS` / `ANCHOR_HIT_RATIO`；`_strip_expected` 去前缀与尾巴；`_anchors` / `_answer_chunks` 做去标签词后的锚词切分；`_score_question` 依次判否定反转 → 锚词命中率 → OUT_OF_KIT；`score_answers` 透传 kit 语料并回传 `hit_ratio / anchors_total / anchors_hit / negation_reversal / out_of_kit`。
- 回归：`tests/test_b1_bleed_gates.py` 覆盖真实答卷 PASS、否定反转 FAIL、正确复述规则 +「不确定的可以先标 [待确认]」仍 PASS、离题锚词不足 FAIL、部分命中低于阈值 FAIL、OUT_OF_KIT 实词标警、四条错答案整体 FAIL。
