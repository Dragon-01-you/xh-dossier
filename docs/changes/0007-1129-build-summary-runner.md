script: scripts/xh.py
status: modified

## 改前

{"run_id": "build-before-summary-runner", "step": "build", "counter_version": "v1", "input_count": null, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 1, "seconds": 1.37, "timestamp": "2026-12-04T21:33:27+08:00", "note": "xh.py build（样例）：NameError: ingest_out 未定义，BUILD_FAIL"}

## 改后

{"run_id": "build-after-summary-runner", "step": "build", "counter_version": "v1", "input_count": null, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 1.1, "timestamp": "2026-12-04T21:33:28+08:00", "note": "xh.py build（样例）：BUILD_OK + PIPELINE_SUMMARY"}

## 差异

- `run_id`: build-before-summary-runner → build-after-summary-runner
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 1 → 0
- `seconds`: 1.37 → 1.1
- `timestamp`: 2026-12-04T21:33:27+08:00 → 2026-12-04T21:33:28+08:00
- `note`: xh.py build（样例）：NameError: ingest_out 未定义，BUILD_FAIL → xh.py build（样例）：BUILD_OK + PIPELINE_SUMMARY

## 依据

- 同一命令：`xh.py build --raw examples/sample_raw --interview examples/sample_interview --skip-retrieval`，只切 `scripts/xh.py`。
- 合并把 01/02/04 三步从「捕获输出」改成 reflow 的「逐步审计台账」后，`_render_build_summary` 仍引用 `ingest_out`，整条 build 在最后一步崩掉（NameError），6 份档案已写出但收据和摘要都没有。
- 改后 `_recorded` 统一走 `_run_or_capture`：真实运行时捕获该步 stdout 供摘要解析，`_run` 被测试替换时仍以替换实现为准（否则 P2 会真的去跑 05）。
- 摘要里的计数仍是真实输出：`INDEX_OK total_raw=… indexed=…`、`FOUR_WAY_OK records=… clusters=…`。
- 回归：`tests/test_issue130_l1_denoise_and_summary.py::test_build_prints_and_writes_stage_conversion_summary`、`tests/test_rc5_regressions.py::test_p2_build_passes_explicit_raw_root`。
