script: scripts/interview_source.py
status: modified

## 改前

{"run_id": "iv-before-fact-loss", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 6, "output_count": 13, "new_count": 0, "actor": "agent", "exit_code": 0, "seconds": 0.21, "timestamp": "2026-12-04T21:50:36+08:00", "note": "Nova 六阶段访谈：A 级事实 13 条；stage-4 刹车规矩、stage-5 第 3 条红线与黑话、stage-6 全部正反例被静默丢弃"}

## 改后

{"run_id": "iv-after-fact-loss", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 6, "output_count": 29, "new_count": 0, "actor": "agent", "exit_code": 0, "seconds": 0.21, "timestamp": "2026-12-04T21:50:36+08:00", "note": "同一批访谈：A 级事实 29 条；stage-4 3 条准则、stage-5 3 条红线 + 2 条黑话、stage-6 2 正 2 反全部保留"}

## 差异

- `run_id`: iv-before-fact-loss → iv-after-fact-loss
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 13 → 29
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 无变化
- `timestamp`: 无变化
- `note`: Nova 六阶段访谈：A 级事实 13 条；stage-4 刹车规矩、stage-5 第 3 条红线与黑话、stage-6 全部正反例被静默丢弃 → 同一批访谈：A 级事实 29 条；stage-4 3 条准则、stage-5 3 条红线 + 2 条黑话、stage-6 2 正 2 反全部保留

## 依据

- 复现：`D:\xh-user-sim\repo` 六阶段访谈 + 3 份 AfterChat 导出，改前 `build` 报"访谈 A 级 13 条"，但文件里实际写了 20+ 条带标签答案。
- 根因 1：`_normalize` 只剥全角标点，ASCII 逗号留在字符串里，`…，不原地死磕` 与 `…，不先聊工具` 共享垃圾 bigram `,不` + 真实 bigram `工具`，达到阈值 2 被当重复。
- 根因 2：`RULE_VERB_RE` 不含"停手/换路线/上报"，红线第 3 句被当成裸话题标签过滤。
- 根因 3：`黑话`/`已放弃`/`冲突裁决` 没有 slot，整行被忽略。
- 修法：`_normalize` 改为只保留 `isalnum()` 字符；去重阈值改为"至少 2 个 bigram 且覆盖较短事实的 1/3"，避免长句误杀；`RULE_VERB_RE` 补动作词；新增 `lexicon`/`abandoned`/`arbitration` 三个 slot；`load_interview` 对"标签行数 - 解析条数 ≥ 2"打印 `INTERVIEW_FACT_DROP`，让静默丢失变响。
- 回归：新增 `tests/test_issue160_interview_fact_loss.py` 4 条；全量 `pytest` 336 → 340 passed。
