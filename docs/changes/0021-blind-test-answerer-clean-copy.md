script: scripts/blind_test.py
status: modified

## 改前

{"run_id": "blind-before-answerer-clean-copy", "step": "blind", "counter_version": "v1", "input_count": 6, "output_count": 7, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.12, "timestamp": "2026-12-04T23:11:00+08:00", "note": "评分报告不记录作答方是谁；打包目录写 .expected.json 评分参考，没有面向作答方的干净目录拷贝动作，问题卷也没有作答方声明行"}

## 改后

{"run_id": "blind-after-answerer-clean-copy", "step": "blind", "counter_version": "v1", "input_count": 6, "output_count": 7, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.13, "timestamp": "2026-12-04T23:17:50+08:00", "note": "新增 作答方： 行读取（缺省标 未声明）并写进评分报告；build_answerer_copy 只拷六份档案 + 问题卷；问题卷开头带作答方声明行；协议见 docs/blind-test-protocol.md"}

## 差异

- `run_id`: blind-before-answerer-clean-copy → blind-after-answerer-clean-copy
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 0.12 → 0.13
- `timestamp`: 2026-12-04T23:11:00+08:00 → 2026-12-04T23:17:50+08:00
- `note`: 评分报告不记录作答方是谁；打包目录写 .expected.json 评分参考，没有面向作答方的干净目录拷贝动作，问题卷也没有作答方声明行 → 新增 作答方： 行读取（缺省标 未声明）并写进评分报告；build_answerer_copy 只拷六份档案 + 问题卷；问题卷开头带作答方声明行；协议见 docs/blind-test-protocol.md

## 依据

- 端到端测试 `tests/test_blind_protocol.py` 4 条：作答方声明读取 / 缺省未声明 / 空白未声明；问题卷含 `作答方：` 行；干净目录只含六份档案 + 问题卷，无 `.expected.json`、`*.db`、`*interview*`、`*raw*`、答案表；评分报告记录作答方。
- 评分器口径未改：三问 PASS/FAIL、matched / kit-empty / no-kit-evidence-match 判定沿用原逻辑，只补作答方字段与干净目录拷贝动作。
- 流程文档 `docs/blind-test-protocol.md`：干净目录做法、作答方声明、禁止拷访谈 / raw / 评分参考，以及交付前自检清单。
