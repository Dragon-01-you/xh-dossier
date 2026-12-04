script: scripts/interview_source.py
status: modified

## 改前

{"run_id": "iv-b1-before", "step": "interview_load", "counter_version": "v1", "input_count": 2, "output_count": 13, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 0.006, "timestamp": "2026-12-04T23:26:57+08:00", "note": "基线 main@af48b10：解析 examples/sample_interview 得 A 级事实 13 条；标签词表硬编码在脚本内，没有未知标签收集能力，不认识的标签被静默跳过"}

## 改后

{"run_id": "iv-b1-after", "step": "interview_load", "counter_version": "v1", "input_count": 2, "output_count": 13, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 0.004, "timestamp": "2026-12-04T23:26:57+08:00", "note": "词表收敛到 skills/onboarding-interviewer/labels.json（文件缺失或损坏回退内置常量）；未知结构化标签带 file:line+标签+值收集进 bundle.unknown_labels；同一批访谈仍解析 13 条，unknown=0"}

## 差异

- `run_id`: iv-b1-before → iv-b1-after
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 0.006 → 0.004
- `timestamp`: 无变化
- `note`: 基线 main@af48b10：解析 examples/sample_interview 得 A 级事实 13 条；标签词表硬编码在脚本内，没有未知标签收集能力，不认识的标签被静默跳过 → 词表收敛到 skills/onboarding-interviewer/labels.json（文件缺失或损坏回退内置常量）；未知结构化标签带 file:line+标签+值收集进 bundle.unknown_labels；同一批访谈仍解析 13 条，unknown=0

## 依据

- 复现：`measure_iv.py` 分别加载 `git show main:scripts/interview_source.py` 与当前脚本，对 `examples/sample_interview` 跑 `load_interview`；改前/改后事实数均为 13。
- 改动：新增 `_load_vocabulary()` 读取 `skills/onboarding-interviewer/labels.json`，异常回退 `_BUILTIN_SLOT_LABELS` / `_BUILTIN_SLOT_HEADING`；`InterviewBundle` 增加 `unknown_labels`；pass 1 解析把结构化 `标签：值` 但词表不认的行记入 bundle，附 `source_file/source_line/label/value`。
- 回归：`tests/test_b1_bleed_gates.py` 覆盖双向词表断言、损坏回退、未知标签出处收集。
