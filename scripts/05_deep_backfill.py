#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 3.4: Layer-2 DEEP backfill — a real second pass over already-backfilled profiles.

Issue #6. Design doc: docs/design-layer2-deep-backfill.md.

Layer 1 (02_four_way_match.py) verifies what you DID say (told content).
Layer 2 (this script) mines what you did NOT say: forgotten, unwritten,
or not-yet-realized information, then writes Candidates -> review ledger ->
human/AI sign-off -> (only then) patch back into the 6 hot-load profiles.

THREE inputs are mandatory — without A (profiles) and B (layer-1 report) this
is just the experimental 04 prototype, not a real second pass:
  A. --profiles        the 6 profile files (read-only) => "already told" index
  B. --first-pass      layer-1 backfill_candidates.md => pending + pattern claims
  C. --db              cold SQLite index (records table) => source material

Outputs (three):
  1. work/l2_candidates.md        main report, every item [待确认]
  2. work/l2_profile_patches/*.patch.md   per-profile controlled patch zone
  3. work/l2_review.jsonl         sign-off ledger (state machine)

NEVER modifies the official profile body unless --apply-signed --confirm is given
AND the ledger row is status=signed with a recorded reviewer + timestamp.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import sqlite3
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Literal

from sqlite_compat import connect_db

# ---------------------------------------------------------------- constants

PROFILE_FILES = (
    "AGENTS.md", "00-总入口索引.md", "01-身份与当前主线.md",
    "02-核心判断准则.md", "03-硬规则与表达黑话.md", "04-正反例避坑账.md",
)

STOPWORDS = {
    "可以", "看一下", "一下", "我觉得", "这里", "的话", "那个", "这个", "其实",
    "就是", "可能", "应该", "一些", "进行", "相关", "对应", "一个", "然后",
    "反正", "好像", "有点", "我们", "什么", "怎么", "这些", "那些", "已经",
    # Phrase mining (§4.1): pronoun / filler sequences that surface as cross-doc
    # "themes" but carry no content — Top20 must be free of 我/你/在/了…
    "现在", "已经", "已", "给你", "我已", "咱们", "有没有", "看一",
}
# Grams starting with a first/second-person pronoun are spoken filler, not a
# mined content phrase.
PRONOUN_PREFIXES = ("我", "你", "咱", "我们", "你们")
# Bare grammatical particles inside a mark mean the n-gram is spoken filler.
GRAM_PARTICLES = set("了的是")
# Common content-word characters (verbs/nouns/adjectives) — filters out pure
# auxiliary phrases. Extensible; jieba.posseg could replace this if available.
CONTENT_HINT = set(
    "开工定验收标准做完交付上线拖延踩坑放弃笔记知识库向量回流截图封面钩子公司群"
    "工验收准备文件返复理解问题学习项目任务时间日月年份代码工具脚本数据报告内容方案"
    "改错失败成功试换删改建读看写说听做买卖教练习记录整理发布解释重新开始结束"
)

# Full-text non-personal material signals (design §4.2). After normalization
# (NFKC full-width -> half-width, whitespace stripped, lowercased) these match as
# SUBSTRING anywhere in the record: a pasted prompt / podcast / summary may place
# the cue mid-text, so a startswith prefix list can be bypassed (review F3).
NON_PERSONAL_PROMPT_TOKENS = (
    "你是一名", "你是我的", "请扮演", "扮演一下", "绝对铁律",
    "任务:", "任务：", "#角色", "##角色",
)
NON_PERSONAL_PREFIX = ("你是", "绝对铁律", "任务:", "任务：", "# 角色", "## 角色")
NON_PERSONAL_MATERIAL_TOKENS = (
    "智能总结", "内容总结", "thoughtprocess", "播客", "podcast", "欢迎收听",
    "感谢收听", "收听", "本期", "转写", "字幕", "访谈",
    "skill://", "plugin://", "[操作电脑]", "[seedaudio", "[github]",
    "内容类型", "时长", "https://", "http://",
    # Issue #94: pasted third-party person bios / quoted philosophy.
    "个人简介", "人物简介", "教育经历", "他认为", "她认为", "作者认为",
    "书中说", "节选自", "摘自", "引用自", "主播", "嘉宾", "访谈实录",
    "转写稿", "作为过去", "五十年",
)
# Issue #94: a question to the AI is not a durable personal-experience record.
QUESTION_RE = re.compile(
    r"(是不是|能不能|可不可以|有没有|在哪里|什么形式|怎么回事|为何|能否|"
    r"还是说|你可以看一下|请问|哪些|什么区别|什么意思|[？?])"
)

NEGATION = ("先不要", "不要", "先别", "别直接", "禁止", "绝不", "别帮我")
SUBJECT_USER_MISS = ("我没听懂", "我没看懂", "没明白你说的")
SUBJECT_AI_MISS = ("你还是没理解", "你没理解", "没听懂你讲", "完全没理解我")
EXPERIENCE_MARKERS = ("我", "我们", "本人", "上次", "最近", "当时", "结果", "后来")
COMPLAINT_CUES = ("太累", "实在", "每次都要", "总是", "还是没", "居然", "错了", "没发出去", "拖了", "错过", "喊停", "反复", "重新解释")
MISTAKE_CUES = ("没理解", "记错", "跑偏", "没上线", "停在最后", "一直没发", "改细节", "忘了", "重来")

# Broad mode (opt-in): find durable statements the current kit does not cite.
# This is still a proposal layer; every result is needs_llm=true and unsigned.
BROAD_IDENTITY = ("我是", "我叫", "我在做", "我在学", "我想做", "我打算",
                  "我的项目", "我的目标", "我的主线", "我的背景", "我目前", "我现在")
BROAD_RULE = ("禁止", "不要", "不能", "不许", "记住", "铁律", "红线",
              "规则", "底线", "绝不")
BROAD_PRINCIPLE = ("原则", "准则", "判断", "优先", "取舍", "标准", "验收", "价值",
                   "必须先", "先定", "先想", "再动手", "刹车", "喊停", "停一下")
BROAD_NEGATIVE = ("踩坑", "失败", "返工", "拖延", "崩", "报错", "卡住", "放弃", "白做")
PERSONAL_TITLE_MARKERS = ("情感", "歌", "心理", "恋爱", "锁", "不知道", "对话主题")
L2_NOISE_MARKERS = ("练歌", "唱歌", "开锁", "破解", "绕过", "白嫖", "钥匙")
L2_REQUEST_MARKERS = ("你可以", "你看", "那你看", "请", "帮我", "你先", "你给我",
                      "你可以看", "看一下", "帮我看看", "深度找", "深度分析")
BROAD_META_RE = re.compile(
    r"(你等一下|你这里|你那个|你这|你搞|你在干|怎么回事|干什么|搞什么|"
    r"那你|你按|你先|你把|你需要|你现在|你觉得|我觉得你可以|我想问|"
    r"我想知道|继续开始|开始做|我需要你|你帮我|请你|帮我|给我|"
    r"我不是|我说了|你不要|这里不要|你都没有|根本没有|你进行|你直接|"
    r"唱歌|唱一下|笑脸|滴答)"
)



def _source_title(source_file: str) -> str:
    name = pathlib.Path(source_file).name
    name = re.sub(r"^\d{8}-\d{6}-", "", name)
    return re.sub(r"\.md$", "", name)

# Signal type -> (target profile, section anchor)
PROFILE_SECTION_MAP = {
    "recurring_mistake": ("04-正反例避坑账.md", "## 二、反例标本"),
    "positive_pattern": ("04-正反例避坑账.md", "## 一、正例标本"),
    "complaint": ("02-核心判断准则.md", "## 三、术"),
    "core_fact": ("01-身份与当前主线.md", "## 一、不可篡改的核心事实"),
    "hard_rule": ("03-硬规则与表达黑话.md", "## 一、对任何接手 AI 的 11 条硬规则"),
    "index_flow": ("00-总入口索引.md", "## 二、七步闭环流程"),
}
AGENTS_READ_ONLY = True

Status = Literal["pending", "reviewed", "signed", "archived", "rejected", "needs_llm"]
SENT_SPLIT_RE = re.compile(r"[。！？!?\n；;]")
REC_RE = re.compile(r"REC-\d{4}")
CLAUSE_DATE_RE = re.compile(r"20\d{2}[-/年]\d{1,2}")


@dataclass
class CoverageIndex:
    covered_rec_ids: set[str] = field(default_factory=set)
    terms_by_profile: dict[str, set[str]] = field(default_factory=dict)
    covered_norm_quotes: list[str] = field(default_factory=list)
    covered_norm_bodies: list[str] = field(default_factory=list)


@dataclass
class FirstPassIndex:
    pending_rec_ids: set[str] = field(default_factory=set)
    claims: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class PhraseHit:
    phrase: str
    doc_count: int


@dataclass
class L2Candidate:
    candidate_id: str
    rec_id: str
    created_at: str
    signal: str
    target_profile: str
    section_anchor: str
    evidence: str
    excerpt: str
    source_file: str
    cross_ref: str = "none"
    phrase_hits: int = 0
    needs_llm: bool = True
    status: Status = "pending"


# ---------------------------------------------------------------- inputs

def load_profiles(profile_dir: pathlib.Path) -> dict[str, str]:
    if not profile_dir.is_dir():
        raise FileNotFoundError(f"PROFILE_DIR_MISSING: {profile_dir}")
    base = profile_dir.resolve()
    out: dict[str, str] = {}
    for name in PROFILE_FILES:
        p = (profile_dir / name).resolve()
        if p.parent != base:
            raise ValueError(f"PROFILE_TARGET_ESCAPE: {name!r} leaves profiles dir")
        if not p.is_file():
            # The 6th file has a known legacy alias; accept both.
            alt = profile_dir / "04-反面案例清单.md"
            if name.startswith("04-") and alt.is_file():
                p = alt.resolve()
                if p.parent != base:
                    raise ValueError(f"PROFILE_TARGET_ESCAPE: alt 04 leaves profiles dir")
            else:
                raise FileNotFoundError(f"PROFILE_FILE_MISSING: {name}")
        out[name] = p.read_text(encoding="utf-8", errors="replace")
    return out


# Ledger-supplied target_profile is an editable file input — never trusted.
# Review F1/F2: only the fixed 6-file whitelist may be written, and the
# resolved path must stay inside profiles_dir (rejects `..`, absolute paths,
# `./name`, `sub/../name`, symlink escape).
PROFILE_WHITELIST = frozenset(PROFILE_FILES)
# Legacy alias -> canonical hot-load name. The 6th profile ships under two
# names in the wild (canonical `04-正反例避坑账.md` vs older real base
# `04-反面案例清单.md`); both must map to the SAME on-disk 04 file.
PROFILE_TEMPLATE_ALIASES = {"04-反面案例清单.md": "04-正反例避坑账.md"}


def _canonical_profile_name(name: str) -> str:
    return PROFILE_TEMPLATE_ALIASES.get(name, name)


def safe_profile_target(target: str, profiles_dir: pathlib.Path) -> pathlib.Path:
    """Validate a ledger target against the whitelist + containment.

    Raises ValueError (PROFILE_TARGET_*) on any traversal / non-whitelisted
    name / escape. Returns the resolved on-disk path otherwise. The template
    alias 04 name resolves to the same canonical 04 file as the real name.
    """
    if not target or not isinstance(target, str):
        raise ValueError("PROFILE_TARGET_MISSING: empty target_profile")
    pure = pathlib.PurePosixPath(target.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"PROFILE_TARGET_TRAVERSAL: {target!r}")
    name = pure.name
    canonical = _canonical_profile_name(name)
    if canonical not in PROFILE_WHITELIST:
        raise ValueError(f"PROFILE_TARGET_NOT_WHITELISTED: {name!r}")
    base = profiles_dir.resolve()
    candidate = profiles_dir / canonical
    # Fall back to the template alias file only when the canonical file is
    # absent (template-only kit); both names still resolve inside base.
    if not candidate.is_file() and name in PROFILE_TEMPLATE_ALIASES:
        candidate = profiles_dir / name
    actual = candidate.resolve()
    if actual.parent != base:
        raise ValueError(f"PROFILE_TARGET_ESCAPE: {target!r} leaves profiles dir")
    return actual


_DEDUP_PUNCT_RE = re.compile(
    r"[\s，。！？、；：“”‘’「」『』（）()\[\]【】《》,.!?;:\-_—…/\\|｜·•`~*#\"']+"
)
_CHAT_LINE_CITE_RE = re.compile(r"_evidence/chat-lines\.md:(\d+)")
_KIT_QUOTE_RE = re.compile(
    r"原文\s*[:：]\s*(?:「(?P<q1>[^」]+)」|“(?P<q2>[^”]+)”|\"(?P<q3>[^\"]+)\")"
)


def _fold_for_dedup(text: str) -> str:
    """Issue #131: NFKC + strip all punctuation & whitespace + lowercase for L1/L2 dedup."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    return _DEDUP_PUNCT_RE.sub("", t).lower()


def build_coverage_index(
    profiles: dict[str, str],
    profiles_dir: pathlib.Path | None = None,
) -> CoverageIndex:
    idx = CoverageIndex()
    cited_chat_lines: set[int] = set()
    seen_quotes: set[str] = set()
    for name, text in profiles.items():
        idx.covered_rec_ids |= set(REC_RE.findall(text))
        for m in _CHAT_LINE_CITE_RE.finditer(text):
            cited_chat_lines.add(int(m.group(1)))
        for qm in _KIT_QUOTE_RE.finditer(text):
            q = next((v for v in qm.groupdict().values() if v), "")
            fq = _fold_for_dedup(q)
            if len(fq) >= 10 and fq not in seen_quotes:
                seen_quotes.add(fq)
                idx.covered_norm_quotes.append(fq)
        folded_body = _fold_for_dedup(text)
        if folded_body:
            idx.covered_norm_bodies.append(folded_body)
        # chunk into 4-12 char CJK n-grams as coarse topic terms
        cjk = re.findall(r"[\u4e00-\u9fff]{2,}", text)
        terms: set[str] = set()
        for block in cjk:
            for n in (4, 6, 8):
                for i in range(len(block) - n + 1):
                    g = block[i:i + n]
                    if not any(sw in g for sw in STOPWORDS):
                        terms.add(g)
        idx.terms_by_profile[name] = terms

    # Resolve cited `_evidence/chat-lines.md:<line>` back to exact REC-xxxx IDs
    # so L1-bootstrapped kits (which cite line numbers, not raw REC IDs) block L2 duplicates.
    if profiles_dir is not None and cited_chat_lines:
        ev_file = profiles_dir / "_evidence" / "chat-lines.md"
        if ev_file.is_file():
            ev_rows = ev_file.read_text(encoding="utf-8", errors="replace").splitlines()
            for lineno in cited_chat_lines:
                if 1 <= lineno <= len(ev_rows):
                    idx.covered_rec_ids |= set(REC_RE.findall(ev_rows[lineno - 1]))
    return idx


def is_covered_by_kit(
    rec_id: str,
    content: str,
    excerpt: str,
    coverage: CoverageIndex,
) -> bool:
    """Return True when a record or its normalized quote is already present in L1 kit."""
    if rec_id in coverage.covered_rec_ids:
        return True
    for candidate_text in (excerpt, content):
        folded = _fold_for_dedup(candidate_text)
        if len(folded) < 12:
            continue
        for body in coverage.covered_norm_bodies:
            if folded in body:
                return True
        for q in coverage.covered_norm_quotes:
            if q in folded or folded in q:
                return True
    return False


def parse_first_pass(backfill_md: pathlib.Path) -> FirstPassIndex:
    if not backfill_md.is_file():
        raise FileNotFoundError(f"MISSING_FIRST_PASS_INPUT: {backfill_md}")
    text = backfill_md.read_text(encoding="utf-8", errors="replace")
    # F8: a file that exists but is empty/placeholder is NOT a real layer-1
    # report. Without a real B input this degrades to the 04 prototype (design
    # §3.1). Reject instead of silently producing untold candidates.
    if not text.strip() or not (REC_RE.search(text) or "[待确认]" in text):
        raise ValueError(
            f"MISSING_FIRST_PASS_INPUT: layer-1 report empty or placeholder: {backfill_md}"
        )
    fp = FirstPassIndex()
    fp.pending_rec_ids = set(REC_RE.findall(text))
    claims: dict[str, list[str]] = {}
    current = "(keyword-only hit)"
    for line in text.splitlines():
        m = re.match(r"### 模式：`(.+?)`", line)
        if m:
            current = m.group(1)
            continue
        for rec in REC_RE.findall(line):
            claims.setdefault(rec, [])
            if current not in claims[rec]:
                claims[rec].append(current)
    fp.claims = claims
    return fp


def load_records(db_path: pathlib.Path) -> list[dict[str, str]]:
    if not db_path.is_file():
        raise FileNotFoundError(f"DB_MISSING: {db_path}")
    con = connect_db(db_path)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT rec_id, source_file, created_at, role, content FROM records ORDER BY rec_id"
        )]
    finally:
        con.close()


# ---------------------------------------------------------------- gates

def _normalize_text(text: str) -> str:
    """NFKC full-width->half-width, drop all whitespace, lowercase for matching."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    t = "".join(ch for ch in t if not ch.isspace())
    return t.lower()


PROCESS_TALK_PREFIXES = (
    "我给你讲一下", "我跟你讲", "我先说", "我补充一下",
    "那我觉得", "我感觉这里有一点问题", "我现在的理解",
)
PROCESS_TALK_SUFFIXES = (
    "然后再去", "再去真实", "录屏验收", "验收吧", "继续吧", "合并了",
)


def looks_like_process_talk(content: str) -> tuple[bool, str]:
    """Reject meta-talk / live approval, not durable personal rules.

    Real examples from the AfterChat run:
    - "我给你讲一下我现在的理解，我感觉这里有一点问题："
    - "那我觉得可以合并了，然后再去真实的录屏验收吧"
    Both are process utterances. They may be useful as evidence, but cannot
    become long-term rules without an if-then criterion and a boundary.
    """
    c = content.strip()
    if c.endswith(("：", ":")):
        return True, "process_talk:trailing_colon"
    if len(c) <= 80 and any(c.startswith(p) for p in PROCESS_TALK_PREFIXES):
        return True, "process_talk:meta_prefix"
    if len(c) <= 80 and any(c.endswith(s) or s in c for s in PROCESS_TALK_SUFFIXES):
        return True, "process_talk:live_approval"
    return False, ""


REFLECTION_CUES = (
    "复盘", "我做错了", "我发现", "核心问题", "踩坑", "返工", "失败",
    "白做", "没做出来", "啥也没做出来", "拖了", "错过", "实在", "没发出去",
    "没上线", "停在最后", "每次都要", "反复", "原则", "必须", "绝不",
)
AI_HELP_START_RE = re.compile(
    r"^(?:请问|帮我看看|帮我讲一下|帮我解释|请帮我|我想问|能否帮我|你可以看一下|能不能帮|为什么|怎么修|怎么解决)"
)
PASTED_DOC_MARKERS = ("采集日期：", "采集日期:", "信源体系：", "信源体系:", "参考文献", "全文如下")
_LICENSE_SPEC_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:BSD-[23]|Apache-?2(?:\.0)?|GPLv?[23]?|LGPL|AGPL|OFL|MPL-2\.0)(?![A-Za-z0-9])"
)
_TECH_SPEC_CUES = ("⚠", "✅", "❌", "HTML/CSS", "SVG", "设计 token", "渲染器")
_TECH_RULE_COMPOUNDS = ("层级规则", "排版规则", "语法规则", "渲染规则", "路由规则", "匹配规则")


def looks_like_pasted_document(content: str) -> bool:
    """Distinguish pasted external reports/code/tables from long spoken personal reflections."""
    if "```" in content:
        return True
    lines = content.splitlines()
    if sum(1 for ln in lines if re.match(r"^\s*#{1,4}\s+\S", ln)) >= 3:
        return True
    if "|---" in content or sum(1 for ln in lines if ln.strip().startswith("|") and ln.count("|") >= 2) >= 3:
        return True
    if sum(1 for ln in lines if ln.count("\t") >= 2) >= 2:
        return True
    lic_hits = _LICENSE_SPEC_RE.findall(content)
    if len(lic_hits) >= 2 or (lic_hits and any(cue in content for cue in _TECH_SPEC_CUES)):
        return True
    if len(re.findall(r"https?://", content)) >= 2:
        return True
    if any(m in content for m in PASTED_DOC_MARKERS):
        return True
    code_lines = sum(
        1 for ln in lines
        if re.match(r"^(?:\s{4,}\S|Traceback |File \"|\s*[\{\}\[\]];?\s*$)", ln)
    )
    if code_lines >= 6:
        return True
    return False


def is_pure_question_message(content: str) -> bool:
    """Issue #131: True for pure AI-directed help questions; False for personal reflections
    that merely include an incidental/rhetorical question sentence."""
    c = (content or "").strip()
    if not c or not QUESTION_RE.search(c):
        return False
    raw_sents = [s.strip() for s in re.split(r"(?<=[。！？!?\n；;])", c) if s.strip()]
    if not raw_sents:
        return True

    decl_sents: list[str] = []
    q_sents: list[str] = []
    for s in raw_sents:
        if s.endswith(("?", "？")) or QUESTION_RE.search(s):
            q_sents.append(s)
        else:
            decl_sents.append(s)

    decl_chars = sum(len(s) for s in decl_sents)
    total_chars = sum(len(s) for s in raw_sents)
    has_reflection = any(cue in c for cue in REFLECTION_CUES) and any(m in c for m in EXPERIENCE_MARKERS)

    if AI_HELP_START_RE.search(c) and not (has_reflection and decl_chars >= 60):
        return True
    if not decl_sents:
        return True
    if has_reflection and decl_chars >= 25:
        return False
    if decl_chars >= 40 and decl_chars >= 0.5 * total_chars and any(m in "".join(decl_sents) for m in EXPERIENCE_MARKERS):
        return False
    return True


def classify_narrative(content: str) -> tuple[bool, str]:
    """Return (is_personal_experience, reason). Design §4.2 + Issue #131.

    Non-personal cues are matched on the NORMALIZED full text (substring), not
    just on the prefix: pasted prompts / podcast transcripts / summaries can
    place the cue mid-text (review F3).
    """
    c = content.strip()
    process_talk, process_reason = looks_like_process_talk(c)
    if process_talk:
        return False, process_reason
    if looks_like_pasted_document(c):
        return False, "non_personal:ai_or_material"
    if len(c) > 2000:
        return False, "non_personal:too_long"
    n = _normalize_text(c)
    if any(tok in n for tok in NON_PERSONAL_PROMPT_TOKENS):
        return False, "non_personal:prompt_prefix"
    if any(c.startswith(p) for p in NON_PERSONAL_PREFIX):
        return False, "non_personal:prompt_prefix"
    if any(tok in n for tok in NON_PERSONAL_MATERIAL_TOKENS):
        return False, "non_personal:ai_or_material"
    if is_pure_question_message(c):
        return False, "non_personal:question"

    if not any(m in c for m in EXPERIENCE_MARKERS):
        return False, "non_personal:no_first_person"
    if len(c) < 15:
        return False, "non_personal:too_short"
    return True, "personal"


def split_sentences(content: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT_RE.split(content) if s.strip()]


def sentence_signals(sentences: list[str]) -> dict[str, object]:
    """Design §4.3 + self-review fix: only count the USER'S OWN setbacks.

    Self-review found a large false-positive class on real data: sentences like
    "你这个不太行 / 我觉得你可以去看一下 / 我还是没太懂" are FEEDBACK/requests
    to the AI or help-seeking, NOT the user's own recurring mistake. They were
    being labeled 'complaint' and mis-routed into 02-核心判断准则.md.

    A complaint/mistake signal now requires BOTH:
      (a) first-person subject, AND
      (b) a self-setback cue describing something that happened to the USER
          (没发出去/拖了/错过/太累/每次都要重...), AND
      (c) NOT an evaluation/request aimed at the AI ("你这个/你可以/我觉得你").
    """
    complaint = 0
    mistake = 0
    ambiguous = 0
    filtered: list[str] = []
    # Narrow, unambiguous self-setback cues. Dropped "又没/又要" (too wide —
    # appeared in AI-directed instructions and caused false positives).
    self_setback_cues = (
        "没发出去", "没上线", "拖了四天", "错过截止", "实在太累",
        "每次都要重新", "反复如此", "停在最后10%",
        # Issue #131: real first-person retrospective setbacks
        "啥也没做出来", "什么都没做出来", "我觉得我做错了", "我做错了",
        "一开始就错了", "白做了", "踩坑", "反复返工", "分发给别人很难",
    )
    # Medium cues: could be a self-setback OR an AI-directed complaint. Rules
    # cannot decide — surface these as needs_llm rather than dropping them.
    ambiguous_cues = ("太累", "错过", "拖了", "反复", "每次都要", "没发出去", "没上线")
    ai_directed = ("你这个", "你的", "你可以", "我觉得你", "你需要", "请你",
                   "帮我", "给我", "看一下这个", "没太懂", "不太懂", "没听懂你")
    for s in sentences:
        if not any(m in s for m in EXPERIENCE_MARKERS):
            continue
        if is_pure_question_message(s):
            continue
        has_user_miss = any(u in s for u in SUBJECT_USER_MISS)
        has_ai_miss = any(a in s for a in SUBJECT_AI_MISS)
        if has_user_miss and not has_ai_miss:
            filtered.append("subject_object_inversion")
            continue
        head = s[:12]
        if any(n in head for n in NEGATION):
            filtered.append("negation")
            continue
        # Exclude feedback/help-seeking aimed at the AI.
        if any(a in s for a in ai_directed) and not any(c in s for c in self_setback_cues):
            # Rule cannot tell a real self-setback from an AI-directed complaint
            # when medium cues appear — queue for human/LLM judgement.
            if any(c in s for c in ambiguous_cues):
                ambiguous += 1
            filtered.append("ai_directed_not_self_setback")
            continue
        if any(c in s for c in self_setback_cues):
            complaint += 1
        if any(m in s for m in MISTAKE_CUES) and any(c in s for c in self_setback_cues):
            mistake += 1
    return {"complaint": complaint, "mistake": mistake, "filtered": filtered,
            "ambiguous": ambiguous}


def mine_repeated_phrases(records: list[dict[str, str]], min_docs: int = 2,
                          min_len: int = 4, max_len: int = 12) -> list[PhraseHit]:
    """Design §4.1: content-word n-grams across DIFFERENT source files."""
    docs_by_phrase: dict[str, set[str]] = {}
    for r in records:
        for block in re.findall(r"[\u4e00-\u9fff]{2,}", r["content"]):  # punctuation boundary
            for n in (4, 6, 8, 12):
                for i in range(len(block) - n + 1):
                    g = block[i:i + n]
                    if not (min_len <= len(g) <= max_len):
                        continue
                    # STOPWORDS contains multi-char words, so test SUBSTRING
                    # containment, not per-character membership (which let
                    # "可以看一下" through because no single char is a stopword).
                    if any(sw in g for sw in STOPWORDS):
                        continue
                    if g.startswith(PRONOUN_PREFIXES):
                        continue
                    if any(ch in GRAM_PARTICLES for ch in g):
                        continue
                    if not any(ch in CONTENT_HINT for ch in g):
                        continue
                    docs_by_phrase.setdefault(g, set()).add(r["source_file"])
    hits = [PhraseHit(g, len(docs)) for g, docs in docs_by_phrase.items() if len(docs) >= min_docs]
    hits.sort(key=lambda h: (h.doc_count, len(h.phrase)), reverse=True)
    kept: list[PhraseHit] = []
    for h in hits:
        if any(h.phrase in k.phrase for k in kept):
            continue
        kept.append(h)
    return kept[:20]


# ---------------------------------------------------------------- pipeline

def _topic_overlap(content: str, terms: set[str]) -> int:
    blocks = re.findall(r"[\u4e00-\u9fff]{4,}", content)
    grams = {g for b in blocks for g in (b[i:i+8] for i in range(max(0, len(b)-7))) if len(g) == 8}
    return len(grams & terms)


def broad_candidates(records: list[dict[str, str]], coverage: CoverageIndex,
                     limit: int = 40,
                     first_pass: FirstPassIndex | None = None) -> list[L2Candidate]:
    """Opt-in second pass: durable statements not covered by the current kit.

    The strict signal pass above only mines self-setbacks. A freshly bootstrapped
    kit also needs the reverse view: identity/rules/principles that appear in the
    cold DB but are absent from the six files. This mode is deliberately
    conservative: it requires a durable cue, drops prompt/material records, and
    marks every result needs_llm so no rule output is treated as a conclusion.
    """
    money: list[L2Candidate] = []
    l1_pending = first_pass.pending_rec_ids if first_pass is not None else set()
    for r in records:
        if r["role"] != "user" or r["rec_id"] in coverage.covered_rec_ids:
            continue
        if r["rec_id"] in l1_pending:
            continue
        title = _source_title(r["source_file"])
        if any(marker in title for marker in PERSONAL_TITLE_MARKERS):
            continue
        if any(marker in r["content"] for marker in L2_NOISE_MARKERS):
            continue
        if any(marker in r["content"][:80] for marker in L2_REQUEST_MARKERS):
            continue
        ok, _ = classify_narrative(r["content"])
        if not ok:
            continue
        first_sentence = split_sentences(r["content"])[0] if split_sentences(r["content"]) else ""
        if first_sentence and looks_like_process_talk(first_sentence)[0]:
            continue
        text = r["content"]
        if BROAD_META_RE.search(text[:160]):
            continue
        text_for_rule = text
        for term in _TECH_RULE_COMPOUNDS:
            text_for_rule = text_for_rule.replace(term, "")
        scores = {
            "core_fact": sum(2 for c in BROAD_IDENTITY if c in text),
            "hard_rule": sum(2 for c in BROAD_RULE if c in text_for_rule),
            "complaint": sum(2 for c in BROAD_PRINCIPLE if c in text),
            "recurring_mistake": sum(2 for c in BROAD_NEGATIVE if c in text),
        }
        signal, score = max(scores.items(), key=lambda kv: kv[1])
        if score <= 0:
            continue
        signal_cues = {
            "core_fact": BROAD_IDENTITY,
            "hard_rule": BROAD_RULE,
            "complaint": BROAD_PRINCIPLE,
            "recurring_mistake": BROAD_NEGATIVE,
        }[signal]

        def _sentence_has_signal_cue(sent: str) -> bool:
            check = sent
            if signal == "hard_rule":
                for term in _TECH_RULE_COMPOUNDS:
                    check = check.replace(term, "")
            return any(c in check for c in signal_cues)

        # Keep one short, self-contained declarative sentence that actually carries the
        # signal; dumping a 500-char request or a rhetorical question is noise.
        sentence = next(
            (s.strip() for s in split_sentences(text)
             if 20 <= len(s.strip()) <= 220
             and not is_pure_question_message(s)
             and not BROAD_META_RE.search(s)
             and not looks_like_process_talk(s)[0]
             and _sentence_has_signal_cue(s)),
            "",
        )
        if not sentence:
            continue
        excerpt = re.sub(r"\s+", " ", sentence)[:220]
        if is_covered_by_kit(r["rec_id"], text, excerpt, coverage):
            continue
        target, anchor = PROFILE_SECTION_MAP[signal]
        if signal == "core_fact":
            anchor = "## 一、身份候选"
        money.append(L2Candidate(
            candidate_id="",
            rec_id=r["rec_id"],
            created_at=r["created_at"],
            signal=signal,
            target_profile=target,
            section_anchor=anchor,
            evidence=f"broad_cue_score={score}; 规则法候选，需语义复核",
            excerpt=excerpt,
            source_file=r["source_file"],
            phrase_hits=score,
            needs_llm=True,
        ))

    money.sort(key=lambda c: (-c.phrase_hits, c.rec_id))
    return money[:limit]


def coverage_decide(records: list[dict[str, str]], coverage: CoverageIndex,
                    first_pass: FirstPassIndex, broad: bool = False
                    ) -> tuple[list[L2Candidate], list[dict[str, str]], list[L2Candidate]]:
    """Design §4.4 C0~C3. Returns (candidates, dropped_with_reason, cross_refs).

    C1 items already sitting in a layer-1 [待确认] list are cross-references,
    NOT duplicated as formal candidates (review F6): they are returned
    separately in `cross_refs` and excluded from the candidate count.
    """
    candidates: list[L2Candidate] = []
    cross_refs: list[L2Candidate] = []
    dropped: list[dict[str, str]] = []
    phrases = mine_repeated_phrases(records)
    repeated_texts = {p.phrase for p in phrases}

    personal = [r for r in records if r["role"] == "user"]
    for r in personal:
        ok, reason = classify_narrative(r["content"])
        if not ok:
            dropped.append({"rec_id": r["rec_id"], "reason": reason})
            continue
        signals = sentence_signals(split_sentences(r["content"]))
        if not (signals["complaint"] or signals["mistake"]):
            # Self-review fix: rule cannot decide ambiguous self-setback vs
            # AI-directed feedback. Keep them visible as needs_llm, never as a
            # conclusion and never silently dropped.
            if signals.get("ambiguous", 0):
                dropped.append({"rec_id": r["rec_id"], "reason": "needs_llm_ambiguous",
                                "excerpt": r["content"][:120]})
            else:
                dropped.append({"rec_id": r["rec_id"], "reason": "no_self_setback_signal"})
            continue
        # C0 — already in profiles (by rec_id OR punctuation-folded text)
        excerpt_preview = re.sub(r"\s+", " ", r["content"])[:200]
        if is_covered_by_kit(r["rec_id"], r["content"], excerpt_preview, coverage):
            dropped.append({"rec_id": r["rec_id"], "reason": "C0_covered_by_profile"})
            continue
        covered_any = any(_topic_overlap(r["content"], terms) >= 2
                          for terms in coverage.terms_by_profile.values())
        if covered_any:
            dropped.append({"rec_id": r["rec_id"], "reason": "C0_topic_covered"})
            continue
        # C2 — claimed by a REAL layer-1 pattern: do not re-produce
        real_claims = [c for c in first_pass.claims.get(r["rec_id"], [])
                       if c != "(keyword-only hit)"]
        if real_claims:
            dropped.append({"rec_id": r["rec_id"], "reason": "C2_claimed_by_L1_pattern"})
            continue

        if signals["mistake"] or "踩坑" in r["content"] or any(p in r["content"] for p in ("改细节", "没上线", "停在最后", "做错了", "啥也没做出来")):
            stype = "recurring_mistake"
        elif "放弃" in r["content"] or "彻底" in r["content"]:
            stype = "core_fact"
        elif "禁止" in r["content"] or "绝不" in r["content"]:
            stype = "hard_rule"
        elif "索引" in r["content"] or "回流" in r["content"] or "挂载" in r["content"]:
            stype = "index_flow"
        else:
            stype = "complaint"
        target, anchor = PROFILE_SECTION_MAP[stype]
        excerpt = excerpt_preview
        phrase_hits = sum(1 for p in repeated_texts if p in r["content"])
        evidence = (f"抱怨{int(signals['complaint'])}/错误{int(signals['mistake'])}; "
                    f"门禁过滤={','.join(str(x) for x in signals['filtered']) or '无'}; "
                    f"跨对话短语命中={phrase_hits}")
        candidate = L2Candidate(
            candidate_id="",  # assigned after sort
            rec_id=r["rec_id"],
            created_at=r["created_at"],
            signal=stype,
            target_profile=target,
            section_anchor=anchor,
            evidence=evidence,
            excerpt=excerpt,
            source_file=r["source_file"],
            cross_ref="none",
            phrase_hits=phrase_hits,
        )
        # C1 — already a layer-1 [待确认] item: cross-reference only, not a
        # duplicated candidate (review F6).
        if r["rec_id"] in first_pass.pending_rec_ids:
            candidate.cross_ref = "L1"
            cross_refs.append(candidate)
        else:
            candidates.append(candidate)
    # Broad mode is opt-in and additive; strict candidates keep priority in rank.
    if broad:
        existing_ids = {c.rec_id for c in candidates}
        candidates.extend(
            c for c in broad_candidates(records, coverage, first_pass=first_pass)
            if c.rec_id not in existing_ids
        )
    # F5 (partial): cross-document phrase hits drive candidate RANKING (first
    # class sort key) and the evidence field. Inclusion/exclusion still rests
    # on the complaint/mistake cues; phrase mining alone does not yet admit a
    # record — see design doc §4.1 limitation note.
    candidates.sort(key=lambda c: (-c.phrase_hits, c.rec_id))
    for i, c in enumerate(candidates, 1):
        c.candidate_id = f"L2-{i:04d}"
    for i, c in enumerate(cross_refs, 1):
        c.candidate_id = f"L1X-{i:04d}"
    return candidates, dropped, cross_refs


# ---------------------------------------------------------------- outputs

WARNING_BANNER = (
    "> ⚠️ **L2 个人层回流候选 · 不是环境层/项目 bug 层 · 全部 [待确认] · 未经本人签字不得写入正式档案。**\n"
    "> 每条都需本人确认「是否亲历」+ 独立 AI 双尺审查；`needs_llm=true` 表示语义判断未做，不得跳过。\n"
)


def render_candidates(candidates: list[L2Candidate], dropped: list[dict[str, str]] | None = None,
                      cross_refs: list[L2Candidate] | None = None) -> str:
    cross_refs = cross_refs or []
    lines = ["# L2 个人层回流候选报告", "", WARNING_BANNER,
             f"> 共 `{len(candidates)}` 条候选（真正 untold；不含 L1 交叉引用）。", ""]
    needs_llm = [d for d in (dropped or []) if d["reason"] == "needs_llm_ambiguous"]
    if needs_llm:
        lines.extend(["## 附：需语义判断（needs_llm · 规则拿不准，未列入候选）", ""])
        for d in needs_llm[:15]:
            lines.append(f"- `[{d['rec_id']}]` {d.get('excerpt','')[:80]}…")
        lines.append("")
    for c in candidates:
        lines.extend([
            f"### {c.candidate_id} [待确认] [{c.rec_id} | {c.created_at}]",
            f"- **信号**：{c.signal} ｜ **建议位置**：{c.target_profile} / {c.section_anchor}",
            f"- **证据**：{c.evidence}",
            f"- **溯源**：`source_file={c.source_file}` ｜ **L1 关系**：{c.cross_ref}",
            f"- **needs_llm**：{str(c.needs_llm).lower()} ｜ **状态**：{c.status}",
            f"- **原文摘录**：> {c.excerpt}",
            "",
        ])
    if cross_refs:
        lines.extend([
            f"## 附：与 L1 交叉引用（`{len(cross_refs)}` 条 · 已在一层待确认清单，不重复产出）",
            "",
        ])
        for c in cross_refs:
            lines.extend([
                f"### {c.candidate_id} [{c.rec_id} | {c.created_at}]",
                f"- **信号**：{c.signal} ｜ **L1 关系**：{c.cross_ref}",
                f"- **溯源**：`source_file={c.source_file}`",
                f"- **原文摘录**：> {c.excerpt}",
                "",
            ])
    return "\n".join(lines)


def render_patches(candidates: list[L2Candidate]) -> dict[str, str]:
    patches: dict[str, list[str]] = {}
    for c in candidates:
        block = [
            f"### {c.candidate_id} [待确认] [{c.rec_id} | {c.created_at}] 建议位置：{c.target_profile} / {c.section_anchor}",
            f"- **信号**：{c.signal} ｜ {c.evidence}",
            f"- **原文摘录**：> {c.excerpt}",
            "- **复核**：□ 本人亲历  □ AI 代做/转述/材料  □ 已讲过  □ 值得升格",
            "- **独立 AI 双尺审查**：□ 规范尺  □ 需求尺（≤3 轮）",
            "- **本人签字**：__________  日期：__________",
            "",
        ]
        patches.setdefault(c.target_profile, []).extend(block)
    out: dict[str, str] = {}
    for name, body in patches.items():
        out[name] = (
            "<!-- L2-BACKFILL-BEGIN · 机器生成 · 未经本人签字不生效 -->\n"
            "## 附：二层回流待确认区\n\n"
            + "\n".join(body)
            + "<!-- L2-BACKFILL-END -->\n"
        )
    return out


def load_review_ledger(path: pathlib.Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    rows: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            rows[obj["candidate_id"]] = obj
        except (json.JSONDecodeError, KeyError):
            continue
    return rows


_SIGN_STATE: dict[str, set[Status]] = {
    "pending": {"reviewed", "rejected", "needs_llm"},
    "reviewed": {"signed", "rejected", "needs_llm"},
    "needs_llm": {"reviewed", "rejected"},
    "signed": {"archived"},
    "archived": set(),
    "rejected": set(),
}

SIGNING_KEY_ENV = "XH_SIGNING_KEY"
SIGNATURE_ALGO = "hmac-sha256-v1"


def signing_key_path() -> pathlib.Path:
    """Key lives outside the repo so a copied ledger alone cannot be signed."""
    override = os.environ.get("XH_SIGNING_KEY_FILE")
    if override:
        return pathlib.Path(override).expanduser()
    return pathlib.Path.home() / ".xh-dossier" / "signing.key"


def load_signing_key() -> bytes | None:
    env_key = os.environ.get(SIGNING_KEY_ENV, "").strip()
    if env_key:
        return env_key.encode("utf-8")
    path = signing_key_path()
    if path.is_file():
        value = path.read_text(encoding="utf-8", errors="replace").strip()
        return value.encode("utf-8") if value else None
    return None


def init_signing_key() -> pathlib.Path:
    """Create a per-user key once. The key itself is never printed."""
    path = signing_key_path()
    if path.is_file() and path.read_text(encoding="utf-8", errors="replace").strip():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secrets.token_hex(32), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def _signature_payload(row: dict) -> dict[str, str]:
    """Fields that must not change after a human signs the row.

    ``status`` is intentionally excluded: a successfully applied row becomes
    ``archived``. ``signature`` / audit fields are excluded to avoid recursion.
    """
    keys = ("candidate_id", "rec_id", "layer", "target_profile",
            "reviewer", "signed_at", "note")
    return {k: str(row.get(k, "")) for k in keys}


def _row_signature(row: dict, key: bytes) -> str:
    payload = json.dumps(_signature_payload(row), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_row_signature(row: dict, key: bytes) -> bool:
    signature = str(row.get("signature", ""))
    if not signature or row.get("signature_algo") != SIGNATURE_ALGO:
        return False
    return hmac.compare_digest(signature, _row_signature(row, key))


def audit_path_for(ledger_path: pathlib.Path) -> pathlib.Path:
    if ledger_path.name.endswith(".jsonl"):
        return ledger_path.with_name(ledger_path.name[:-len(".jsonl")] + ".audit.jsonl")
    return ledger_path.with_name(ledger_path.name + ".audit.jsonl")


def append_audit(ledger_path: pathlib.Path, action: str, row: dict) -> None:
    """Append-only hash chain; a deleted/reordered event is detectable."""
    audit_path = audit_path_for(ledger_path)
    prev_hash = ""
    if audit_path.is_file():
        rows = [ln for ln in audit_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        if rows:
            try:
                prev_hash = str(json.loads(rows[-1]).get("hash", ""))
            except json.JSONDecodeError:
                prev_hash = "INVALID"
    event = {
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "action": action,
        "candidate_id": row.get("candidate_id", ""),
        "status": row.get("status", ""),
        "reviewer": row.get("reviewer", ""),
        "payload_hash": hashlib.sha256(
            json.dumps(_signature_payload(row), ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "prev_hash": prev_hash,
    }
    event["hash"] = hashlib.sha256(
        json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def verify_audit_chain(ledger_path: pathlib.Path) -> tuple[bool, str]:
    audit_path = audit_path_for(ledger_path)
    if not audit_path.is_file():
        return False, "AUDIT_LOG_MISSING"
    prev_hash = ""
    for lineno, line in enumerate(audit_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return False, f"AUDIT_JSON_INVALID:{lineno}"
        stored = str(event.pop("hash", ""))
        expected = hashlib.sha256(
            json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if not hmac.compare_digest(stored, expected):
            return False, f"AUDIT_HASH_INVALID:{lineno}"
        if str(event.get("prev_hash", "")) != prev_hash:
            return False, f"AUDIT_CHAIN_BROKEN:{lineno}"
        prev_hash = stored
    return True, "ok"



def update_review(path: pathlib.Path, candidate_id: str, status: Status,
                  reviewer: str, note: str = "") -> dict:
    ledger = load_review_ledger(path)
    row = ledger.get(candidate_id, {"candidate_id": candidate_id, "layer": 2, "status": "pending",
                                   "needs_llm": False, "needs_llm_resolved": False})
    old = row.get("status", "pending")
    if status not in _SIGN_STATE.get(old, set()):
        raise ValueError(f"ILLEGAL_STATE_TRANSITION: {old} -> {status} for {candidate_id}")
    if status == "signed":
        # F4: a needs_llm candidate whose open question was never explicitly
        # adjudicated may not be signed directly (design §7.3-5).
        if row.get("needs_llm") and not row.get("needs_llm_resolved"):
            raise ValueError(
                f"NEEDS_LLM_UNRESOLVED: {candidate_id} needs explicit adjudication before signed"
            )
        if not reviewer:
            raise ValueError("SIGNATURE_REQUIRES_REVIEWER: signed needs --by")
        key = load_signing_key()
        if key is None:
            # First use on this machine: create the out-of-repo key once. This
            # keeps the human flow short while still making a hand-edited
            # ledger row fail at --apply-signed (it has no valid signature).
            key_path = init_signing_key()
            key = load_signing_key()
            if key is None:
                raise ValueError(
                    "SIGNING_KEY_MISSING: cannot read or create signing key; "
                    f"check permissions on {key_path}"
                )
            print(f"SIGNING_KEY_AUTO_CREATED {key_path}", file=sys.stderr)
    # Explicit adjudication loop closed only when a needs_llm item is reviewed
    # back to reviewed; a plain pending->reviewed does not resolve it.
    resolved = bool(row.get("needs_llm_resolved"))
    if old == "needs_llm" and status == "reviewed":
        resolved = True
    row.update({
        "status": status,
        "reviewer": reviewer,
        "note": note,
        "needs_llm": bool(row.get("needs_llm", False)),
        "needs_llm_resolved": resolved,
        "reviewed_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "signed_at": datetime.datetime.now().isoformat(timespec="seconds") if status == "signed" else row.get("signed_at"),
    })
    if status == "signed":
        key = load_signing_key()
        assert key is not None  # guarded above
        row["signature_algo"] = SIGNATURE_ALGO
        row["signature"] = _row_signature(row, key)
    elif status != "archived":
        # A later transition (e.g. signed -> reviewed) invalidates the old
        # signature; archived keeps it as the historical seal.
        row.pop("signature", None)
        row.pop("signature_algo", None)
    ledger[candidate_id] = row
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(v, ensure_ascii=False) for v in ledger.values()) + "\n", encoding="utf-8")
    append_audit(path, f"status:{status}", row)
    return row


def apply_signed(patches_dir: pathlib.Path, profiles_dir: pathlib.Path,
                 ledger: dict[str, dict], confirm: bool,
                 ledger_path: pathlib.Path | None = None) -> dict:
    """Only signed candidates, only with explicit --confirm. AGENTS.md stays read-only.

    F1/F2: ledger target_profile is an editable input — whitelist + containment
    validated via safe_profile_target; traversal / non-whitelisted / escaped
    targets are rejected, not written.
    F7: successfully written rows are persisted back to the ledger as archived
    (with archived_at), so the audit chain records what was actually patched.
    """
    if not confirm:
        return {"applied": 0, "rejected": 0, "reason": "NEEDS_CONFIRM"}
    signed_rows = [(cid, row) for cid, row in ledger.items() if row.get("status") == "signed"]
    if not signed_rows:
        return {"applied": 0, "rejected": 0, "reason": "NO_SIGNED_ROWS"}
    if ledger_path is not None:
        key = load_signing_key()
        if key is None:
            return {"applied": 0, "rejected": len(signed_rows),
                    "reason": "SIGNING_KEY_MISSING"}
        chain_ok, chain_reason = verify_audit_chain(ledger_path)
        if not chain_ok:
            return {"applied": 0, "rejected": len(signed_rows),
                    "reason": chain_reason}
        # Fail closed before touching any profile: one tampered signed row means
        # the whole ledger is no longer trustworthy.
        for cid, row in signed_rows:
            if not verify_row_signature(row, key):
                return {"applied": 0, "rejected": len(signed_rows), "reason": f"SIGNATURE_INVALID:{cid}"}
    applied = 0
    rejected = 0
    base = profiles_dir.resolve()
    for cid, row in ledger.items():
        if row.get("status") != "signed":
            continue
        target = row.get("target_profile", "")
        try:
            actual = safe_profile_target(target, profiles_dir)
        except ValueError:
            rejected += 1
            continue
        if AGENTS_READ_ONLY and actual.name == "AGENTS.md":
            continue
        if not actual.is_file():
            alt = profiles_dir / "04-反面案例清单.md"
            if actual.name.startswith("04-") and alt.is_file():
                actual = alt.resolve()
                if actual.parent != base:
                    rejected += 1
                    continue
        patch = patches_dir / f"{actual.name}.patch.md"
        if not patch.is_file() or not actual.is_file():
            continue
        body = patch.read_text(encoding="utf-8", errors="replace")
        if cid not in body:
            continue
        text = actual.read_text(encoding="utf-8", errors="replace")
        if "L2-BACKFILL-END" in text:
            continue  # already has a pending zone; human merges manually
        actual.write_text(text.rstrip() + "\n\n" + body, encoding="utf-8")
        row["status"] = "archived"
        row["archived_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        applied += 1
        if ledger_path is not None:
            append_audit(ledger_path, "apply:archived", row)
    if ledger_path is not None and applied:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(
            "\n".join(json.dumps(v, ensure_ascii=False) for v in ledger.values()) + "\n",
            encoding="utf-8",
        )
    return {"applied": applied, "rejected": rejected, "reason": "ok"}


def run_deep_backfill(profiles_dir: pathlib.Path, first_pass_md: pathlib.Path,
                      db_path: pathlib.Path, out_dir: pathlib.Path,
                      broad: bool = False) -> dict:
    profiles = load_profiles(profiles_dir)
    coverage = build_coverage_index(profiles, profiles_dir=profiles_dir)
    fp = parse_first_pass(first_pass_md)   # will raise if missing — mandatory input
    records = load_records(db_path)
    candidates, dropped, cross_refs = coverage_decide(records, coverage, fp, broad=broad)

    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "l2_candidates.md"
    report_path.write_text(render_candidates(candidates, dropped, cross_refs), encoding="utf-8")

    patches_dir = out_dir / "l2_profile_patches"
    patches_dir.mkdir(parents=True, exist_ok=True)
    for name, body in render_patches(candidates).items():
        (patches_dir / f"{name}.patch.md").write_text(body, encoding="utf-8")

    ledger_path = out_dir / "l2_review.jsonl"
    # Seed one ledger row per formal candidate, carrying needs_llm so the sign
    # state machine has the data link it needs (F4). Existing human-reviewed
    # rows are preserved (setdefault).
    existing = load_review_ledger(ledger_path)
    for c in candidates:
        existing.setdefault(c.candidate_id, {
            "candidate_id": c.candidate_id,
            "rec_id": c.rec_id,
            "layer": 2,
            "signal": c.signal,
            "target_profile": c.target_profile,
            "status": c.status,
            "needs_llm": c.needs_llm,
            "needs_llm_resolved": False,
            "reviewer": "",
            "note": "",
        })
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(
        "\n".join(json.dumps(v, ensure_ascii=False) for v in existing.values()) + "\n",
        encoding="utf-8",
    )

    return {
        "records": len(records),
        "personal_records": sum(1 for r in records if r["role"] == "user"),
        "candidates": len(candidates),
        "dropped": len(dropped),
        "cross_ref_L1": len(cross_refs),
        "report": str(report_path),
        "patches_dir": str(patches_dir),
        "ledger": str(ledger_path),
        "dropped_by_reason": _reason_counts(dropped),
    }


def _reason_counts(dropped: list[dict[str, str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for d in dropped:
        out[d["reason"]] = out.get(d["reason"], 0) + 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Layer-2 deep backfill (candidates -> review -> sign -> patch).")
    ap.add_argument("--profiles", type=pathlib.Path, help="Directory of the 6 hot-load profile files")
    ap.add_argument("--first-pass", type=pathlib.Path, help="Layer-1 backfill_candidates.md (MANDATORY)")
    ap.add_argument("--db", type=pathlib.Path, help="Cold index SQLite DB")
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("work/l2_out"), help="Output dir")
    ap.add_argument("--sign", help="Candidate id to sign/review")
    ap.add_argument("--status", default="signed", help="New status for --sign")
    ap.add_argument("--by", default="", help="Reviewer name (required for signed)")
    ap.add_argument("--note", default="")
    ap.add_argument("--apply-signed", action="store_true", help="Write signed candidates into profiles")
    ap.add_argument("--confirm", action="store_true", help="Second confirmation for --apply-signed")
    ap.add_argument("--init-signing-key", action="store_true",
                    help="Create the per-user signing key once (needed before --sign signed)")
    ap.add_argument("--broad", action="store_true",
                    help="Opt-in: also propose durable identity/rule/principle records not cited by the kit")
    args = ap.parse_args()

    if args.init_signing_key:
        path = init_signing_key()
        print(f"SIGNING_KEY_READY {path}")
        return 0

    ledger_path = args.out / "l2_review.jsonl"
    if args.sign:
        row = update_review(ledger_path, args.sign, args.status, args.by, args.note)  # type: ignore[arg-type]
        print(f"REVIEW_OK {row['candidate_id']} -> {row['status']}")
        return 0
    if args.apply_signed:
        if not args.profiles:
            ap.error("--apply-signed requires --profiles (directory of the 6 hot-load profiles)")
        res = apply_signed(args.out / "l2_profile_patches", args.profiles,
                           load_review_ledger(ledger_path), args.confirm,
                           ledger_path=ledger_path)
        print(f"APPLY_SIGNED applied={res['applied']} rejected={res['rejected']} reason={res['reason']}")
        return 0
    if not (args.profiles and args.first_pass and args.db):
        ap.error("--profiles, --first-pass and --db are all required for candidate generation")
    res = run_deep_backfill(args.profiles, args.first_pass, args.db, args.out, broad=args.broad)
    print("L2_BACKFILL_OK " + " ".join(f"{k}={v}" for k, v in res.items() if k != "dropped_by_reason"))
    print("dropped_by_reason=" + json.dumps(res["dropped_by_reason"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
