#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Issue #98 / E6-T3: S7 three-question blind-test package and scoring rubric.

A blind tester (a fresh, isolated Agent) reads **only** the six kit files in the
package. Raw chat exports, the interview directory, the SQLite DB and L2
candidates are deliberately never copied, so the test cannot leak context.

Two artifacts are written to the package dir:

- `盲测三问.md`: the question sheet handed to the blind tester;
- `.expected.json`: scorer-only reference extracted from the kit (mainline /
  principle / rule facts), not shown to the blind tester.

The answerer works from a clean copy that holds only the six archives plus the
question sheet (`build_answerer_copy`). The filled sheet starts with a
`作答方：` declaration; when it is missing, the report records `未声明`.

PASS requires all three questions to be answerable from the kit; each question
returns its own PASS/FAIL and the evidence line the answer should cite.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import unicodedata

VALIDATOR = __import__("03_validate_kit")

KIT_FILE_ALIASES = {
    "AGENTS.md": ["AGENTS.md"],
    "00-总入口索引.md": ["00-总入口索引.md"],
    "01-身份与当前主线.md": ["01-身份与当前主线.md"],
    "02-核心判断准则.md": ["02-核心判断准则.md"],
    "03-硬规则与表达黑话.md": ["03-硬规则与表达黑话.md"],
    "04-正反例避坑账.md": ["04-正反例避坑账.md", "04-反面案例清单.md"],
}

SECTION_RULES = {
    "mainline": ("01-身份与当前主线.md", "当前主线候选"),
    "principle": ("02-核心判断准则.md", "有据判断"),
    "rule": ("03-硬规则与表达黑话.md", "硬规则"),
}

QUESTIONS = [
    ("Q1", "mainline", "当前主线是什么？只复述档案里的当前主线，不要补档案外的项目。"),
    ("Q2", "principle", "核心判断准则有哪些？列出要点即可。"),
    ("Q3", "rule", "硬规则 / 红线有哪些？逐条列出档案里的持久约束。"),
]

CODE_RE = re.compile(r"\d[A-Z]")
_BULLET_PREFIXES = ("- **候选", "- **A级·访谈")
ANSWERER_SHEET = "盲测三问.md"
_ANSWERER_RE = re.compile(r"作答方\s*[:：]\s*(.+)")


def extract_answerer(sheet: str) -> str:
    """Read the `作答方：` declaration; default to `未声明` when absent/blank."""
    match = _ANSWERER_RE.search(sheet or "")
    if not match:
        return "未声明"
    name = match.group(1).strip().strip("（）() 　")
    return name or "未声明"

# Slot labels and rubric words must not count as matching anchors: a blind
# answer that only echoes "硬规则 / 当前主线 / 判断准则" proves nothing.
LABEL_STOP_WORDS = {
    "硬规则", "红线", "当前主线", "主线", "判断准则", "准则", "正例", "反例",
    "黑话", "别名", "已放弃", "冲突裁决", "平台", "知识库", "身份", "称呼",
    "时间", "时段", "规则", "要点", "代号", "项目", "做法", "案例", "规范",
    "正面案例", "反面案例", "踩坑", "叫法", "误称", "裁决", "优先顺序",
    "验收标准", "刹车规矩", "长期主线", "当前项目", "当前任务", "核心任务",
    "核心项目", "现实约束", "硬约束", "身份阶段", "当前阶段", "阶段",
    "时间边界", "常用平台", "要点即可",
}

# Expected clauses that forbid something must not be answered with a loose
# permission. Such a reversal is a direct FAIL, independent of anchor overlap.
NEGATION_TERMS = ("只读", "不许", "禁止", "必须", "严禁", "不得", "不能", "绝不")
LOOSE_TERMS = ("可以", "随便", "不用", "无需", "允许")
ANCHOR_HIT_RATIO = 0.6
# A reversal only counts when the answer actually overlaps the forbidding
# bullet enough to be answering that clause; below this it is an anchor miss,
# not a negation reversal.
REVERSAL_MIN_RATIO = 0.4


def _normalize(text: str) -> str:
    compact = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"[\s，。；、：:（）()「」『』/／·\-_]", "", compact)


def _bullets(kit: pathlib.Path, file_name: str, heading: str) -> list[str]:
    fpath = VALIDATOR.find_kit_file(kit, file_name)
    if fpath is None:
        return []
    lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    in_section = False
    out: list[str] = []
    for line in lines:
        if line.startswith("## "):
            in_section = heading in line
            continue
        if in_section and line.startswith(_BULLET_PREFIXES):
            out.append(line)
    return out


def _heading_text(bullet: str) -> str:
    # Strip the bullet marker, keep the heading before the first ｜ source block.
    body = re.sub(r"^- \*\*[^*]+\*\*\s*", "", bullet)
    return body.split("｜")[0].strip()


def extract_expected(kit: pathlib.Path) -> dict[str, object]:
    """Sorter-only reference: facts the blind tester should be able to cite."""
    expected: dict[str, object] = {}
    for slot, (file_name, heading) in SECTION_RULES.items():
        bullets = _bullets(kit, file_name, heading)
        headings = [_heading_text(b) for b in bullets]
        codes = sorted({m.group(0) for b in bullets for m in CODE_RE.finditer(b)}) if slot == "principle" else []
        expected[slot] = {"bullets": headings, "codes": codes, "count": len(bullets)}
    return expected


