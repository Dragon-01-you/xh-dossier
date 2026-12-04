script: scripts/03_validate_kit.py
status: modified

## 改前

{"run_id": "03-before-foreign-raw-root", "step": "03_validate_kit", "counter_version": "v1", "input_count": 6, "output_count": 6, "new_count": 0, "actor": "main", "exit_code": 1, "seconds": 0.13, "timestamp": "2026-12-04T21:33:25+08:00", "note": "6 份样例档案 + 无关 --raw-root：raw 零命中 5 条，引用 13/18，VALIDATE_FAIL"}

## 改后

{"run_id": "03-after-foreign-raw-root", "step": "03_validate_kit", "counter_version": "v1", "input_count": 6, "output_count": 6, "new_count": 0, "actor": "main", "exit_code": 0, "seconds": 0.11, "timestamp": "2026-12-04T21:33:25+08:00", "note": "同一档案 + 同一无关 --raw-root：raw 覆盖为 0 不判死，引用 18/18，VALIDATE_OK"}

## 差异

- `run_id`: 03-before-foreign-raw-root → 03-after-foreign-raw-root
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 1 → 0
- `seconds`: 0.13 → 0.11
- `timestamp`: 2026-12-04T21:33:25+08:00 → 2026-12-04T21:33:25+08:00
- `note`: 6 份样例档案 + 无关 --raw-root：raw 零命中 5 条，引用 13/18，VALIDATE_FAIL → 同一档案 + 同一无关 --raw-root：raw 覆盖为 0 不判死，引用 18/18，VALIDATE_OK

## 依据

- 同一套输入：`examples/sample_raw` + `examples/sample_interview` 建出的 6 份档案；`--raw-root` 指向只有一个无关 md 的目录。
- 改前是合并后的中间状态：只要传了 `--raw-root`，聊天来源的每条引用都要在 raw 里命中，整份档案被判死（13/18，raw 零命中 5 条）。
- 改后加 `_raw_covers_chat_digest`：`_evidence/chat-lines.md` 没有任何一行能在给定 raw 里找到时，说明这份 raw 不是本档案的回放源，raw 通道不作致命判定；只要覆盖到任意一行，仍逐条比对。
- 反例仍被抓：`tests/test_issue129_interview_and_raw_root.py::test_fabricated_chat_raw_quote_still_caught_by_raw_root` 在真引用中混入一条假引用，仍报 `02-核心判断准则.md: RAW_ZERO_HIT`。
- 对应 T5 回归：`tests/test_rc5_regressions.py::test_p1_interview_citation_not_checked_against_raw` 通过。
