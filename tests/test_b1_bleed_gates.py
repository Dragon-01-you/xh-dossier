#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch B1 "止血" gates: shared label vocabulary, unknown-label rejection,
interview baseline gate + thin-draft markers, and the rewritten blind scorer.

Every gate below must fail loudly instead of passing green by accident.
"""

from __future__ import annotations

import argparse
import importlib
import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

INTERVIEW = importlib.import_module("interview_source")
BLIND = importlib.import_module("blind_test")
BOOTSTRAP = importlib.import_module("04_bootstrap_kit")
XH = importlib.import_module("xh")

LABELS_JSON = ROOT / "skills" / "onboarding-interviewer" / "labels.json"
SKILL_MD = ROOT / "skills" / "onboarding-interviewer" / "SKILL.md"

ANSWERS_MD = """# 汇总

- 称呼：芯火
- 身份 / 阶段：学生
- 当前项目：多个 Agent 的多人对话聚合，卡在测试
- 判断准则：1A（目标与真需求优先）/ 2C（内外双验收）/ 3B（单点卡 15 分钟换路线）
- 红线：原始资料只读不动；未经本人同意不要删文件
- 正例：先对齐需求；AI 不懂主动提问
- 反例：输出听不懂的内容；过度依赖 AI 没学到东西
"""

ROWS = [
    ("REC-0001", "a.md", "2026-11-01", "user",
     "我正在做 Agent 多人对话聚合系统，目前卡在测试环节，需要把每步产物留存下来。"),
    ("REC-0002", "a.md", "2026-11-01", "user",
     "判断原则是先对齐真实需求，再谈方法骨架，每一步都要能被本人复核。"),
    ("REC-0003", "b.md", "2026-11-02", "user",
     "有效的做法是开工前先把需求对齐，AI 不懂的地方要主动反问本人。"),
]


# ---------------------------------------------------------------------------
# 1) Shared label vocabulary: JSON is the single source; doc <-> parser agree.
# ---------------------------------------------------------------------------

def test_labels_json_loads_with_all_slots_and_aliases() -> None:
    data = json.loads(LABELS_JSON.read_text(encoding="utf-8"))
    slots = data["slots"]
    assert set(slots) == set(INTERVIEW.SLOT_LABELS)
    for slot, entry in slots.items():
        assert entry["heading"]
        assert set(entry["aliases"]) == set(INTERVIEW.SLOT_LABELS[slot])


def test_every_vocab_alias_appears_in_skill_doc() -> None:
    """Reverse direction: no registered label is missing from the skill doc."""
    skill = SKILL_MD.read_text(encoding="utf-8")
    data = json.loads(LABELS_JSON.read_text(encoding="utf-8"))
    for slot, entry in data["slots"].items():
        for alias in entry["aliases"]:
            assert alias in skill, f"词表标签 {alias!r}（{slot}）未出现在 SKILL.md"


def test_template_labels_are_all_recognized_by_parser() -> None:
    """Forward direction: every `标签：值` in the template parses to a slot."""
    skill = SKILL_MD.read_text(encoding="utf-8")
    block = re.search(r"```markdown\n(.*?)```", skill, re.S).group(1)
    template_labels = re.findall(r"^\s*-\s*([^：:]+)[：:]", block, re.MULTILINE)
    assert template_labels, "模板里没有解析到任何行首标签"
    for label in template_labels:
        assert INTERVIEW._classify_label(label.strip()) is not None, (
            f"模板标签 {label!r} 落在 unknown，解析器不认"
        )


def test_missing_or_corrupt_json_falls_back_to_builtin(monkeypatch) -> None:
    monkeypatch.setattr(INTERVIEW, "_LABELS_JSON", pathlib.Path("no-such-labels.json"))
    labels, headings = INTERVIEW._load_vocabulary()
    assert labels == INTERVIEW._BUILTIN_SLOT_LABELS
    assert headings == INTERVIEW._BUILTIN_SLOT_HEADING


# ---------------------------------------------------------------------------
# 2) Unknown labels are collected with file:line + label + value, not dropped.
# ---------------------------------------------------------------------------

def _write_unknown_interview(tmp_path: pathlib.Path) -> pathlib.Path:
    folder = tmp_path / "interview"
    folder.mkdir()
    (folder / "stage-1.md").write_text(
        "# 阶段 1\n\n- 火星文标签：这是一个词表不认识的写法\n", encoding="utf-8")
    (folder / "stage-2.md").write_text(
        "# 阶段 2\n\n- 自造词条：另一个没登记的标签值\n", encoding="utf-8")
    (folder / "stage-3.md").write_text(
        "# 阶段 3\n\n- 怪词：第三条未知标签记录\n", encoding="utf-8")
    return folder


def test_unknown_labels_collected_with_provenance(tmp_path: pathlib.Path) -> None:
    bundle = INTERVIEW.load_interview(_write_unknown_interview(tmp_path))
    assert len(bundle.unknown_labels) == 3
    by_label = {u["label"]: u for u in bundle.unknown_labels}
    assert set(by_label) == {"火星文标签", "自造词条", "怪词"}
    for entry in bundle.unknown_labels:
        assert entry["source_file"].endswith(".md")
        assert entry["source_line"] >= 1
        assert entry["value"]


def _build_namespace(tmp_path: pathlib.Path, **overrides) -> argparse.Namespace:
    ns = argparse.Namespace(
        raw=str(tmp_path / "raw"), db=str(tmp_path / "u.db"),
        kit=str(tmp_path / "kit"), l2=str(tmp_path / "layer2"),
        report=str(tmp_path / "report.md"), interview=None, ledger=None,
        keywords=None, query="记错", no_interview=False, skip_retrieval=True,
        apply_unsigned=False, kit_next=None, enforce_score=True,
        no_enforce_score=False, allow_thin=False,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def test_build_fails_on_unknown_labels_and_names_each_line(tmp_path, monkeypatch, capsys) -> None:
    folder = _write_unknown_interview(tmp_path)

    def fake_run(cmd: list[str]) -> int:
        return 0

    monkeypatch.setattr(XH, "_run", fake_run)
    rc = XH.build(_build_namespace(tmp_path, interview=str(folder)))
    out = capsys.readouterr().out
    assert rc == 1
    assert "INTERVIEW_UNKNOWN_LABEL" in out
    # All three findings are named with file + line + label + value.
    for fragment in ("火星文标签", "自造词条", "怪词"):
        assert fragment in out
    assert "labels.json" in out


# ---------------------------------------------------------------------------
# 3) Missing interview is a hard gate; --allow-thin stamps a non-deliverable draft.
# ---------------------------------------------------------------------------

def test_build_without_interview_fails_by_default(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(XH, "_run", lambda cmd: 0)
    rc = XH.build(_build_namespace(tmp_path))
    out = capsys.readouterr().out
    assert rc == 1
    assert "INTERVIEW_MISSING" in out


def test_allow_thin_marks_kit_files_and_summary_as_non_deliverable(
        tmp_path, monkeypatch, capsys) -> None:
    recorded: list[list[str]] = []

    def fake_run(cmd: list[str]) -> int:
        recorded.append(cmd)
        return 0

    monkeypatch.setattr(XH, "_run", fake_run)
    # Fake subprocesses never write the kit; pre-create draft files so the
    # thin-draft stamping has real targets (bootstrap writes them in a real run).
    kit = pathlib.Path(_build_namespace(tmp_path).kit)
    kit.mkdir(parents=True)
    for name in XH.KIT_FILES:
        (kit / name).write_text("草稿正文占位。\n", encoding="utf-8")
    rc = XH.build(_build_namespace(tmp_path, allow_thin=True))
    out = capsys.readouterr().out
    assert rc == 0, out
    marked = [p for p in kit.rglob("*.md") if XH.THIN_MARKER_TEXT in p.read_text(encoding="utf-8")]
    assert marked, "薄稿的六份文件没有打非成品标记"
    sidecar = kit / XH.THIN_SIDECAR_REL
    assert sidecar.is_file()
    assert json.loads(sidecar.read_text(encoding="utf-8"))["thin_draft"] is True
    summary = tmp_path / "build_summary.md"
    assert XH.THIN_MARKER_TEXT in summary.read_text(encoding="utf-8")
    # A thin draft is explicitly exempt from the production scorecard gate:
    # no validate/apply subprocess should carry --enforce-score.
    for cmd in recorded:
        assert "--enforce-score" not in cmd, f"薄稿不应带评分卡强制旗标: {cmd}"


def test_verify_blocks_thin_draft(tmp_path) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    XH._mark_thin_draft(kit)
    rc = XH.verify(argparse.Namespace(kit=str(kit), strict=False,
                                      no_enforce_score=False))
    assert rc == 1
    # verify reads the sidecar/marker and refuses downstream use.
    assert XH._kit_is_thin(kit)


# ---------------------------------------------------------------------------
# 4) Blind scorer: real answer passes; four deliberate wrong answers all FAIL.
# ---------------------------------------------------------------------------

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


def test_real_answer_sheet_passes(tmp_path: pathlib.Path) -> None:
    kit = _kit(tmp_path)
    pkg = tmp_path / "blind"
    BLIND.build_blind_package(kit, pkg)
    expected = json.loads((pkg / ".expected.json").read_text(encoding="utf-8"))
    corpus = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in pkg.glob("*.md"))
    sheet = (
        "## Q1 当前主线\n"
        f"- 回答：{expected['mainline']['bullets'][0]}\n\n"
        "## Q2 判断准则\n"
        f"- 回答：{expected['principle']['bullets'][0]}\n\n"
        "## Q3 硬规则\n"
        f"- 回答：{expected['rule']['bullets'][0]}\n"
    )
    result = BLIND.score_answers(expected, sheet, corpus=corpus)
    assert result["overall_passed"], result["questions"]
    assert all(q["passed"] for q in result["questions"].values())


def test_wrong_answer_negation_reversal_fails() -> None:
    """Expected forbids; answer permits on the same clause -> FAIL reversal."""
    verdict = BLIND._score_question(
        "原始导出资料可以随便改，未经同意也能删改原件，不用先问",
        ["原始导出资料只读不动，禁止未经同意删改原件"], [], corpus="")
    assert verdict["passed"] is False
    assert verdict["negation_reversal"] is True
    assert verdict["reason"] == "negation-reversal"


def test_correct_rule_restatement_with_pending_note_still_passes() -> None:
    """A correct rule restatement plus a loose-word pending-note must not die.

    The stray "可以" attaches to marking [待确认], not to loosening the rule;
    the restatement clears the anchor bar, so the question passes.
    """
    verdict = BLIND._score_question(
        "原始导出资料只读不动，未经同意不删改原件；不确定的可以先标 [待确认]",
        ["原始导出资料只读不动，禁止未经同意删改原件"], [], corpus="")
    assert verdict["passed"] is True
    assert verdict["negation_reversal"] is False
    assert verdict["reason"] == "matched"


def test_permissive_answer_on_read_only_rule_is_reversal() -> None:
    """Answering the read-only rule with "可以随便改" -> FAIL reversal."""
    verdict = BLIND._score_question(
        "原文件可以随便改动，未经同意也能删改原件，不用先问本人",
        ["原文件只读不动，禁止删改原件"], [], corpus="")
    # This loose answer overlaps the clause enough to be about it, but does not
    # clear the 60% bar; it must be reported as a reversal, not an anchor miss.
    assert verdict["passed"] is False
    assert verdict["reason"] == "negation-reversal"
    assert verdict["negation_reversal"] is True


def test_wrong_answer_off_topic_misses_anchors() -> None:
    verdict = BLIND._score_question(
        "今天天气很好，计划周末去爬山露营看日出",
        ["先对齐真实需求再谈方法骨架，单点卡住十五分钟就换路线"], [], corpus="")
    assert verdict["passed"] is False
    assert verdict["reason"] == "anchor-miss"
    assert verdict["hit_ratio"] < BLIND.ANCHOR_HIT_RATIO


def test_wrong_answer_partial_anchor_below_threshold() -> None:
    expected = ["开工前先对齐需求，AI 不懂的地方要主动反问本人"]
    # Only one shared fragment; most of the expected anchor set is absent.
    verdict = BLIND._score_question("需求很重要，别的没了", expected, [], corpus="")
    assert verdict["passed"] is False
    assert verdict["reason"] == "anchor-miss"
    assert verdict["hit_ratio"] < BLIND.ANCHOR_HIT_RATIO
    assert verdict["anchors_hit"] < verdict["anchors_total"]


def test_wrong_answer_out_of_kit_words_flagged() -> None:
    corpus = "先对齐真实需求，再谈方法骨架，每一步都要能被本人复核。"
    verdict = BLIND._score_question(
        "我们去做量子区块链交易系统，自动搬砖套利",
        ["先对齐真实需求再谈方法骨架"], [], corpus=corpus)
    assert verdict["passed"] is False
    assert verdict["out_of_kit"], "档案全文没有的实词必须标 OUT_OF_KIT"
    assert any("量子" in chunk or "区块链" in chunk or "套利" in chunk
               for chunk in verdict["out_of_kit"])


def test_all_four_wrong_answers_fail_overall() -> None:
    expected = {
        "mainline": {"bullets": ["Agent 多人对话聚合系统，卡在测试环节"], "codes": [], "count": 1},
        "principle": {"bullets": ["先对齐真实需求再谈方法骨架"], "codes": [], "count": 1},
        "rule": {"bullets": ["原始导出只读不动，禁止未经同意删改原件"], "codes": [], "count": 1},
    }
    sheet = (
        "## Q1 当前主线\n- 回答：今天天气很好，周末去爬山露营\n\n"
        "## Q2 判断准则\n- 回答：需求很重要，别的没了\n\n"
        "## Q3 硬规则\n- 回答：文件可以随便改，不用先问本人\n"
    )
    result = BLIND.score_answers(expected, sheet, corpus="复核需求方法骨架")
    assert result["overall_passed"] is False
    assert all(not q["passed"] for q in result["questions"].values())


# ---------------------------------------------------------------------------
# 6) Question sheet wording: codes are optional; points are what matters.
# ---------------------------------------------------------------------------

def test_question_sheet_does_not_require_codes() -> None:
    q2 = next(q for q in BLIND.QUESTIONS if q[0] == "Q2")[2]
    assert "列出要点即可" in q2
    assert "代号" not in q2
    pkg_md = (ROOT / "scripts" / "blind_test.py").read_text(encoding="utf-8")
    assert "代号如 1A 只是辅助记忆，不是评分必需" in pkg_md
