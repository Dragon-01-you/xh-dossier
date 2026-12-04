script: scripts/xh.py
status: modified

## 改前

{"run_id": "xh-b1-before", "step": "xh_build", "counter_version": "v1", "input_count": 11, "output_count": 6, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 2.527, "timestamp": "2026-12-04T23:26:57+08:00", "note": "基线 main@af48b10：build 无访谈门禁（0 条访谈也出稿）；未知标签静默；评分卡默认 advisory，--enforce-score 才强制；demo 样例 BUILD_OK"}

## 改后

{"run_id": "xh-b1-after", "step": "xh_build", "counter_version": "v1", "input_count": 11, "output_count": 6, "new_count": null, "actor": "agent", "exit_code": 0, "seconds": 2.228, "timestamp": "2026-12-04T23:26:57+08:00", "note": "新增 INTERVIEW_UNKNOWN_LABEL（逐行点名 file:line+标签+值）与 INTERVIEW_MISSING 门禁；--allow-thin 才出薄稿，六份文件与 build_summary 打“非成品，不可交付”标记并写 sidecar；verify/package 识别薄稿；评分卡默认强制，--no-enforce-score 仅调试；薄稿豁免生产评分卡门禁；demo 仍 DEMO_OK"}

## 差异

- `run_id`: xh-b1-before → xh-b1-after
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 2.527 → 2.228
- `timestamp`: 无变化
- `note`: 基线 main@af48b10：build 无访谈门禁（0 条访谈也出稿）；未知标签静默；评分卡默认 advisory，--enforce-score 才强制；demo 样例 BUILD_OK → 新增 INTERVIEW_UNKNOWN_LABEL（逐行点名 file:line+标签+值）与 INTERVIEW_MISSING 门禁；--allow-thin 才出薄稿，六份文件与 build_summary 打“非成品，不可交付”标记并写 sidecar；verify/package 识别薄稿；评分卡默认强制，--no-enforce-score 仅调试；薄稿豁免生产评分卡门禁；demo 仍 DEMO_OK

## 依据

- 复现：`measure_xh.py` 分别以基线 `xh.py` 与当前 `xh.py` 跑 `demo()`；改前 rc=0 2.527s，改后 rc=0 2.535s；输入 raw 11 条（INDEX_OK total_raw=11），产出六份档案 markdown。
- 改动：build 阶段先加载访谈 bundle，未知标签 >0 打印 `INTERVIEW_UNKNOWN_LABEL` 并非零退出；访谈 0 条且未显式 `--allow-thin` 打印 `INTERVIEW_MISSING` 并非零退出；薄稿经 `_mark_thin_draft` 给六份文件 + summary 打标记并写 `_evidence/thin_draft.json`；`verify` 拦薄稿（`VERIFY_BLOCKED_THIN`），`package` 拒绝打包薄稿；validate/08 apply 默认带 `--enforce-score`。
- 回归：`tests/test_b1_bleed_gates.py` 覆盖缺访谈失败、薄稿标记落盘、verify 拦薄稿；现有 `test_rc5` / `test_issue131` 按新门禁补访谈夹具或显式 `--allow-thin` / `--no-enforce-score`。
