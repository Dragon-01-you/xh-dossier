#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch-2 trust: independent blind-test protocol.

The answerer works from a clean copy that holds only the six archives plus the
question sheet. No interview answers, raw exports, SQLite DB, scorer-only
`.expected.json`, or filled sheet leaks into that directory. The scoring report
records who answered (`作答方：`), defaulting to `未声明`.
"""

import importlib
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

BLIND = importlib.import_module("blind_test")
BOOTSTRAP = importlib.import_module("04_bootstrap_kit")

ANSWERS_MD = """# 汇总

- 称呼：芯火
- 当前项目：多个 Agent 的多人对话聚合，卡在测试
- 判断准则：1A（目标与真需求优先）/ 2C（内外双验收）/ 3B（单点卡 15 分钟换路线）
- 红线：原始资料可导出但需本人批准；未经本人同意不要删文件
"""

ROWS = [
    ("REC-0001", "a.md", "2026-11-01", "user",
     "我正在做 Agent 多人对话聚合系统，目前卡在测试环节，需要把每步产物留存下来。"),
    ("REC-0002", "a.md", "2026-11-01", "user",
     "判断原则是先对齐真实需求，再谈方法骨架，每一步都要能被本人复核。"),
    ("REC-0003", "b.md", "2026-11-02", "user",
     "有效的做法是开工前先把需求对齐，AI 不懂的地方要主动反问本人。"),
]


def _kit(tmp_path: pathlib.Path) -> pathlib.Path:
    interview = tmp_path / "interview"
    interview.mkdir()
    (interview / "answers.md").write_text(ANSWERS_MD, encoding="utf-8")
    db = tmp_path / "chat.db"
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE records (rec_id TEXT PRIMARY KEY, source_file TEXT, created_at TEXT, "
        "role TEXT, content TEXT, md5 TEXT, event_date TEXT, date_kind TEXT)"
    )
    con.executemany("INSERT INTO records VALUES (?,?,?,?,?,?,?,?)",
                    [(a, b, c, d, e, "x", "", "stated") for a, b, c, d, e in ROWS])
    con.commit()
    con.close()
    kit = tmp_path / "kit"
    BOOTSTRAP.build_kit(db, kit, interview=interview)
    return kit


def test_answerer_declaration_is_read_or_defaults(tmp_path: pathlib.Path) -> None:
    assert BLIND.extract_answerer("作答方：独立会话-A\n## Q1") == "独立会话-A"
    assert BLIND.extract_answerer("## Q1\n- 回答：档案里没有") == "未声明"
    assert BLIND.extract_answerer("作答方：  ") == "未声明"


def test_question_sheet_carries_answerer_declaration(tmp_path: pathlib.Path) -> None:
    kit = _kit(tmp_path)
    pkg = tmp_path / "blind"
    BLIND.build_blind_package(kit, pkg)
    sheet = (pkg / BLIND.ANSWERER_SHEET).read_text(encoding="utf-8")
    assert "作答方：" in sheet


def test_clean_copy_contains_only_archives_and_sheet(tmp_path: pathlib.Path) -> None:
    kit = _kit(tmp_path)
    pkg = tmp_path / "blind"
    BLIND.build_blind_package(kit, pkg)
    # The package dir keeps the scorer-only reference; the answerer copy must not.
    assert (pkg / ".expected.json").is_file()

    clean = tmp_path / "answerer"
    BLIND.build_answerer_copy(pkg, clean)

    names = sorted(p.name for p in clean.iterdir() if p.is_file())
    expected_names = sorted(list(BLIND.KIT_FILE_ALIASES.keys()) + [BLIND.ANSWERER_SHEET])
    assert names == expected_names

    # No leakage: no expected reference, DB, interview, raw export, or filled sheet.
    assert not (clean / ".expected.json").exists()
    assert not list(clean.glob("*.db"))
    assert not list(clean.glob("*interview*"))
    assert not list(clean.glob("*raw*"))
    assert not list(clean.glob("*答案*"))


def test_score_report_records_answerer(tmp_path: pathlib.Path) -> None:
    kit = _kit(tmp_path)
    pkg = tmp_path / "blind"
    BLIND.build_blind_package(kit, pkg)
    expected = json.loads((pkg / ".expected.json").read_text(encoding="utf-8"))

    sheet = (
        "作答方：子 Agent 隔离会话\n"
        "## Q1 当前主线\n"
        f"- 回答：{expected['mainline']['bullets'][0]}\n"
        "- 出处：01-身份与当前主线.md\n\n"
        "## Q2 判断准则\n"
        f"- 回答：{expected['principle']['bullets'][0]}\n"
        "- 出处：02-核心判断准则.md\n\n"
        "## Q3 硬规则 / 红线\n"
        f"- 回答：{expected['rule']['bullets'][0]}\n"
        "- 出处：03-硬规则与表达黑话.md\n"
    )
    result = BLIND.score_answers(expected, sheet)
    assert result["answerer"] == "子 Agent 隔离会话"
