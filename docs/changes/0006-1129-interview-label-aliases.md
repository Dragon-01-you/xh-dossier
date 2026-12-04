script: scripts/interview_source.py
status: modified

## 改前

{"run_id": "iv-before-identity-label", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 10, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.17, "timestamp": "2026-12-04T21:33:26+08:00", "note": "身份阶段标签：01 里可用身份条目 0 条"}

## 改后

{"run_id": "iv-after-identity-label", "step": "04_bootstrap_kit", "counter_version": "v1", "input_count": 10, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.17, "timestamp": "2026-12-04T21:33:26+08:00", "note": "身份阶段标签：01 里可用身份条目 1 条（在职）"}

## 差异

- `run_id`: iv-before-identity-label → iv-after-identity-label
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 无变化
- `timestamp`: 2026-12-04T21:33:26+08:00 → 2026-12-04T21:33:26+08:00
- `note`: 身份阶段标签：01 里可用身份条目 0 条 → 身份阶段标签：01 里可用身份条目 1 条（在职）

## 依据

- 同一份访谈便签：`- 身份阶段：在职（数字编号，应吸收）` + `- 当前项目：多个 Agent 的多人对话聚合`；同一 `sample_raw` 入库后的 db，只切 `scripts/interview_source.py`。
- 合并时选了 reflow 的「整段匹配」分类器（它修掉了「正反例滚动账」被当成反例的旧 bug），但别名表只留了 main 的 `身份 / 阶段`，于是整段 `身份阶段` 匹配不上，事实直接丢失（0 条）。
- 改后别名表取两侧并集（`身份`、`阶段`、`身份阶段`、`当前阶段`、`现实约束`、`硬约束`），整段匹配器能认出 `身份阶段`，并继续剥掉 `（数字编号…）` 这类元信息括号。
- 回归：`tests/test_rc5_regressions.py::test_p3_p9_p16_interview_formats_and_empty_values` 断言 identity 非空且不含「数字编号」。
