script: scripts/xh.py
status: modified

## 改前

{"run_id": "review-before-hash-signature", "step": "review", "counter_version": "v1", "input_count": 6, "output_count": 1, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.04, "timestamp": "2026-12-04T23:10:00+08:00", "note": "老回执只记 status/at/note；verify 只查复核状态后跑结构校验，不比对六份文件哈希，签字后改档不可见"}

## 改后

{"run_id": "review-after-hash-signature", "step": "review", "counter_version": "v1", "input_count": 6, "output_count": 1, "new_count": null, "actor": "main", "exit_code": 0, "seconds": 0.05, "timestamp": "2026-12-04T23:18:40+08:00", "note": "回执记六份 sha256 + hashes_digest + signer/at/kit；review --show 列六个哈希；verify 重算比对：漂移 REVIEW_STALE 点名文件并列旧/新哈希前 12 位，老格式 REVIEW_LEGACY 提示重签"}

## 差异

- `run_id`: review-before-hash-signature → review-after-hash-signature
- `step`: 无变化
- `counter_version`: 无变化
- `input_count`: 无变化
- `output_count`: 无变化
- `new_count`: 无变化
- `actor`: 无变化
- `exit_code`: 无变化
- `seconds`: 0.04 → 0.05
- `timestamp`: 2026-12-04T23:10:00+08:00 → 2026-12-04T23:18:40+08:00
- `note`: 老回执只记 status/at/note；verify 只查复核状态后跑结构校验，不比对六份文件哈希，签字后改档不可见 → 回执记六份 sha256 + hashes_digest + signer/at/kit；review --show 列六个哈希；verify 重算比对：漂移 REVIEW_STALE 点名文件并列旧/新哈希前 12 位，老格式 REVIEW_LEGACY 提示重签

## 依据

- 口径拍板：签字只记六份文件 sha256 哈希，不引入 HMAC、不管理本地密钥；`~/.xh-dossier/` 不需要任何密钥；`signature` 字段仅留未来空位，当前为 null。
- 真实演示（`work/demo/kit_next`）：`review --confirm --signer 芯火` → `verify --strict` 通过；给 `01-身份与当前主线.md` 追加一个字符 → `REVIEW_STALE` 点名该文件（`b6d9748a644a… → edff856ebc75…`），退出码 1；恢复原文件后再次 `verify --strict` 通过。
- 老格式回执（只有 status/at/note）不再当有效签字：`verify` 打印 `REVIEW_LEGACY` 并提示重新 `review --confirm`，按未通过处理，不崩。
- 回归：新增 `tests/test_review_hash_signature.py` 8 条（通过 / 漂移 / 恢复 / 老格式 / 回执被手改 / 缺文件 / --show / 老格式 --show）；`tests/test_review_status.py` 两条既有断言按新口径更新（见 PR 清单）。