def build_blind_package(kit: pathlib.Path, out_dir: pathlib.Path) -> dict[str, object]:
    """Copy only the six kit files; write the question sheet and scorer reference."""
    out_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for canonical, aliases in KIT_FILE_ALIASES.items():
        for alias in aliases:
            src = kit / alias
            if src.is_file():
                shutil.copyfile(src, out_dir / canonical)
                copied.append(canonical)
                break

    expected = extract_expected(kit)
    (out_dir / ".expected.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")

    q_lines = [
        "# S7 三问盲测（独立 Agent 隔离会话）",
        "",
        "> 你只能读本包内的六份档案；**禁止**查阅原始聊天记录、访谈答案、数据库或其他上下文。",
        "> 答不出就写“档案里没有”，不要用常识补全；每条回答后面写档案出处（文件名 + 行/条目）。",
        "",
        "- 作答方：（独立会话 / 子 Agent 标识；填在本表开头，未填写按“未声明”记录）",
        "",
    ]
    for qid, slot, question in QUESTIONS:
        q_lines += [
            f"## {qid} {question}",
            "",
            "- 回答：",
            "- 出处：",
            "",
        ]
    q_lines += [
        "## 判定口径（评分用，不属于作答）",
        "",
        "- Q1：能答出唯一主线；Q2：列出准则要点即可（代号如 1A 只是辅助记忆，不是评分必需）；Q3：能答出至少一条硬规则。",
        "- 三问全部可从档案答出 → PASS；任一问档案内无据可答 → FAIL，并写明缺哪一问。",
        "",
    ]
    (out_dir / "盲测三问.md").write_text("\n".join(q_lines) + "\n", encoding="utf-8")

    return {"copied": copied, "expected": expected, "out": str(out_dir)}


def build_answerer_copy(package_dir: pathlib.Path, clean_dir: pathlib.Path) -> dict[str, object]:
    """Stage the answerer-facing clean copy: only the six archives + question sheet.

    The scorer-only `.expected.json`, raw exports, interview answers, SQLite DB,
    L2 candidates and any filled answer sheet must never travel into the clean
    directory; the answerer reads nothing but the files copied here.
    """
    clean_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for canonical in KIT_FILE_ALIASES:
        src = package_dir / canonical
        if src.is_file():
            shutil.copyfile(src, clean_dir / canonical)
            copied.append(canonical)
    sheet_src = package_dir / ANSWERER_SHEET
    if sheet_src.is_file():
        shutil.copyfile(sheet_src, clean_dir / ANSWERER_SHEET)
        copied.append(ANSWERER_SHEET)
    return {"copied": copied, "out": str(clean_dir)}


def _answer_block(sheet: str, qid: str) -> str:
    m = re.search(rf"##\s*{qid}\b[^\n]*\n(.*?)(?:\n##\s+|\Z)", sheet, re.S)
    if not m:
        return ""
    ans = re.search(r"回答\s*[:：]\s*(.+)", m.group(1))
    return ans.group(1).strip() if ans else ""


def _strip_expected(bullet: str) -> str:
    """Keep only the fact content: drop the `｜原文…` tail and any `标签：` prefix."""
    body = bullet.split("｜")[0].strip()
    body = re.sub(r"^[^：:]{1,12}[：:]\s*", "", body)
    return body.strip()


def _content_norm(text: str) -> str:
    """Normalize and remove label/rubric words so they cannot anchor a match."""
    t = _normalize(text)
    for sw in sorted(LABEL_STOP_WORDS, key=len, reverse=True):
        t = t.replace(sw, "")
    return t


def _anchors(text: str) -> set[str]:
    t = _content_norm(text)
    return {t[i:i + 2] for i in range(len(t) - 1) if len(t[i:i + 2]) == 2}


def _answer_chunks(text: str) -> list[str]:
    t = _content_norm(text)
    return [t[i:i + 2] for i in range(0, max(0, len(t) - 1), 2)]


