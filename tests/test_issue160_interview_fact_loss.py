#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Issue #160: interview answers must never be dropped by the parser.

Reproduced on a real 6-stage interview: punctuation bigrams (`,不`) and the
rule-verb whitelist silently discarded whole answers while every gate stayed
green. These tests pin the three loss paths closed.
"""

from __future__ import annotations

import importlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

INTERVIEW = importlib.import_module("interview_source")
BOOTSTRAP = importlib.import_module("04_bootstrap_kit")


def _write(tmp_path: pathlib.Path, name: str, body: str) -> pathlib.Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


def test_punctuation_is_not_a_shared_bigram(tmp_path: pathlib.Path) -> None:
    """`…，不原地` and `…，不先聊` must not merge into one principle."""
    p = _write(
        tmp_path,
        "stage-4.md",
        "# 阶段 4\n\n"
        "- 判断准则：最后才挑工具按钮，不先聊工具\n"
        "- 刹车规矩：单个工具卡点超过 15 分钟就换路线或上报，不原地死磕\n",
    )
    texts = [f.text for f in INTERVIEW.load_interview(p).facts]
    assert len(texts) == 2, texts
    assert any("不原地死磕" in t for t in texts)


def test_every_clause_of_a_rule_line_survives(tmp_path: pathlib.Path) -> None:
    """A third clause without an old whitelist verb (`停手`) must still be kept."""
    p = _write(
        tmp_path,
        "stage-5.md",
        "# 阶段 5\n\n"
        "- 红线：生产库只读；不许替客户编需求；同一个报错连试两次不通就停手汇报\n",
    )
    rules = [f.text for f in INTERVIEW.load_interview(p).facts if f.slot == "rule"]
    assert len(rules) == 3, rules
    assert any("停手" in r for r in rules)


def test_lexicon_abandoned_and_arbitration_have_slots(tmp_path: pathlib.Path) -> None:
    p = _write(
        tmp_path,
        "stage-5.md",
        "# 阶段 5\n\n"
        "- 黑话：语音输入常把“埋点”识别成“买点”\n"
        "- 已放弃：短视频账号代运营，明确不再接\n"
        "- 冲突裁决：称呼听今天的说法，代码状态看原始记录\n",
    )
    bundle = INTERVIEW.load_interview(p)
    assert bundle.by_slot("lexicon"), "黑话 must not be ignored"
    assert bundle.by_slot("abandoned"), "已放弃 must not be ignored"
    assert bundle.by_slot("arbitration"), "冲突裁决 must not be ignored"
    rules_md = BOOTSTRAP._rules_md([], bundle)
    assert "埋点" in rules_md and "黑话与别名" in rules_md
    identity_md = BOOTSTRAP._identity_md([], [], [], [], [], bundle)
    assert "短视频账号代运营" in identity_md


def test_drop_warning_fires_when_answers_vanish(tmp_path: pathlib.Path, capsys) -> None:
    """Silent loss must become loud, even if a later refactor breaks dedup."""
    p = _write(
        tmp_path,
        "stage-6.md",
        "# 阶段 6\n\n"
        "- 正例：甲做法省了两周\n"
        "- 正例：甲做法省了两周\n"
        "- 正例：甲做法省了两周\n",
    )
    INTERVIEW.load_interview(p)
    out = capsys.readouterr().out
    assert "INTERVIEW_FACT_DROP" in out
