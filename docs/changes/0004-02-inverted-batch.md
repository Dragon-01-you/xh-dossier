script: scripts/02_four_way_match.py
status: modified

## 改前

{"run_id": "02-before-legacy-sample", "step": "02_four_way_match", "counter_version": "v1", "input_count": 10, "output_count": 3, "new_count": 3, "actor": "main", "exit_code": 0, "seconds": 0.02, "timestamp": "2026-11-29T09:55:00+08:00", "note": "同一 10 条脱敏样例；legacy 全对路径，clusters=3"}

## 改后

{"run_id": "02-after-inverted-sample", "step": "02_four_way_match", "counter_version": "v1", "input_count": 10, "output_count": 4, "new_count": 4, "actor": "main", "exit_code": 0, "seconds": 0.03, "timestamp": "2026-11-29T09:56:00+08:00", "note": "同一 10 条脱敏样例；inverted 锚词倒排路径，clusters=4，pairs=21"}

## 差异

- `run_id`: 02-before-legacy-sample → 02-after-inverted-sample
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 3 → 4
- `new_count`: 3 → 4
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 0.02 → 0.03
- `timestamp`: 2026-11-29T09:55:00+08:00 → 2026-11-29T09:56:00+08:00
- `note`: 同一 10 条脱敏样例；legacy 全对路径，clusters=3 → 同一 10 条脱敏样例；inverted 锚词倒排路径，clusters=4，pairs=21

## 依据

- 公平对照：同一个 `work/gate_index.db`（10 条脱敏样例），只切 `--cluster-mode legacy` / `inverted`。
- 真实全量：11,419 条，inverted all 48.9 秒，1,360,856 对候选，1,164 个多成员簇；旧路径在 11,196 条时 `MemoryError`，493.263 秒。
- user-only：5,276 条，10.7 秒，519,909 对候选，495 个多成员簇。
- 本改动只做召回，不做“有据判断”；`320 passed` 见 PR 说明。
