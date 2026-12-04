script: scripts/04_bootstrap_kit.py
status: modified

## 改前

{"run_id": "mainline-before-action-gate", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 4, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.31, "timestamp": "2026-12-04T23:12:00+08:00", "note": "主线候选只要求第一人称或“我的”；纯存在句（“Notion 里有个产品库，本地 D:\\notes 只是行业资料”）凭项目词可能误入当前主线候选"}

## 改后

{"run_id": "mainline-after-action-gate", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 4, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.30, "timestamp": "2026-12-04T23:16:40+08:00", "note": "主线候选必须带第一人称动作特征（正在做 / 在推进 / 卡在 / 计划 / 准备 / 目标是 / 我要做…）；纯存在句、静态描述降级出主线区，不进当前主线候选"}

## 差异

- `run_id`: mainline-before-action-gate → mainline-after-action-gate
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 0.31 → 0.30
- `timestamp`: 2026-12-04T23:12:00+08:00 → 2026-12-04T23:16:40+08:00
- `note`: 主线候选只要求第一人称或“我的”；纯存在句（“Notion 里有个产品库，本地 D:\notes 只是行业资料”）凭项目词可能误入当前主线候选 → 主线候选必须带第一人称动作特征（正在做 / 在推进 / 卡在 / 计划 / 准备 / 目标是 / 我要做…）；纯存在句、静态描述降级出主线区，不进当前主线候选

## 依据

- 写入点定位：`02_four_way_match.py` 没有主线槽位（只做话题聚类与护栏）；主线候选的真正写入点是 `04_bootstrap_kit.py` 的 `candidate_sentence(..., "mainline")` 分支，规则加在该分支。
- 夹具复现：`Notion 里有个产品库，本地 D:\notes 只是行业资料。` 不再进入主线候选；动作句「我正在做 Agent 多人对话聚合系统，目前卡在测试环节…」仍正常进入主线区。
- 回归：新增 `tests/test_mainline_action_gate.py` 3 条（单句存在句排除 / 动作句保留 / build_kit 级别存在句不进身份与主线区）。
- 访谈 A 级主线条目不走这条 raw 闸门：本人在访谈里确认的主线仍按 A 级基准入稿，规则只约束 raw 回填候选。