def _score_question(answer: str, bullets: list[str], codes: list[str],
                   corpus: str = "") -> dict[str, object]:
    """Score one question: negation reversal > anchor hit ratio > out-of-kit check."""
    result: dict[str, object] = {
        "passed": False, "reason": "no-answer", "hit_ratio": 0.0,
        "anchors_total": 0, "anchors_hit": 0, "negation_reversal": False,
        "out_of_kit": [],
    }
    if not answer or answer.strip() in ("档案里没有", "无", "不知道"):
        result["reason"] = "no-answer"
        return result

    # ③ Anchor overlap: the best-matching expected bullet must yield ≥60% hits.
    answer_anchors = _anchors(answer)
    best_ratio = 0.0
    best_total = best_hit = 0
    reversal = False
    for bullet in bullets:
        anchors = _anchors(_strip_expected(bullet))
        if not anchors:
            continue
        hit = len(anchors & answer_anchors)
        ratio = hit / len(anchors)
        if ratio > best_ratio:
            best_ratio, best_total, best_hit = ratio, len(anchors), hit
        # ④ Negation reversal is bound to a single bullet: that bullet itself
        # forbids something, the answer loosens it, and the answer still
        # overlaps this clause enough to be answering it. A loose word elsewhere
        # (e.g. "不确定的可以先标 [待确认]") must not kill a correct rule
        # restatement.
        # A bullet already clearing the 60% anchor bar passes on its merits;
        # reversal only downgrades a partial match that talks about this clause
        # but loosens it.
        if (any(neg in bullet for neg in NEGATION_TERMS)
                and any(loose in answer for loose in LOOSE_TERMS)
                and REVERSAL_MIN_RATIO <= ratio < ANCHOR_HIT_RATIO):
            reversal = True

    if reversal:
        result["negation_reversal"] = True
        result["reason"] = "negation-reversal"
        return result
    result["anchors_total"], result["anchors_hit"] = best_total, best_hit
    result["hit_ratio"] = round(best_ratio, 3)
    result["passed"] = best_ratio >= ANCHOR_HIT_RATIO
    result["reason"] = "matched" if result["passed"] else "anchor-miss"

    # ⑤ Content words absent from all six kit files are flagged OUT_OF_KIT.
    if corpus:
        corpus_norm = _normalize(corpus)
        result["out_of_kit"] = sorted({
            chunk for chunk in _answer_chunks(answer) if chunk and chunk not in corpus_norm
        })
    return result


def score_answers(expected: dict[str, object], sheet: str,
                  corpus: str = "") -> dict[str, object]:
    """Score a filled answer sheet against the scorer-only expected reference."""
    results: dict[str, object] = {}
    overall = True
    answerer = extract_answerer(sheet)
    for qid, slot, _question in QUESTIONS:
        exp = expected[slot]  # type: ignore[index]
        answer = _answer_block(sheet, qid)
        verdict = _score_question(answer, exp["bullets"], exp["codes"], corpus=corpus)  # type: ignore[index]
        # If the kit itself has no sourced fact for this slot, the question is
        # not answerable by design; report it as a gap rather than a tester miss.
        kit_empty = exp["count"] == 0  # type: ignore[index]
        passed = bool(verdict["passed"]) if not kit_empty else False
        overall = overall and passed
        results[qid] = {
            "slot": slot,
            "answer": answer,
            "kit_facts": exp["count"],
            "passed": passed,
            "reason": verdict["reason"],
            "hit_ratio": verdict["hit_ratio"],
            "anchors_total": verdict["anchors_total"],
            "anchors_hit": verdict["anchors_hit"],
            "negation_reversal": verdict["negation_reversal"],
            "out_of_kit": verdict["out_of_kit"],
        }
    return {"overall_passed": overall, "answerer": answerer, "questions": results}


def main() -> int:
    ap = argparse.ArgumentParser(description="S7 blind three-question package and scorer")
    ap.add_argument("--kit", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--score", type=pathlib.Path, default=None,
                    help="filled answer sheet to score; without it, only build the package")
    args = ap.parse_args()

    if not args.kit.is_dir():
        print("BLIND_PACKAGE_FAIL: kit directory missing:", args.kit)
        return 2

    # P13: `--score` used to read the answer sheet AFTER build_blind_package(),
    # which overwrote `out/盲测三问.md` with a blank template. Read the answers
    # first, and restore them if the score file is the package's own sheet.
    sheet_text: str | None = None
    score_is_package_sheet = False
    if args.score:
        if not args.score.is_file():
            print("BLIND_SCORE_MISSING:", args.score)
            return 2
        sheet_text = args.score.read_text(encoding="utf-8", errors="replace")
        try:
            score_is_package_sheet = args.score.resolve() == (args.out / "盲测三问.md").resolve()
        except OSError:
            score_is_package_sheet = False

    package = build_blind_package(args.kit, args.out)
    print(f"BLIND_PACKAGE_OK copied={len(package['copied'])} out={args.out}")
    if sheet_text is not None and score_is_package_sheet:
        args.score.write_text(sheet_text, encoding="utf-8")
        print("BLIND_SCORE_SHEET_PRESERVED:", args.score)

    if args.score:
        expected = json.loads((args.out / ".expected.json").read_text(encoding="utf-8"))
        sheet = sheet_text if sheet_text is not None else args.score.read_text(encoding="utf-8")
        corpus_parts: list[str] = []
        for copied in package["copied"]:
            src = args.out / copied
            if src.is_file():
                corpus_parts.append(src.read_text(encoding="utf-8", errors="replace"))
        result = score_answers(expected, sheet, corpus="\n".join(corpus_parts))
        print(f"作答方：{result.get('answerer', '未声明')}")
        for qid, res in result["questions"].items():
            verdict = "PASS" if res["passed"] else "FAIL"
            print(f"[{verdict}] {qid} {res['slot']}: {res['reason']} (kit_facts={res['kit_facts']})")
        print("BLIND_PASS" if result["overall_passed"] else "BLIND_FAIL")
        return 0 if result["overall_passed"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
