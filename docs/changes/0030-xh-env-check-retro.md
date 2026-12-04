script: scripts/xh.py
status: modified

## 改前

{"run_id": "demo-before-b3-loop", "step": "demo", "counter_version": "v1", "input_count": null, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 2.29, "timestamp": "2026-12-04T23:16:50+08:00", "note": "基线 main@af48b10：样例 demo 跑通 DEMO_OK；尚无 env-check 就绪度扫描、retro 候选门禁骨架与 doctor 门禁未落地计数"}

## 改后

{"run_id": "demo-after-b3-loop", "step": "demo", "counter_version": "v1", "input_count": null, "output_count": 6, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 2.09, "timestamp": "2026-12-04T23:17:39+08:00", "note": "本分支：样例 demo 跑通 DEMO_OK；新增 env-check 就绪度扫描、retro 候选门禁骨架、doctor GATES_PENDING 计数，网页版访谈口径降级为草稿工具"}

## 差异

- `run_id`: demo-before-b3-loop → demo-after-b3-loop
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 2.29 → 2.09
- `timestamp`: 2026-12-04T23:16:50+08:00 → 2026-12-04T23:17:39+08:00
- `note`: 基线 main@af48b10：样例 demo 跑通 DEMO_OK；尚无 env-check 就绪度扫描、retro 候选门禁骨架与 doctor 门禁未落地计数 → 本分支：样例 demo 跑通 DEMO_OK；新增 env-check 就绪度扫描、retro 候选门禁骨架、doctor GATES_PENDING 计数，网页版访谈口径降级为草稿工具

## 依据

- 同一命令：`python -X utf8 scripts/xh.py demo`（`examples/sample_raw` + `examples/sample_interview` 样例闭环），只切 `scripts/xh.py`；改前在 `git stash` 暂存本分支改动后于基线 af48b10 实测，改后在本分支实测。
- `env-check`：复用 `00_env_check.py` 的 `detect_managers / detect_afterchat / profile_dirs / download_settings / writable_directory` 探测函数；非交互，不弹浏览器、不等输入；每项输出 `[OK]/[GAP]` + 证据 + 下一步 + 归属（Agent 可做 / 必须本人点一下）；结尾 `ENVCHECK_OK`（退出 0）或 `ENVCHECK_GAP n=<缺项数>`（退出 1），不谎报就绪。
- `retro`：`--from-run` 回执 + `--notes` 本人手写备注 + `--topic`；只机械提取回执字段与台账 `exit_code≠0` 步骤；固定四段骨架（这次错在哪 / 该加什么检查 / 怎么验证 / 状态），判断段落留 `<!-- 芯火本人填写 -->`；登记 `docs/gates/INDEX.md`；同主题重跑拒绝覆盖（`RETRO_SKIP_EXISTS`）。
- `doctor`：扫描 `docs/gates/INDEX.md` 数出 `未落地` 候选条数，打印 `GATES_PENDING n=<n>`；INDEX 不存在时不打印、不报错。
- 回归：全量 `python -m pytest -q` = 345 passed（基线 340 + 新增 5）；`doctor` = `DOCTOR_OK`；`demo` = `DEMO_OK`。
