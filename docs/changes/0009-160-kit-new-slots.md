script: scripts/04_bootstrap_kit.py
status: modified

## 改前

{"run_id": "kit-before-new-slots", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 13, "output_count": 6, "new_count": 0, "actor": "agent", "exit_code": 0, "seconds": 1.10, "timestamp": "2026-12-04T21:50:36+08:00", "note": "01 当前主线候选 2 条（含 1 条 Notion 知识库陈述 B 级噪声）；03 无黑话节；04 A 级正反例 3 条"}

## 改后

{"run_id": "kit-after-new-slots", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 29, "output_count": 6, "new_count": 0, "actor": "agent", "exit_code": 0, "seconds": 1.10, "timestamp": "2026-12-04T21:50:36+08:00", "note": "01 当前主线候选 1 条，B 级 raw 移入二之二；03 新增黑话与别名 2 条；04 A 级正反例 13 条（7 正 6 反）；AGENTS 新增冲突裁决 1 条"}

## 差异

- `run_id`: kit-before-new-slots → kit-after-new-slots
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 13 → 29
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 无变化
- `timestamp`: 无变化
- `note`: 01 当前主线候选 2 条（含 1 条 Notion 知识库陈述 B 级噪声）；03 无黑话节；04 A 级正反例 3 条 → 01 当前主线候选 1 条，B 级 raw 移入二之二；03 新增黑话与别名 2 条；04 A 级正反例 13 条（7 正 6 反）；AGENTS 新增冲突裁决 1 条

## 依据

- 同一 Nova bundle（29 条 A 级事实）重跑 `xh.py build`，只切 `scripts/04_bootstrap_kit.py`。
- 01：`当前主线候选` 只放 A 级；有访谈主线时，raw 主线候选移到 `## 二之二、raw 回填的主线候选（B 级，未签字，不覆盖访谈）`，避免"Notion 产品库"这类知识库陈述冒充主线；`blind` 的 `.expected.json` 主线从 2 条降为 1 条。
- 03：`lexicon` slot 渲染为 `## 二之二、黑话与别名（访谈原话，A 级）`；无黑话时才保留"需本人补录"的兜底句。
- 04：`positive`/`negative` 不再被上游去重截断，A 级正反例 3 → 13 条。
- AGENTS：`arbitration` slot 渲染为"本人定下的冲突裁决（访谈 A 级）"，写清"不替本人选边"。
- 回归：`xh.py build` → `VALIDATE_OK` + `SCORECARD_OK`；`review --confirm` → `verify --strict` → `blind --score` = `BLIND_PASS`（Q1/Q2/Q3 全 PASS）。
