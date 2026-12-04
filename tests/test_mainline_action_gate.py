#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch-2 trust: raw mainline candidates must carry a first-person action feature.

Pure existential / descriptive statements ("Notion 里有个产品库，本地 D:\\notes 只是
行业资料") describe what exists somewhere; they are background/knowledge material
and must not enter the "当前主线候选" zone.
"""

import importlib
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

BOOTSTRAP = importlib.import_module("04_bootstrap_kit")

EXISTENTIAL = "我的 Notion 里有个产品库，本地 D:\\notes 只是行业资料。"
ACTION = "我正在做 Agent 多人对话聚合系统，目前卡在测试环节，需要把每步产物留存下来。"


def test_existential_description_is_not_a_mainline_sentence() -> None:
    assert BOOTSTRAP.candidate_sentence(EXISTENTIAL, "mainline") == ""


def test_action_sentence_still_qualifies_as_mainline() -> None:
    assert BOOTSTRAP.candidate_sentence(ACTION, "mainline")


def _db(tmp_path: pathlib.Path) -> pathlib.Path:
    db = tmp_path / "chat.db"
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE records (rec_id TEXT PRIMARY KEY, source_file TEXT, created_at TEXT, "
        "role TEXT, content TEXT, md5 TEXT, event_date TEXT, date_kind TEXT)"
    )
    rows = [
        ("REC-0001", "s1.md", "2026-11-01", "user", ACTION),
        ("REC-0002", "s1.md", "2026-11-01", "user",
         "判断原则是先对齐真实需求，再谈方法骨架，每一步都要能被本人复核。"),
        ("REC-0003", "s1.md", "2026-11-02", "user",
         "记住，禁止替本人签字，不确定的边界要标出处。"),
        ("REC-0004", "s1.md", "2026-11-02", "user", EXISTENTIAL),
    ]
    con.executemany("INSERT INTO records VALUES (?,?,?,?,?,?,?,?)",
                    [(a, b, c, d, e, "x", "", "stated") for a, b, c, d, e in rows])
    con.commit()
    con.close()
    return db


def test_existential_record_keeps_out_of_mainline_zone(tmp_path: pathlib.Path) -> None:
    _db(tmp_path)
    kit = tmp_path / "kit"
    BOOTSTRAP.build_kit(tmp_path / "chat.db", kit)

    identity_md = (kit / "01-身份与当前主线.md").read_text(encoding="utf-8")
    mainline_zone = identity_md.split("## 三、历史项目")[0]
    # The existential description must not show up in the identity / current-mainline zone.
    assert "只是行业资料" not in mainline_zone
    # A real action-bearing record still reaches the mainline zone.
    assert "多人对话聚合" in mainline_zone
