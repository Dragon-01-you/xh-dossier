# 独立盲测流程（S7 · Blind Test Protocol）

> 目的：换一个没有上下文的 Agent（独立会话 / 子 Agent），只看六份档案，
> 回答当前主线、判断准则、硬规则三问。答不出或要靠档案外常识补全，
> 就说明档案本身有缺口——**不能靠改答案表、背答案过关**。
>
> 本流程只规定“怎么隔离、怎么作答、怎么评分”；评分器沿用 `scripts/blind_test.py`，
> 本文件不改评分口径。

## 1. 角色与边界

| 角色 | 能看到什么 | 不能做什么 |
|---|---|---|
| 建档方（本人 / 主会话） | 完整 kit、访谈、raw、数据库、L2 候选 | 不替作答方答题，不把参考材料塞进作答目录 |
| 作答方（独立会话 / 子 Agent） | 干净目录里的六份档案 + 问题卷 | 不查访谈、raw、数据库、L2 候选、`.expected.json`；不用档案外常识补全 |
| 评分方（主会话） | 作答表 + 评分参考 `.expected.json` | 不修改六份档案；不把评分参考给作答方 |

## 2. 标准动作

### 2.1 打包（主会话，在仓库目录执行）

```powershell
python -X utf8 scripts/xh.py blind --kit work/kit --out work/blind
```

产出目录 `work/blind/` 里有：

- 六份档案（`AGENTS.md`、`00`–`04`）；
- `盲测三问.md`：交给作答方的问题卷（开头带 `作答方：` 声明行）；
- `.expected.json`：**评分方专用**参考（主线 / 准则 / 规则事实），不进入作答目录。

### 2.2 建干净目录（只拷档案 + 问题卷）

作答方工作的干净目录里，**只能**有六份档案和问题卷。用脚本生成：

```python
import pathlib, blind_test
blind_test.build_answerer_copy(pathlib.Path("work/blind"), pathlib.Path("work/blind/answerer"))
```

手工拷贝时同样只选这七项：六份 `*.md` 档案 + `盲测三问.md`。

**禁止拷入干净目录的东西：**

- 访谈目录（`work/interview/`、`answers.md`、`stage-N.md`）；
- raw 导出（`work/raw/` 下任何 `.md` / `.zip`）；
- SQLite 数据库（`*.db`）、L2 候选（`work/layer2/`）；
- 评分参考 `.expected.json`；
- 任何已填好的答案表、历史盲测结果。

### 2.3 独立作答（另一个会话 / 子 Agent）

1. 作答方在**新会话**里打开干净目录，不携带主会话的聊天历史与提示词。
2. 先在问题卷开头填 `作答方：`（独立会话标识或子 Agent 名称）；未填写时评分报告记为 `未声明`。
3. 逐题作答：答不出就写“档案里没有”，每条回答后写档案出处（文件名 + 条目）。
4. 作答完成后，把填好的答案表写到干净目录**之外**（例如 `work/blind/answers.md`），
   不要回写覆盖档案。

### 2.4 评分（主会话）

```powershell
python -X utf8 scripts/xh.py blind --kit work/kit --out work/blind --score work/blind/answers.md
```

评分报告包含：

- `作答方：<声明>`（答案表缺 `作答方：` 行时记 `未声明`）；
- 三问各自的 PASS / FAIL 与原因（matched / kit-empty / no-kit-evidence-match）；
- 总评 `BLIND_PASS` 或 `BLIND_FAIL`。

## 3. 判读口径

- 三问全部可从档案答出 → `BLIND_PASS`；任一问档案内无据可答 → `BLIND_FAIL`，写明缺哪一问。
- `BLIND_FAIL` 的处理方向是回 S1/S6 补事实、补证据，再重做盲测；
  不允许通过修改答案表、在档案里塞提示词、或让作答方翻看 raw 来“刷绿”。
- 盲测只验证档案可迁移性；签字回执（`review.json` 的六份文件哈希）由
  `review --confirm` 与 `verify --strict` 单独把关，两者互不替代。

## 4. 干净目录自检清单

作答目录交给作答方之前，逐项确认：

- [ ] 目录内只有六份档案 + `盲测三问.md`；
- [ ] 没有 `.expected.json`、`*.db`、`*interview*`、`*raw*`、答案表；
- [ ] 作答方是独立会话 / 子 Agent，未共享主会话上下文；
- [ ] 答案表在干净目录之外填写与留存。
