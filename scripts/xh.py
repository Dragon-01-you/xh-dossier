#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""XH-Dossier one-entry CLI for a fresh local Agent.

Design goals:
- no third-party dependency for the core path;
- every command prints a stable OK/FAIL token and a machine-readable JSON receipt;
- a new Agent only needs to read AGENT_START_HERE.md and call `python scripts/xh.py doctor`.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib
import json
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timezone, timedelta

from archive_io import diagnose_missing, encoding_error_message

audit = importlib.import_module("12_pipeline_audit")
envmod = importlib.import_module("00_env_check")
INTERVIEW = importlib.import_module("interview_source")

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
TEMPLATES = ROOT / "templates"
SAMPLE_RAW = ROOT / "examples" / "sample_raw"
SAMPLE_INTERVIEW = ROOT / "examples" / "sample_interview"

REQUIRED_SCRIPTS = [
    "01_clean_and_index.py",
    "02_four_way_match.py",
    "03_validate_kit.py",
    "04_bootstrap_kit.py",
]
OPTIONAL_SCRIPTS = [
    "00_export_wizard.py",
    "05_deep_backfill.py",
    "05_temporal_index.py",
    "06_graph_index.py",
    "07_recall_time_graph.py",
    "09_export_coverage.py",
]
KIT_FILES = [
    "AGENTS.md",
    "00-总入口索引.md",
    "01-身份与当前主线.md",
    "02-核心判断准则.md",
    "03-硬规则与表达黑话.md",
    "04-正反例避坑账.md",
]

# Issue #90: every freshly built draft starts as review_status=pending. Only a
# human `review --confirm` flips it to confirmed; verify / downstream S7 block
# until then. The sidecar lives next to the kit so the gate follows the kit.
REVIEW_STATUS_REL = pathlib.Path("_evidence") / "review.json"
REVIEW_PENDING = "pending_review"
REVIEW_CONFIRMED = "reviewed"
# Batch-2 trust: a sign-off records the six archive sha256 hashes so verify can
# prove the kit has not drifted since signing. No HMAC / asymmetric key is
# stored locally under ~/.xh-dossier/. The `signature` field below is a reserved
# empty slot: if a real keyed scheme is added later, fill it there and check it
# in verify; do not invent a secret now.
REVIEW_SCHEMA = "review.v2"
REVIEW_SIGNATURE_RESERVED = None

# A raw-only thin draft (built with --allow-thin) is explicitly NOT deliverable.
# The banner goes into every kit file and the build summary; the sidecar lets
# verify / package detect the state without parsing prose.
THIN_SIDECAR_REL = pathlib.Path("_evidence") / "thin_draft.json"
THIN_MARKER_TEXT = "非成品，不可交付"
THIN_BANNER = (
    "> ⚠️ 非成品，不可交付：本稿为 --allow-thin 薄稿，缺访谈 A 级基准，"
    "禁止交付、打包或签字复核；补完访谈并重新 build 后才可走下游流程。"
)


def _review_status_path(kit: pathlib.Path) -> pathlib.Path:
    return kit / REVIEW_STATUS_REL


def _load_review_sidecar(kit: pathlib.Path) -> dict[str, object] | None:
    """Parse the sidecar; return None when missing, corrupt, or not a JSON object."""
    path = _review_status_path(kit)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _read_review_status(kit: pathlib.Path) -> str:
    data = _load_review_sidecar(kit)
    if data is None:
        return REVIEW_PENDING
    status = str(data.get("status", REVIEW_PENDING)).strip()
    return status if status in (REVIEW_PENDING, REVIEW_CONFIRMED) else REVIEW_PENDING


def _sha256_file(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _kit_file_hashes(kit: pathlib.Path) -> tuple[dict[str, str], list[str]]:
    """Map canonical archive name -> sha256; list canonical names that are absent."""
    files: dict[str, str] = {}
    missing: list[str] = []
    for name in KIT_FILES:
        actual = _kit_actual_name(kit, name)
        if actual is None:
            missing.append(name)
        else:
            files[name] = _sha256_file(actual)
    return files, missing


def _hash_digest(files: dict[str, str]) -> str:
    """One digest over sorted `name:hash` lines, for a single-glance comparison."""
    payload = "\n".join(f"{name}:{files[name]}" for name in sorted(files))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _write_review_status(kit: pathlib.Path, status: str, note: str = "") -> pathlib.Path:
    """Write a minimal sidecar. Only the fresh-build pending state uses this;
    a human confirm goes through `_write_signed_review` with file hashes."""
    path = _review_status_path(kit)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"status": status, "at": _now(), "note": note}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _write_signed_review(kit: pathlib.Path, signer: str, note: str) -> pathlib.Path:
    """Persist the hash-based sign-off: who signed, when, which kit, and the six
    file hashes plus one digest over them. No secret key is involved."""
    files, _missing = _kit_file_hashes(kit)
    path = _review_status_path(kit)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "schema": REVIEW_SCHEMA,
        "status": REVIEW_CONFIRMED,
        "signer": signer,
        "at": _now(),
        "kit": str(kit.resolve()),
        "files": files,
        "hashes_digest": _hash_digest(files),
        "note": note or "",
        # Reserved for a future keyed signature; intentionally null.
        "signature": REVIEW_SIGNATURE_RESERVED,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def review_block_reason(kit: pathlib.Path) -> str | None:
    """Human-readable blocker when the kit has not been personally confirmed."""
    if _read_review_status(kit) == REVIEW_CONFIRMED:
        return None
    return (
        f"REVIEW_NOT_REVIEWED: 六份档案还没经过本人复核（review_status=pending_review，{kit}）。"
        "下游检索与 S7 三问盲测必须等复核回执落盘后再跑；"
        f"复核命令：py -3.12 -X utf8 scripts/xh.py review --confirm --kit {kit}"
    )


def _kit_is_thin(kit: pathlib.Path) -> bool:
    """True when the kit is a raw-only thin draft (sidecar or banner present)."""
    sidecar = kit / THIN_SIDECAR_REL
    if sidecar.is_file():
        try:
            if bool(json.loads(sidecar.read_text(encoding="utf-8")).get("thin_draft")):
                return True
        except (OSError, json.JSONDecodeError):
            pass
    for md in kit.rglob("*.md"):
        try:
            if THIN_MARKER_TEXT in md.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


def _mark_thin_draft(kit: pathlib.Path) -> None:
    """Stamp every kit file + the sidecar so downstream verify/package see it."""
    kit.mkdir(parents=True, exist_ok=True)
    for canonical in KIT_FILES:
        target = _kit_actual_name(kit, canonical)
        if target is None:
            continue
        body = target.read_text(encoding="utf-8", errors="replace")
        if THIN_MARKER_TEXT in body:
            continue
        target.write_text(THIN_BANNER + "\n\n" + body, encoding="utf-8")
    sidecar = kit / THIN_SIDECAR_REL
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps(
        {"thin_draft": True, "reason": "--allow-thin: no interview A-level facts", "at": _now()},
        ensure_ascii=False, indent=2), encoding="utf-8")


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _receipt(name: str, ok: bool, **data: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "command": name,
        "ok": ok,
        "at": _now(),
        "root": str(ROOT),
    }
    payload.update(data)
    return payload


def _write_receipt(name: str, payload: dict[str, object]) -> pathlib.Path:
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / f"xh-{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _run(args: list[str]) -> int:
    print("RUN:", " ".join(args))
    proc = subprocess.run(args, cwd=str(ROOT), text=True)
    print("EXIT:", proc.returncode)
    return proc.returncode


def _run_capture(args: list[str]) -> tuple[int, str]:
    """Run a step, echo its output verbatim, and return (exit_code, stdout_text)."""
    print("RUN:", " ".join(args))
    proc = subprocess.run(
        args,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.stdout:
        print(proc.stdout, end="" if proc.stdout.endswith("\n") else "\n")
    if proc.stderr:
        print(proc.stderr, end="" if proc.stderr.endswith("\n") else "\n", file=sys.stderr)
    print("EXIT:", proc.returncode)
    return proc.returncode, (proc.stdout or "")


_ORIGINAL_RUN = _run


def _run_or_capture(args: list[str]) -> tuple[int, str]:
    """Run a step and also return its stdout, without breaking `_run` monkeypatching.

    Real builds use the teeing path so the stage-conversion summary can read
    `INDEX_OK` / `FOUR_WAY_OK` counters. When `_run` has been replaced (tests),
    the replacement is the single source of truth and no output is captured.
    """
    if _run is not _ORIGINAL_RUN:
        return _run(args), ""
    return _run_capture(args)


def _format_reason_map(reasons: dict[str, int]) -> str:
    if not reasons:
        return "无"
    top = sorted(reasons.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:6]
    return "，".join(f"{k}={v}" for k, v in top)


def _render_build_summary(
    *,
    ingest_out: str,
    match_out: str,
    l2_out: str,
    graph_out: str,
    validate_out: str,
    validate_ok: bool,
    kit_base: pathlib.Path,
    kit_final: pathlib.Path,
    l2_dir: pathlib.Path,
    interview: pathlib.Path | None,
) -> str:
    """Issue #130: Render a 10-second human-readable stage conversion summary."""
    # Step 1: ingest
    m_idx = re.search(r"INDEX_OK\s+total_raw=(\d+)\s+dedup_skipped=(\d+)\s+indexed=(\d+)", ingest_out)
    raw_total = int(m_idx.group(1)) if m_idx else 0
    dedup_skip = int(m_idx.group(2)) if m_idx else 0
    indexed_n = int(m_idx.group(3)) if m_idx else 0

    # Step 2: four-way match
    m_fw = re.search(r"FOUR_WAY_OK\s+records=(\d+)\s+clusters=(\d+)", match_out)
    fw_clusters = int(m_fw.group(2)) if m_fw else 0

    # Step 3: L1 bootstrap stats (read from kit_base/_evidence/build-stats.json)
    stats_file = kit_base / "_evidence" / "build-stats.json"
    bstats: dict[str, object] = {}
    if stats_file.is_file():
        try:
            bstats = json.loads(stats_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            bstats = {}
    user_rows = int(bstats.get("user_rows", 0))
    usable_n = int(bstats.get("usable_records", 0))
    l1_filtered = bstats.get("filtered_by_reason", {}) if isinstance(bstats.get("filtered_by_reason"), dict) else {}
    l1_sections = bstats.get("sections", {}) if isinstance(bstats.get("sections"), dict) else {}
    iv_facts = int(bstats.get("interview_facts", 0))
    iv_warn = str(bstats.get("interview_warning", "") or "")
    highlights = list(bstats.get("highlights", [])) if isinstance(bstats.get("highlights"), list) else []

    # Step 4: L2 backfill
    m_l2 = re.search(
        r"L2_BACKFILL_OK\s+records=(\d+)\s+personal_records=(\d+)\s+candidates=(\d+)\s+dropped=(\d+)\s+cross_ref_L1=(\d+)",
        l2_out,
    )
    l2_personal = int(m_l2.group(2)) if m_l2 else 0
    l2_cands = int(m_l2.group(3)) if m_l2 else 0
    l2_dropped = int(m_l2.group(4)) if m_l2 else 0
    l2_xref = int(m_l2.group(5)) if m_l2 else 0
    l2_reasons: dict[str, int] = {}
    m_dr = re.search(r"dropped_by_reason=(\{.*\})", l2_out)
    if m_dr:
        try:
            l2_reasons = json.loads(m_dr.group(1))
        except json.JSONDecodeError:
            l2_reasons = {}

    # Sample L2 titles/excerpts
    l2_preview: list[str] = []
    l2_md = l2_dir / "l2_candidates.md"
    if l2_md.is_file():
        for ln in l2_md.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("- **原文摘录**：> "):
                l2_preview.append(f"[L2待确认] {ln.split('> ', 1)[1][:80]}")
                if len(l2_preview) >= 3:
                    break

    # Step 5: graph
    m_gr = re.search(r"GRAPH_BUILD\s+(\{.*\})", graph_out)
    gr_summary = "已跳过（--skip-retrieval）"
    if m_gr:
        try:
            gd = json.loads(m_gr.group(1))
            gr_summary = f"实体 {gd.get('entities', 0)} 个 / 关系边 {gd.get('edges', 0)} 条（否定拦截 {gd.get('negation_skipped', 0)} 条）"
        except json.JSONDecodeError:
            gr_summary = "已完成"

    # Step 6: validate scorecard lines
    sc_lines = [ln.strip() for ln in validate_out.splitlines() if ln.strip().startswith("- [")]

    l1_out_desc = (
        f"访谈 A 级 {iv_facts} 条；raw B 级（身份 {l1_sections.get('identity', 0)} / "
        f"主线 {l1_sections.get('mainline', 0)} / 准则 {l1_sections.get('principles', 0)} / "
        f"规则 {l1_sections.get('rules', 0)} / 正例 {l1_sections.get('positive', 0)} / "
        f"反例 {l1_sections.get('negative', 0)}）"
    )
    lines = [
        "# XH-Dossier 阶段转化摘要（PIPELINE_SUMMARY）",
        "",
        f"> 生成时间：{_now()} ｜ 交付目录：`{kit_final}` ｜ 严格验收：`{'VALIDATE_OK' if validate_ok else 'VALIDATE_FAIL'}`",
        "",
        "## 一、每步目标与数量转化（输入 → 过滤 → 产出）",
        "",
        "| 步骤 | 设计目标 | 输入数 | 按原因过滤数 | 实际产出 |",
        "|---|---|---|---|---|",
        f"| 1. 冷库清洗入库 | 原始导出只读入 SQLite 并去重 | {raw_total} 条原始记录 | 去重跳过={dedup_skip} | 入库 {indexed_n} 条（四路聚簇 {fw_clusters} 簇） |",
        f"| 2. L1 访谈校准与初稿 | 吸收 A 级访谈、过滤杂句生成 6 份初稿 | {user_rows} 条本人消息"
        + (f" + 访谈输入" if interview else "")
        + f" | {_format_reason_map(l1_filtered)} | 可用 {usable_n} 段 → {l1_out_desc} |",
        f"| 3. L2 差集挖掘 | 找回 6 份档案未覆盖的本人遗漏经验 | {l2_personal} 条本人消息 | 共拦截 {l2_dropped}（{_format_reason_map(l2_reasons)}） | 新增待确认候选 {l2_cands} 条（与 L1 交叉引用 {l2_xref} 条） |",
        f"| 4. 时间线与图索引 | 辅助多跳与双时态溯源检索 | {indexed_n} 条冷库记录 | 仅作辅助检索，不覆写 6 份 | {gr_summary} |",
        f"| 5. 严格结构与语义验收 | 核对出处、占位符、水话、PII 与评分卡 | 6 份档案 | — | {'VALIDATE_OK' if validate_ok else 'VALIDATE_FAIL'} |",
        "",
    ]
    if iv_warn:
        lines += [f"> ⚠️ {iv_warn}", ""]
    if sc_lines:
        lines += ["## 二、评分卡结论", ""] + sc_lines + [""]
    lines += ["## 三、本次挖出的关键条目预览", ""]
    preview = highlights + l2_preview
    if preview:
        for item in preview[:8]:
            lines.append(f"- {item}")
    else:
        lines.append("- （本轮样本较薄，暂无新增预览条目，建议补充访谈或更多导出记录）")
    lines += [
        "",
        "## 四、待本人确认动作清单（机器不代签字）",
        "",
        f"1. 打开 `{kit_final}` 核对带 `[待确认]` 的冲突与候选条目（原文行号在 `_evidence/`）。",
        f"2. 查看 `{l2_dir / 'l2_candidates.md'}` 中 {l2_cands} 条 L2 候选，确认是否亲历、是否值得升格。",
        f"3. 复核无误后由本人执行签字回执：`python -X utf8 scripts/xh.py review --confirm --kit {kit_final}`。",
        "",
    ]
    return "\n".join(lines)


def _script(name: str) -> pathlib.Path:
    return ROOT / "scripts" / name


def _kit_actual_name(folder: pathlib.Path, canonical: str) -> pathlib.Path | None:
    aliases = {
        "04-正反例避坑账.md": ["04-正反例避坑账.md", "04-反面案例清单.md"],
    }
    for name in aliases.get(canonical, [canonical]):
        candidate = folder / name
        if candidate.is_file():
            return candidate
    return None


def doctor(args: argparse.Namespace) -> int:
    root = (
        pathlib.Path(getattr(args, "root", None)).expanduser()
        if getattr(args, "root", None)
        else ROOT
    )
    scripts_dir = root / "scripts"
    template_dir = root / "templates"
    sample_dir = root / "examples" / "sample_raw"
    work_dir = root / "work"
    errors: list[str] = []
    warnings: list[str] = []
    scripts: dict[str, bool] = {}
    for name in REQUIRED_SCRIPTS:
        scripts[name] = (scripts_dir / name).is_file()
        if not scripts[name]:
            errors.append(f"missing scripts/{name}")
    optional: dict[str, bool] = {}
    for name in OPTIONAL_SCRIPTS:
        optional[name] = (scripts_dir / name).is_file()
        if not optional[name]:
            warnings.append(f"optional scripts/{name} missing")

    template_rels = [f"templates/{name}" for name in KIT_FILES]
    diag = diagnose_missing(root, template_rels)
    templates: dict[str, bool] = {}
    for rel in template_rels:
        name = pathlib.PurePosixPath(rel).name
        templates[name] = _kit_actual_name(template_dir, name) is not None or rel in diag.garbled
    for rel in diag.missing:
        if rel not in diag.garbled:
            errors.append(f"missing template {pathlib.PurePosixPath(rel).name}")
    if diag.garbled:
        errors.append("ENCODING_CORRUPT: " + encoding_error_message(diag).replace("\n", " | "))

    sample_count = 0
    if sample_dir.is_dir():
        sample_count = len([p for p in sample_dir.iterdir() if p.is_file()])
    if sample_count == 0:
        errors.append("examples/sample_raw is missing or empty")

    work_writable = False
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        probe = work_dir / ".xh-write-probe"
        probe.write_text("ok", encoding="utf-8")
        work_writable = probe.is_file()
        probe.unlink(missing_ok=True)
    except OSError:
        errors.append("work/ is not writable")

    py_ok = sys.version_info >= (3, 11)
    if not py_ok:
        errors.append(f"Python >=3.11 required, got {sys.version.split()[0]}")

    browsers = {
        "edge": pathlib.Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").is_file()
        or pathlib.Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe").is_file(),
        "chrome": pathlib.Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").is_file(),
    }
    if not any(browsers.values()):
        warnings.append("no Edge/Chrome found; browser export needs a human/browser Agent")

    gates_pending_n = gates_pending(root)

    payload = _receipt(
        "doctor",
        not errors,
        python=sys.version.split()[0],
        scripts=scripts,
        optional_scripts=optional,
        templates=templates,
        sample_raw_count=sample_count,
        work_writable=work_writable,
        browsers=browsers,
        gates_pending=gates_pending_n,
        errors=errors,
        warnings=warnings,
    )
    payload["root"] = str(root)
    path = _write_receipt("doctor", payload)
    print("DOCTOR_OK" if not errors else "DOCTOR_FAIL")
    print("receipt:", path)
    for err in errors:
        print("ERROR:", err)
    for warning in warnings:
        print("WARN:", warning)
    if gates_pending_n is not None:
        print(f"GATES_PENDING n={gates_pending_n}")
    return 0 if not errors else 1


# ---------------------------------------------------------------------------
# Batch 3 (2026-12-04): env-check readiness + retro gate candidates.
#
# Hard rules for this layer:
# - env-check never lies about readiness: every missing piece prints [GAP]
#   with evidence, next step, and who has to act (Agent 可做 / 必须本人点一下).
# - retro only emits a *candidate skeleton*. Machine lines are extracted
#   mechanically from the receipt / ledger; every judgment paragraph stays a
#   `<!-- 芯火本人填写 -->` placeholder. The Agent does not draft the verdict.
# ---------------------------------------------------------------------------

GATES_DIR = pathlib.Path("docs") / "gates"
GATE_STATUS_PENDING = "候选·未落地"


def _resolve_root(args: argparse.Namespace) -> pathlib.Path:
    raw = getattr(args, "root", None)
    return pathlib.Path(raw).expanduser() if raw else ROOT


def _count_dir_files(folder: pathlib.Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(1 for p in folder.iterdir() if p.is_file())


def _probe_python_fts5() -> tuple[bool, str]:
    """Reusable Python/FTS5 probe: return (ok, evidence). Never opens a browser."""
    if sys.version_info < (3, 11):
        return False, f"Python {sys.version.split()[0]}（需 >=3.11）"
    try:
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE VIRTUAL TABLE _env_fts USING fts5(body, tokenize='trigram')")
            con.execute("INSERT INTO _env_fts(body) VALUES (?)", ("你好世界hello",))
            hits = con.execute(
                "SELECT count(*) FROM _env_fts WHERE body MATCH ?", ("你好世",)
            ).fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as exc:
        return False, f"SQLite FTS5 不可用：{exc}"
    if hits < 1:
        return False, "FTS5 建表成功但查询无结果，索引能力异常"
    return True, (
        f"Python {sys.version.split()[0]}；SQLite {sqlite3.sqlite_version} "
        "FTS5+trigram 建表 / 插入 / 查询通过"
    )


def env_check(args: argparse.Namespace) -> int:
    """Non-interactive readiness scan for the reflow environment.

    Reuses the filesystem probes from `00_env_check.py`; this function never
    launches a browser and never waits for console input.
    """
    root = _resolve_root(args)
    browser = getattr(args, "browser", "edge")
    download_override = (
        pathlib.Path(args.download_dir).expanduser()
        if getattr(args, "download_dir", None)
        else None
    )
    checks: list[dict[str, object]] = []

    # 1. Userscript manager extension (ScriptCat / Tampermonkey) present?
    managers = envmod.detect_managers(browser)
    if managers:
        names = ", ".join(sorted({m["name"] for m in managers}))
        profiles = ", ".join(sorted({m["profile"] for m in managers}))
        checks.append({
            "ok": True,
            "name": "扩展（ScriptCat/Tampermonkey）",
            "evidence": f"检测到 {names}（{profiles}）",
            "next": "无需动作；继续核对下方用户脚本开关与导出脚本。",
            "owner": "必须本人点一下",
        })
    else:
        checks.append({
            "ok": False,
            "name": "扩展（ScriptCat/Tampermonkey）",
            "evidence": f"未在 {browser} 用户数据目录检测到脚本管理器扩展目录",
            "next": "到 edge://extensions 或 chrome://extensions 确认；未装则从官方商店安装 ScriptCat（脚本猫）或 Tampermonkey。",
            "owner": "必须本人点一下",
        })

    # 2. AfterChat userscript clue inside the manager storage.
    afterchat = envmod.detect_afterchat(browser)
    if afterchat["found"]:
        checks.append({
            "ok": True,
            "name": "导出脚本（AfterChat）",
            "evidence": "检测到 AfterChat 存储：" + "; ".join(afterchat["hits"][:3]),
            "next": "无需动作。",
            "owner": "必须本人点一下",
        })
    else:
        checks.append({
            "ok": False,
            "name": "导出脚本（AfterChat）",
            "evidence": "未在脚本管理器 LevelDB 中检索到 AfterChat 线索",
            "next": "在管理器面板确认脚本已安装且处于启用；未装则从 GreasyFork #589622 安装 AfterChat。",
            "owner": "必须本人点一下",
        })

    # 3. Userscript permission toggle. The real toggle lives in extension
    # LevelDB and cannot be read from disk; best-effort proxy is the browser
    # Preferences developer_mode flag. Anything uncertain is reported GAP,
    # never assumed OK.
    if managers:
        dev_mode: bool | None = None
        for profile in envmod.profile_dirs(browser):
            prefs = envmod._read_preferences(profile)
            dev_mode = bool((prefs.get("extensions") or {}).get("ui", {}).get("developer_mode"))
            break
        if dev_mode:
            perm_ok, perm_evidence = True, "Preferences 探测到开发者模式已开；用户脚本开关仍请在扩展详情页目视确认"
            perm_next = "若仍导不出，进扩展详情页核对「允许运行用户脚本」开关是否打开。"
        else:
            perm_ok, perm_evidence = False, "Preferences 未显式记录开发者模式；开关存于扩展 LevelDB，Agent 无法从磁盘直接读出"
            perm_next = "在扩展管理页打开开发者模式，并在脚本管理器详情页打开「允许运行用户脚本」「允许访问文件网址」。"
    else:
        perm_ok, perm_evidence = False, "未先检测到脚本管理器，用户脚本开关无从核对"
        perm_next = "先装好脚本管理器，再到扩展详情页打开「允许运行用户脚本（Allow User Scripts）」。"
    checks.append({
        "ok": perm_ok,
        "name": "用户脚本权限开关",
        "evidence": perm_evidence,
        "next": perm_next,
        "owner": "必须本人点一下",
    })

    # 4. Export download directory writable?
    settings = envmod.download_settings(browser, override=download_override)
    export_dir = settings["directory"]
    writable, write_detail = envmod.writable_directory(export_dir)
    if writable:
        checks.append({
            "ok": True,
            "name": "导出目录可写",
            "evidence": f"{export_dir}（{write_detail}）",
            "next": "无需动作；导出文件先落这里，再归入 work/raw。",
            "owner": "Agent 可做",
        })
    else:
        checks.append({
            "ok": False,
            "name": "导出目录可写",
            "evidence": f"{export_dir}：{write_detail}",
            "next": "Agent 可先换一个可写目录探测；若原目录被系统只读 / 占用，需本人在系统设置里放开权限。",
            "owner": "必须本人点一下",
        })

    # 5. work/raw already holds exported originals?
    raw_dir = root / "work" / "raw"
    raw_n = _count_dir_files(raw_dir)
    if raw_n > 0:
        checks.append({
            "ok": True,
            "name": "work/raw 已有原件",
            "evidence": f"{raw_dir}（{raw_n} 个文件）",
            "next": "无需动作；入库前保持原件只读。",
            "owner": "Agent 可做",
        })
    else:
        checks.append({
            "ok": False,
            "name": "work/raw 已有原件",
            "evidence": f"{raw_dir} 不存在或为空",
            "next": "本人在聊天页用 AfterChat 导出会话原件放入 work/raw；Agent 不能替你登录或点导出按钮。",
            "owner": "必须本人点一下",
        })

    # 6. work/interview already holds the six-stage interview?
    iv_dir = root / "work" / "interview"
    iv_n = _count_dir_files(iv_dir)
    if iv_n > 0:
        checks.append({
            "ok": True,
            "name": "work/interview 已有访谈",
            "evidence": f"{iv_dir}（{iv_n} 个文件）",
            "next": "无需动作。",
            "owner": "Agent 可做",
        })
    else:
        checks.append({
            "ok": False,
            "name": "work/interview 已有访谈",
            "evidence": f"{iv_dir} 不存在或为空",
            "next": "本人按 6 阶段访谈回答，产物存 work/interview；Agent 只能提问，不能替你拍板。",
            "owner": "必须本人点一下",
        })

    # 7. Python / SQLite FTS5 usable?
    py_ok, py_evidence = _probe_python_fts5()
    checks.append({
        "ok": py_ok,
        "name": "Python / SQLite FTS5",
        "evidence": py_evidence,
        "next": "无需动作。" if py_ok else "Agent 可先更换可用 Python 环境探测；低版本或缺 FTS5 的安装需本人操作。",
        "owner": "Agent 可做" if py_ok else "必须本人点一下",
    })

    gaps = [c for c in checks if not c["ok"]]
    for c in checks:
        token = "OK" if c["ok"] else "GAP"
        print(f"[{token}] {c['name']}: {c['evidence']}")
        print(f"      下一步：{c['next']}")
        print(f"      归属：{c['owner']}")
    print()
    payload = _receipt(
        "env-check",
        not gaps,
        browser=browser,
        root=str(root),
        gaps=[c["name"] for c in gaps],
        checks=[{"name": c["name"], "ok": bool(c["ok"])} for c in checks],
    )
    _write_receipt("env-check", payload)
    if gaps:
        print(f"ENVCHECK_GAP n={len(gaps)}")
        return 1
    print("ENVCHECK_OK")
    return 0


def _slug_topic(topic: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9一-鿿]+", "-", topic.strip()).strip("-").lower()
    return slug or "topic"


def _read_receipt_facts(receipt_path: pathlib.Path) -> tuple[list[str], list[str]]:
    """Mechanically extract fact lines + failing ledger steps. No judgment."""
    facts: list[str] = []
    failed: list[str] = []
    if not receipt_path.is_file():
        facts.append(f"回执文件未找到：{receipt_path}（未从回执提取到字段）")
        return facts, failed
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        facts.append(f"回执无法解析：{receipt_path}（{exc}）")
        return facts, failed
    fields = ["ok", "at", "raw", "db", "kit", "l2", "report", "interview", "summary", "review_status"]

    def _fmt(value: object) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    parts = [f"{k}={_fmt(receipt.get(k))}" for k in fields if k in receipt]
    facts.append("回执字段：" + "；".join(parts))
    ledger = receipt_path.parent / "io_ledger.jsonl"
    if ledger.is_file():
        for row in audit.read_ledger(ledger):
            if row.get("exit_code") not in (0, None):
                failed.append(
                    f"step={row.get('step')} exit_code={row.get('exit_code')} "
                    f"seconds={row.get('seconds')} note={row.get('note')}"
                )
    if not failed:
        failed.append("（台账里没有 exit_code≠0 的步骤；失败信息若在终端输出，需本人回填）")
    return facts, failed


def _read_notes(notes_path: pathlib.Path | None) -> list[str]:
    if notes_path is None or not notes_path.is_file():
        return []
    lines = [ln.strip() for ln in notes_path.read_text(encoding="utf-8", errors="replace").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("#")]


def _gates_index_path(root: pathlib.Path) -> pathlib.Path:
    return root / GATES_DIR / "INDEX.md"


def _index_rows(index_path: pathlib.Path) -> list[list[str]]:
    rows: list[list[str]] = []
    if not index_path.is_file():
        return rows
    for line in index_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells:
            continue
        if set("".join(cells)) <= set("-: "):
            continue  # markdown separator row
        if cells[0] in {"日期", "date"}:
            continue
        rows.append(cells)
    return rows


def gates_pending(root: pathlib.Path) -> int | None:
    """Count candidate gates still `未落地`; None when INDEX.md does not exist."""
    index_path = _gates_index_path(root)
    if not index_path.is_file():
        return None
    pending = 0
    for cells in _index_rows(index_path):
        if len(cells) >= 3 and "未落地" in cells[2]:
            pending += 1
    return pending


def retro(args: argparse.Namespace) -> int:
    """Build a candidate gate skeleton from a build receipt.

    The machine only copies receipt / ledger facts into the file; every
    judgment paragraph is a placeholder for 芯火本人 to fill. Re-running the
    same topic refuses to overwrite an existing skeleton.
    """
    root = _resolve_root(args)
    topic = args.topic.strip()
    if not topic:
        print("RETRO_ERROR: --topic 不能为空")
        return 2

    if args.from_run:
        receipt_path = pathlib.Path(args.from_run).expanduser()
        if not receipt_path.is_absolute():
            receipt_path = root / receipt_path
    else:
        receipt_path = root / "work" / "xh-build.json"
    notes_path = pathlib.Path(args.notes).expanduser() if args.notes else None

    facts, failed_steps = _read_receipt_facts(receipt_path)
    notes = _read_notes(notes_path)

    date_str = _now()[:10]
    slug = _slug_topic(topic)
    gates_dir = root / GATES_DIR
    gates_dir.mkdir(parents=True, exist_ok=True)
    target = gates_dir / f"{date_str}-{slug}.md"

    if target.is_file():
        print(f"RETRO_SKIP_EXISTS {target}")
        print("同名门禁候选已存在：不覆盖已有正文。如需修订，请本人直接编辑该文件。")
        return 0

    fact_lines = "\n".join(f"- {f}（机器提取，待本人判断）" for f in facts)
    failed_lines = "\n".join(f"- {f}" for f in failed_steps)
    notes_block = "\n".join(f"> {ln}" for ln in notes) if notes else "> （未提供 --notes；本人手写备注留空）"

    body = f"""# 门禁候选：{topic}（{date_str}）

> 状态：{GATE_STATUS_PENDING}。本文件由 `xh.py retro` 从回执 / 台账机械提取事实行；判断性结论必须由本人填写，机器不代写“这次错在哪 / 该加什么检查”。

## 这次错在哪

### 机器提取（待本人判断，不是定稿结论）

{fact_lines}

### 台账里的失败步骤（exit_code≠0）

{failed_lines}

### 本人手写备注（原样收录，机器未改写）

{notes_block}

<!-- 芯火本人填写：这次到底错在哪、哪些是真教训、哪些只是偶发；机器提取的事实行需本人判断后再定稿 -->

## 该加什么检查

<!-- 芯火本人填写：下次开局 / doctor / 校验器要自动挡住什么；能落进命令或规则的，写清命令名或规则名 -->

## 怎么验证

<!-- 芯火本人填写：这条检查落地后，用什么样本、什么命令证明它真的拦住了同类问题 -->

## 状态

{GATE_STATUS_PENDING}
"""
    target.write_text(body, encoding="utf-8")

    index_path = _gates_index_path(root)
    rel_file = target.relative_to(gates_dir)
    rows = _index_rows(index_path)
    if not any(len(r) >= 4 and r[3] == str(rel_file) for r in rows):
        if not index_path.is_file():
            index_path.parent.mkdir(parents=True, exist_ok=True)
            index_path.write_text(
                "| 日期 | 主题 | 状态 | 文件 |\n|---|---|---|---|\n", encoding="utf-8")
        with index_path.open("a", encoding="utf-8") as fh:
            fh.write(f"| {date_str} | {topic} | {GATE_STATUS_PENDING} | {rel_file} |\n")

    print(f"RETRO_OK {target}")
    print(f"INDEX: {index_path}")
    print("说明：正文判断段落是空骨架，需本人填写后再把状态从「候选·未落地」改为落地。")
    return 0


def init(args: argparse.Namespace) -> int:
    for name in ["raw", "interview", "kit", "reports", "evidence", "extensions"]:
        (WORK / name).mkdir(parents=True, exist_ok=True)
    kit = WORK / "kit"
    copied: list[str] = []
    if not any(kit.iterdir()):
        for canonical in KIT_FILES:
            src = _kit_actual_name(TEMPLATES, canonical)
            if src is None:
                continue
            dst = kit / canonical
            shutil.copyfile(src, dst)
            copied.append(canonical)
    payload = _receipt("init", True, work=str(WORK), kit=str(kit), copied=copied,
                       empty_template_note=True)
    path = _write_receipt("init", payload)
    print("INIT_OK")
    print("work:", WORK)
    print("kit:", kit)
    print("copied:", ", ".join(copied) if copied else "(already populated)")
    print("说明：work/kit 现在是空白模板，里面的 <...> 还没填。")
    print("这时直接跑 validate --strict 会报占位符，这不是安装失败。")
    print("下一步：把聊天记录放进 work/raw 后跑 build；或先做 6 个阶段访谈，再校验。")
    print("receipt:", path)
    return 0


def export_setup(args: argparse.Namespace) -> int:
    cmd = [
        sys.executable, "-X", "utf8", str(_script("00_export_wizard.py")),
        "--browser", args.browser,
    ]
    if args.yes:
        cmd.append("--yes")
    if args.download_release:
        cmd.append("--download-release")
    if args.no_afterchat:
        cmd.append("--no-afterchat")
    return _run(cmd)


def demo(args: argparse.Namespace) -> int:
    demo_dir = WORK / "demo"
    if demo_dir.exists():
        # Windows can transiently refuse to remove a directory while a
        # previous demo/antivirus handle is still open. Never make the
        # first-run demo fail because of a stale work/demo; use a fresh
        # timestamped directory as the fallback.
        try:
            shutil.rmtree(demo_dir)
        except OSError:
            demo_dir = WORK / ("demo-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    demo_dir.mkdir(parents=True, exist_ok=True)
    db = demo_dir / "unified_index.db"
    report = demo_dir / "backfill_candidates.md"
    # The demo is a complete first-run sample: synthetic chat records plus a
    # synthetic 6-stage interview. It must reach a passing scorecard, otherwise
    # `install.ps1 -RunDemo` would print a scary SCORECARD_FAIL on a fresh PC.
    build_args = argparse.Namespace(
        raw=str(SAMPLE_RAW),
        db=str(db),
        kit=str(demo_dir / "kit"),
        l2=str(demo_dir / "layer2"),
        report=str(report),
        interview=str(SAMPLE_INTERVIEW),
        query="记错",
        skip_retrieval=False,
        apply_unsigned=True,
        kit_next=str(demo_dir / "kit_next"),
        enforce_score=True,
    )
    rc = build(build_args)
    payload = _receipt("demo", rc == 0, demo_dir=str(demo_dir), db=str(db),
                       report=str(report), interview=str(SAMPLE_INTERVIEW))
    path = _write_receipt("demo", payload)
    print("DEMO_OK" if rc == 0 else "DEMO_FAIL")
    print("receipt:", path)
    return rc


def ingest(args: argparse.Namespace) -> int:
    raw = pathlib.Path(args.raw).expanduser()
    db = pathlib.Path(args.db).expanduser()
    return _run([sys.executable, "-X", "utf8", str(_script("01_clean_and_index.py")), "--raw", str(raw), "--db", str(db), "--query", args.query])


def match(args: argparse.Namespace) -> int:
    db = pathlib.Path(args.db).expanduser()
    out = pathlib.Path(args.out).expanduser()
    cmd = [sys.executable, "-X", "utf8", str(_script("02_four_way_match.py")), "--db", str(db), "--out", str(out)]
    if args.keywords:
        cmd += ["--keywords", *args.keywords]
    return _run(cmd)


def bootstrap(args: argparse.Namespace) -> int:
    db = pathlib.Path(args.db).expanduser()
    out = pathlib.Path(args.out).expanduser()
    cmd = [sys.executable, "-X", "utf8", str(_script("04_bootstrap_kit.py")),
           "--db", str(db), "--out", str(out)]
    if args.interview:
        cmd += ["--interview", str(pathlib.Path(args.interview).expanduser())]
    return _run(cmd)


def _detect_interview_dir(raw: pathlib.Path, kit: pathlib.Path) -> pathlib.Path | None:
    """Find the default S1 interview directory without guessing unrelated paths.

    The official quick-start stores raw in ``work/raw`` and interview answers in
    ``work/interview``. Only look beside those two inputs; never search the
    whole disk or pick a random ``interview`` folder.
    """
    candidates = [raw.parent / "interview", raw.parent.parent / "interview",
                  kit.parent / "interview"]
    seen: set[str] = set()
    for candidate in candidates:
        try:
            key = str(candidate.resolve())
        except OSError:
            key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if not candidate.is_dir():
            continue
        if any(candidate.glob("*.md")):
            return candidate
    return None


def build(args: argparse.Namespace) -> int:
    """One-command chain: raw chat -> index -> match -> 6-file draft -> L2 proposal -> validate."""
    raw = pathlib.Path(args.raw).expanduser()
    db = pathlib.Path(args.db).expanduser()
    kit_base = pathlib.Path(args.kit).expanduser()
    kit = kit_base
    l2 = pathlib.Path(args.l2).expanduser()
    report = pathlib.Path(args.report).expanduser()
    interview = pathlib.Path(args.interview).expanduser() if args.interview else None
    ledger = pathlib.Path(args.ledger).expanduser() if getattr(args, "ledger", None) else None
    run_id = audit.new_run_id() if ledger else ""

    last_out = {"text": ""}

    def _recorded(cmd: list[str], *, name: str | None = None,
                  input_count: int | None = None, output_fn=None, note: str = "",
                  same_unit: bool = True) -> int:
        """Run one step, keep its stdout in `last_out`, and append its ledger row."""
        step_name = name or pathlib.Path(cmd[3]).stem
        rc, out = _run_or_capture(cmd)
        last_out["text"] = out
        if ledger is not None:
            output_count = None
            if output_fn is not None:
                try:
                    output_count = output_fn()
                except Exception:  # a broken counter must not hide the step result
                    output_count = None
                    note = (note + " counter_failed").strip()
            new_count = None
            if same_unit and input_count is not None and output_count is not None:
                new_count = output_count - input_count
            audit.append_step(ledger, run_id=run_id, step=step_name,
                              input_count=input_count, output_count=output_count,
                              new_count=new_count, exit_code=rc, note=note)
        return rc

    if interview is None and not getattr(args, "no_interview", False):
        detected = _detect_interview_dir(raw, kit)
        if detected is not None:
            interview = detected
            print(f"INTERVIEW_AUTO {interview}")
        else:
            # A common failure is: S1 wrote the answers, but the one-command
            # build silently ignored them. Make that visible instead of
            # producing a thin kit with interview=0.
            expected = raw.parent / "interview"
            if expected.is_dir():
                print(f"INTERVIEW_EMPTY_OR_NO_MD {expected}")
            else:
                print("INTERVIEW_NONE: 未传 --interview，且旁边没有可读的 interview/ 目录")

    # Gate 1: unknown labels are named and rejected, never dropped silently.
    bundle = INTERVIEW.load_interview(interview) if interview is not None else INTERVIEW.InterviewBundle()
    if bundle.unknown_labels:
        print(f"INTERVIEW_UNKNOWN_LABEL count={len(bundle.unknown_labels)}")
        for line in INTERVIEW.unknown_label_report(bundle):
            print("  " + line)
        print("INTERVIEW_UNKNOWN_LABEL: 用词表里的标签，或去 labels.json 登记新标签")
        return 1

    # Gate 2: build defaults to requiring an interview baseline. A raw-only
    # draft is only allowed behind the explicit --allow-thin switch, and it
    # comes stamped as a non-deliverable thin draft.
    allow_thin = bool(getattr(args, "allow_thin", False))
    thin = bundle.is_empty()
    enforce_score = (
        not getattr(args, "no_enforce_score", False)
        and getattr(args, "enforce_score", True)
    )
    if thin and not allow_thin:
        print(
            "INTERVIEW_MISSING: 访谈事实 0 条；build 默认要求访谈 A 级基准。"
            "只有显式 --allow-thin 才允许出只有 raw 的薄稿（薄稿标记非成品、不可交付）。"
        )
        return 1
    bootstrap_cmd = [sys.executable, "-X", "utf8", str(_script("04_bootstrap_kit.py")),
                      "--db", str(db), "--out", str(kit)]
    if interview is not None:
        bootstrap_cmd += ["--interview", str(interview)]
    match_cmd = [sys.executable, "-X", "utf8", str(_script("02_four_way_match.py")),
                 "--db", str(db), "--out", str(report)]
    keywords = getattr(args, "keywords", None)
    if keywords:
        match_cmd += ["--keywords", *keywords]
    l2_out = ""
    ingest_out = ""
    match_out = ""
    steps = [
        [sys.executable, "-X", "utf8", str(_script("01_clean_and_index.py")),
         "--raw", str(raw), "--db", str(db), "--query", args.query],
        match_cmd,
        bootstrap_cmd,
    ]
    for step in steps:
        name = pathlib.Path(step[3]).stem
        if name == "01_clean_and_index":
            rc = _recorded(step, input_count=audit.count_files(raw),
                           output_fn=lambda: audit.count_rows(db),
                           note="raw files -> db rows")
            ingest_out = last_out["text"]
        elif name == "04_bootstrap_kit":
            rc = _recorded(step, input_count=audit.count_rows(db),
                           output_fn=lambda: audit.count_md(kit),
                           note="db rows -> kit files (different units, new_count is null)",
                           same_unit=False)
        else:
            rc = _recorded(step, input_count=audit.count_rows(db),
                           output_fn=lambda: audit.count_rows(db),
                           note="db unchanged; candidates are not materialized here")
            match_out = last_out["text"]
        if rc != 0:
            return rc
    backfill_script = _script("05_deep_backfill.py")
    if backfill_script.is_file():
        rc, l2_out = _run_or_capture([
            sys.executable, "-X", "utf8", str(backfill_script),
            "--profiles", str(kit), "--first-pass", str(report),
            "--db", str(db), "--out", str(l2), "--broad",
        ])
        if rc != 0:
            return rc
    apply_script = _script("08_l2_apply.py")
    if args.apply_unsigned and apply_script.is_file() and (l2 / "l2_profile_patches").is_dir():
        kit_next = pathlib.Path(args.kit_next).expanduser() if args.kit_next else kit.parent / "kit_next"
        apply_cmd = [sys.executable, "-X", "utf8", str(apply_script),
                     "--kit", str(kit), "--l2", str(l2), "--out", str(kit_next)]
        # Thin drafts are explicitly raw-only rough copies: they are never
        # production-ready, so the enforced scorecard gate does not block
        # producing them; the thin banner + sidecar are the non-deliverable gate,
        # and verify/package refuse the draft downstream.
        if enforce_score and not thin:
            apply_cmd.append("--enforce-score")
        rc = _recorded(apply_cmd,
                       name="08_l2_apply", input_count=audit.count_candidates(l2),
                       output_fn=lambda: audit.count_md(kit_next),
                       note="candidates -> kit_next files (different units, new_count is null)",
                       same_unit=False)
        if rc != 0:
            return rc
        kit = kit_next

    graph_out = ""
    if not args.skip_retrieval and all(_script(n).is_file() for n in ("05_temporal_index.py", "06_graph_index.py", "07_recall_time_graph.py")):
        for step in (
            [sys.executable, "-X", "utf8", str(_script("05_temporal_index.py")), "--db", str(db), "--action", "backfill"],
            [sys.executable, "-X", "utf8", str(_script("06_graph_index.py")), "--db", str(db), "--action", "build", "--rebuild"],
            [sys.executable, "-X", "utf8", str(_script("07_recall_time_graph.py")), "--db", str(db), "--since", "2026-01-01", "--limit", "5"],
            [sys.executable, "-X", "utf8", str(_script("07_recall_time_graph.py")), "--db", str(db), "--entity", "Python", "--limit", "5"],
            [sys.executable, "-X", "utf8", str(_script("07_recall_time_graph.py")), "--db", str(db), "--keyword", str(args.query), "--limit", "5"],
        ):
            rc, step_out = _run_capture(step)
            if "06_graph_index.py" in step[3]:
                graph_out = step_out
            if rc != 0:
                return rc
    rc, validate_out = _run_or_capture(
        [sys.executable, "-X", "utf8", str(_script("03_validate_kit.py")),
         "--target", str(kit), "--strict", "--raw-root", str(raw)]
        + (["--enforce-score"] if enforce_score and not thin else [])
    )
    # Issue #90: a fresh draft is always pending personal review; confirmation
    # is a separate human action (`review --confirm`), never an Agent step.
    _write_review_status(kit, REVIEW_PENDING, note="fresh build; pending personal review")

    if thin:
        _mark_thin_draft(kit)
        _mark_thin_draft(kit_base)

    # Issue #130: render & persist human-readable stage conversion summary.
    summary_text = _render_build_summary(
        ingest_out=ingest_out,
        match_out=match_out,
        l2_out=l2_out,
        graph_out=graph_out,
        validate_out=validate_out,
        validate_ok=(rc == 0),
        kit_base=kit_base,
        kit_final=kit,
        l2_dir=l2,
        interview=interview,
    )
    if thin:
        summary_text = THIN_BANNER + "\n\n" + summary_text
    summary_path = kit_base.parent / "build_summary.md"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary_text, encoding="utf-8")
    print(summary_text)
    print("summary:", summary_path)

    # Keep the legacy state names from the ticket: pending_review / reviewed.
    payload = _receipt("build", rc == 0, raw=str(raw), db=str(db), kit=str(kit), l2=str(l2),
                        report=str(report), interview=str(interview) if interview else None,
                        summary=str(summary_path),
                        review_status=REVIEW_PENDING,
                        thin_draft=thin, interview_facts=len(bundle.facts))
    path = _write_receipt("build", payload)
    print("BUILD_OK" if rc == 0 else "BUILD_FAIL")
    if ledger is not None:
        print(f"LEDGER {ledger}")
    print("receipt:", path)
    return rc


def l2_apply(args: argparse.Namespace) -> int:
    script = _script("08_l2_apply.py")
    if not script.is_file():
        print("L2_APPLY_MISSING: scripts/08_l2_apply.py is not in this checkout")
        return 2
    return _run([sys.executable, "-X", "utf8", str(script),
                 "--kit", str(pathlib.Path(args.kit).expanduser()),
                 "--l2", str(pathlib.Path(args.l2).expanduser()),
                 "--out", str(pathlib.Path(args.out).expanduser())])


def retrieval(args: argparse.Namespace) -> int:
    """Build temporal/graph indexes, then run the combined recall query."""
    db = pathlib.Path(args.db).expanduser()
    steps = [
        [sys.executable, "-X", "utf8", str(_script("05_temporal_index.py")), "--db", str(db), "--action", "backfill"],
        [sys.executable, "-X", "utf8", str(_script("06_graph_index.py")), "--db", str(db), "--action", "build", "--rebuild"],
    ]
    for step in steps:
        rc = _run(step)
        if rc != 0:
            return rc
    cmd = [sys.executable, "-X", "utf8", str(_script("07_recall_time_graph.py")), "--db", str(db), "--limit", str(args.limit)]
    if args.as_of:
        cmd += ["--as-of", args.as_of]
    if args.keyword:
        cmd += ["--keyword", args.keyword]
    if args.entity:
        cmd += ["--entity", args.entity]
    if args.hops:
        cmd += ["--hops", str(args.hops)]
    if args.role and args.role != "all":
        cmd += ["--role", args.role]
    return _run(cmd)


def validate(args: argparse.Namespace) -> int:
    kit = pathlib.Path(args.kit).expanduser()
    cmd = [sys.executable, "-X", "utf8", str(_script("03_validate_kit.py")), "--target", str(kit)]
    if args.strict:
        cmd.append("--strict")
    enforce = not getattr(args, "no_enforce_score", False) and getattr(args, "enforce_score", True)
    if enforce:
        cmd.append("--enforce-score")
    if args.no_scorecard:
        cmd.append("--no-scorecard")
    if getattr(args, "raw_root", None):
        cmd += ["--raw-root", str(args.raw_root)]
    return _run(cmd)


def _review_show(kit: pathlib.Path) -> int:
    """Print the six signed hashes so a human can compare them against the files."""
    data = _load_review_sidecar(kit)
    if data is None or str(data.get("status", "")) != REVIEW_CONFIRMED:
        print(f"REVIEW_STATUS: {REVIEW_PENDING} ({kit})")
        return 1
    files = data.get("files")
    if not isinstance(files, dict) or not files:
        print("REVIEW_LEGACY: 老格式回执只记了 status/at/note，没有文件哈希；"
              "请重新 `review --confirm` 签字后再核对。")
        return 1
    print(f"REVIEW_SIGNED: signer={data.get('signer')} at={data.get('at')} kit={data.get('kit')}")
    print(f"hashes_digest={data.get('hashes_digest')}")
    for name in sorted(files):
        print(f"  {name}  {files[name]}")
    return 0


def review(args: argparse.Namespace) -> int:
    """Issue #90: read or flip the personal-review status of a kit."""
    kit = pathlib.Path(args.kit).expanduser()
    if getattr(args, "show", False):
        return _review_show(kit)
    if args.confirm:
        if not kit.is_dir():
            print("REVIEW_FAIL: kit directory missing:", kit)
            return 2
        missing = [name for name in KIT_FILES if _kit_actual_name(kit, name) is None]
        if missing:
            print("REVIEW_FAIL: 缺档案，不能签字:", ", ".join(missing))
            return 2
        signer = args.signer or getpass.getuser()
        path = _write_signed_review(kit, signer, note=args.note or "confirmed by the user")
        sidecar = json.loads(path.read_text(encoding="utf-8"))
        payload = _receipt("review", True, kit=str(kit), review_status=REVIEW_CONFIRMED,
                           signer=signer, sidecar=str(path),
                           hashes_digest=sidecar["hashes_digest"],
                           files=list(sidecar["files"].keys()))
        _write_receipt("review", payload)
        print("REVIEW_CONFIRMED:", kit)
        print("signer:", signer)
        print("hashes_digest:", sidecar["hashes_digest"])
        return 0
    status = _read_review_status(kit)
    print(f"REVIEW_STATUS: {status} ({kit})")
    return 0 if status == REVIEW_CONFIRMED else 1


def _review_integrity(kit: pathlib.Path) -> tuple[bool, str]:
    """Recompute the six file hashes and compare against the signed sidecar.

    Returns (ok, reason). Reasons: REVIEW_LEGACY (old format, re-sign),
    REVIEW_STALE (files drifted or the sidecar was hand-edited).
    """
    data = _load_review_sidecar(kit)
    files = data.get("files") if data else None
    if not isinstance(files, dict) or not files:
        return False, "REVIEW_LEGACY"
    current, _ = _kit_file_hashes(kit)
    stale: list[tuple[str, str, str]] = []
    for name, old in files.items():
        new = current.get(name)
        if new is None:
            stale.append((name, str(old), "<missing>"))
        elif new != old:
            stale.append((name, str(old), new))
    digest_ok = data.get("hashes_digest") == _hash_digest(files)
    if stale or not digest_ok:
        return False, "REVIEW_STALE"
    return True, ""


def verify(args: argparse.Namespace) -> int:
    kit = pathlib.Path(args.kit).expanduser()
    # A raw-only thin draft is not deliverable; block downstream use until a
    # real interview baseline has been built in.
    if _kit_is_thin(kit):
        print("VERIFY_BLOCKED_THIN")
        print("THIN_DRAFT: 这是 --allow-thin 薄稿（非成品，不可交付）；"
              "补完访谈 A 级基准并重新 build 后再校验。")
        return 1
    # Issue #90: structural validity is not personal sign-off. Block downstream
    # use until a human confirms the kit; the message says exactly what to run.
    blocker = review_block_reason(kit)
    if blocker:
        print("VERIFY_BLOCKED_REVIEW")
        print(blocker)
        return 1
    # Batch-2 trust: a reviewed sidecar without file hashes is the old format;
    # it cannot prove the kit is unchanged, so it is treated as not passed.
    data = _load_review_sidecar(kit)
    files = data.get("files") if data else None
    if not isinstance(files, dict) or not files:
        print("REVIEW_LEGACY: 老格式 review.json 只记了 status/at/note，没有六份档案的哈希，"
              "不能自证签字后未被改动；请重新 `python -X utf8 scripts/xh.py review --confirm "
              f"--kit {kit}` 签字。")
        return 1
    ok, reason = _review_integrity(kit)
    if not ok and reason == "REVIEW_STALE":
        current, _ = _kit_file_hashes(kit)
        print("REVIEW_STALE: 档案与签字回执不一致；下列文件在签字后被改动（旧/新哈希前 12 位）：")
        for name, old in files.items():
            new = current.get(name, "<missing>")
            if new != old:
                print(f"  - {name}: {str(old)[:12]}… → {str(new)[:12]}…")
        digest_ok = data.get("hashes_digest") == _hash_digest(files)
        if not digest_ok:
            print("  - review.json 的 hashes_digest 与 files 不一致（回执可能被手改）")
        return 1
    # Deleted-file drift is already reported as REVIEW_STALE above; this guard
    # stays for the case where the sidecar lists files that the alias table no
    # longer resolves.
    missing = [name for name in KIT_FILES if _kit_actual_name(kit, name) is None]
    if missing:
        print("VERIFY_FAIL")
        print("MISSING:", ", ".join(missing))
        return 1
    enforce = not getattr(args, "no_enforce_score", False) and getattr(args, "enforce_score", True)
    return validate(argparse.Namespace(
        kit=str(kit), strict=bool(args.strict),
        enforce_score=enforce,
        no_scorecard=bool(getattr(args, "no_scorecard", False))))


def blind(args: argparse.Namespace) -> int:
    """Issue #98: build the S7 three-question blind package (read-only six files)."""
    kit = pathlib.Path(args.kit).expanduser()
    blocker = review_block_reason(kit)
    if blocker:
        print("BLIND_BLOCKED_REVIEW")
        print(blocker)
        return 1
    cmd = [sys.executable, "-X", "utf8", str(_script("blind_test.py")),
           "--kit", str(kit), "--out", str(pathlib.Path(args.out).expanduser())]
    if args.score:
        cmd += ["--score", str(pathlib.Path(args.score).expanduser())]
    return _run(cmd)


def backfill(args: argparse.Namespace) -> int:
    script = _script("05_deep_backfill.py")
    if not script.is_file():
        print("BACKFILL_MISSING: scripts/05_deep_backfill.py is not in this checkout")
        return 2
    cmd = [sys.executable, "-X", "utf8", str(script)]
    for flag in ["profiles", "first_pass", "db", "out"]:
        value = getattr(args, flag.replace("-", "_"), None)
        if value:
            cmd += ["--" + flag.replace("_", "-"), str(value)]
    if args.apply_signed:
        cmd.append("--apply-signed")
    if args.confirm:
        cmd.append("--confirm")
    if args.broad:
        cmd.append("--broad")
    if getattr(args, "init_signing_key", False):
        cmd.append("--init-signing-key")
    return _run(cmd)


def package(args: argparse.Namespace) -> int:
    out = pathlib.Path(args.out).expanduser()
    if _kit_is_thin(WORK / "kit"):
        print("PACKAGE_THIN_DRAFT_REFUSED: work/kit 是 --allow-thin 薄稿（非成品，不可交付），拒绝打包。")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    excluded_dirs = {".git", "work", ".pytest_cache", "__pycache__", "dist"}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in ROOT.rglob("*"):
            rel = path.relative_to(ROOT)
            if any(part in excluded_dirs for part in rel.parts):
                continue
            if path.is_file():
                zf.write(path, str(rel))
    print("PACKAGE_OK", out)
    print("bytes", out.stat().st_size)
    return 0


def coverage(args: argparse.Namespace) -> int:
    cmd = [
        sys.executable, "-X", "utf8", str(_script("09_export_coverage.py")),
        "--raw", str(args.raw), "--expected", str(args.expected),
    ]
    if args.manifest:
        cmd += ["--list", str(args.manifest)]
    return _run(cmd)


def _dir_file_count(folder: pathlib.Path) -> tuple[pathlib.Path | None, int]:
    if not folder.is_dir():
        return None, 0
    return folder, len([p for p in folder.iterdir() if p.is_file()])


def status(args: argparse.Namespace) -> int:
    print("root:", ROOT)
    print("python:", sys.version.split()[0])
    for name in ["raw", "interview", "kit", "reports", "evidence"]:
        folder = WORK / name
        count = len([p for p in folder.iterdir() if p.is_file()]) if folder.is_dir() else 0
        print(f"{name}: {folder} ({count} files)")

    # Issue #99: optional custom dataset views. Without these flags the default
    # work/ layout above is unchanged; each flag points status at a separate
    # raw dir / kit dir / db / report so multiple datasets stay distinguishable.
    raw_dir = getattr(args, "raw", None)
    if raw_dir:
        folder, count = _dir_file_count(pathlib.Path(raw_dir).expanduser())
        if folder is None:
            print(f"raw-custom: {raw_dir} (missing)")
        else:
            print(f"raw-custom: {folder} ({count} files)")

    kit_dir = getattr(args, "kit", None)
    if kit_dir:
        folder, count = _dir_file_count(pathlib.Path(kit_dir).expanduser())
        if folder is None:
            print(f"kit-custom: {kit_dir} (missing)")
        else:
            md_count = len([p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".md"])
            print(f"kit-custom: {folder} ({count} files, {md_count} markdown)")

    db_path = getattr(args, "db", None)
    if db_path:
        db = pathlib.Path(db_path).expanduser()
        if not db.is_file():
            print(f"db: {db} (missing)")
        else:
            try:
                con = sqlite3.connect(str(db))
                records = con.execute("SELECT count(*) FROM records").fetchone()[0]
                con.close()
                print(f"db: {db} ({records} records, {db.stat().st_size} bytes)")
            except sqlite3.Error as exc:
                print(f"db: {db} (unreadable: {exc})")

    report_path = getattr(args, "report", None)
    if report_path:
        report = pathlib.Path(report_path).expanduser()
        if not report.is_file():
            print(f"report: {report} (missing)")
        else:
            lines = len(report.read_text(encoding="utf-8", errors="replace").splitlines())
            print(f"report: {report} ({lines} lines, {report.stat().st_size} bytes)")

    print("scripts:", ", ".join(p.name for p in (ROOT / "scripts").glob("*.py")))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="XH-Dossier one-entry CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="check Python/scripts/templates/work")
    p.add_argument("--root", default=None, help="仓库根目录（默认脚本所在仓库根目录，与 00_doctor.py --root 口径一致）")
    p.set_defaults(func=doctor)

    p = sub.add_parser("env-check", help="回流环境就绪度检查（非交互：扩展/权限/导出目录/原件/访谈/Python+FTS5）")
    p.add_argument("--root", default=None, help="仓库根目录（默认脚本所在仓库根目录）")
    p.add_argument("--browser", choices=["edge", "chrome"], default="edge")
    p.add_argument("--download-dir", default=None, help="覆盖待检查的导出目录")
    p.set_defaults(func=env_check)

    p = sub.add_parser("retro", help="项目复盘：从 build 回执生成候选门禁骨架（判断文字留空给本人）")
    p.add_argument("--root", default=None, help="仓库根目录（默认脚本所在仓库根目录）")
    p.add_argument("--from-run", default=None, help="build 回执 JSON（默认 work/xh-build.json）")
    p.add_argument("--notes", default=None, help="本人手写备注 markdown（可空；原样收录，不改写）")
    p.add_argument("--topic", required=True, help="本次复盘主题（用于门禁文件名与 INDEX 登记）")
    p.set_defaults(func=retro)

    p = sub.add_parser("init", help="create work dirs and copy the 6 templates")
    p.set_defaults(func=init)

    p = sub.add_parser("export-setup", help="open official ScriptCat/AfterChat install pages (consent gate)")
    p.add_argument("--browser", choices=["edge", "chrome", "site"], default="edge")
    p.add_argument("--yes", action="store_true", help="confirm consent non-interactively")
    p.add_argument("--download-release", action="store_true", help="download ScriptCat official release instead of opening store")
    p.add_argument("--no-afterchat", action="store_true", help="only open the engine page")
    p.set_defaults(func=export_setup)

    p = sub.add_parser("demo", help="run the no-third-party sample pipeline")
    p.set_defaults(func=demo)

    p = sub.add_parser("ingest", help="raw -> SQLite FTS5")
    p.add_argument("--raw", default=str(WORK / "raw"))
    p.add_argument("--db", default=str(WORK / "unified_index.db"))
    p.add_argument("--query", default="记错")
    p.set_defaults(func=ingest)

    p = sub.add_parser("match", help="SQLite -> four-way candidates")
    p.add_argument("--db", default=str(WORK / "unified_index.db"))
    p.add_argument("--out", default=str(WORK / "backfill_candidates.md"))
    p.add_argument("--keywords", nargs="*", default=None)
    p.set_defaults(func=match)

    p = sub.add_parser("validate", help="validate a 6-file kit")
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--strict", action="store_true")
    p.add_argument("--enforce-score", dest="enforce_score", action="store_true", default=True,
                   help="评分卡默认强制：未达阈值即失败；调试用 --no-enforce-score 关闭")
    p.add_argument("--no-enforce-score", dest="enforce_score", action="store_false",
                   help="关闭评分卡强制（仅调试用，不推荐）")
    p.add_argument("--no-scorecard", action="store_true", help="skip the scorecard")
    p.add_argument("--raw-root", default=None,
                   help="raw export dir for A-level quote cross-check (default: auto-detect beside kit)")
    p.set_defaults(func=validate)

    p = sub.add_parser("verify", help="check 6 files exist, review status, and validate")
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--strict", action="store_true")
    p.add_argument("--no-enforce-score", dest="no_enforce_score", action="store_true",
                   help="关闭评分卡强制（仅调试用，不推荐）")
    p.set_defaults(func=verify)

    p = sub.add_parser("review", help="read or set the personal-review status of a kit")
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--confirm", action="store_true", help="mark the kit as personally confirmed")
    p.add_argument("--signer", default=None,
                   help="签字人标识；缺省取当前系统用户名（不存密钥）")
    p.add_argument("--show", action="store_true", help="print the six signed file hashes")
    p.add_argument("--note", default=None, help="optional confirmation note")
    p.set_defaults(func=review)

    p = sub.add_parser("bootstrap", help="build six profile drafts from a real chat index")
    p.add_argument("--db", default=str(WORK / "unified_index.db"))
    p.add_argument("--out", default=str(WORK / "kit"))
    p.add_argument("--interview", "--answers", dest="interview", default=None,
                   help="访谈目录（answers.md + stage-N.md；兼容 round-N.md）或单个 answers.md")
    p.set_defaults(func=bootstrap)

    p = sub.add_parser("build", help="one-command: raw -> index -> 6 drafts -> L2 proposal -> validate")
    p.add_argument("--raw", default=str(WORK / "raw"))
    p.add_argument("--db", default=str(WORK / "unified_index.db"))
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--l2", default=str(WORK / "layer2"))
    p.add_argument("--report", default=str(WORK / "backfill_candidates.md"))
    p.add_argument("--query", default="项目", help="keyword used for the final FTS recall step")
    p.add_argument("--keywords", nargs="*", default=None,
                   help="first-reflow exact keywords; derive them from the interview, not the fixed defaults")
    p.add_argument("--interview", "--answers", dest="interview", default=None,
                   help="访谈目录（answers.md + stage-N.md；兼容 round-N.md）或单个 answers.md；"
                        "访谈答案作为 A 级基准入稿，raw 回填只作补证；不传时自动探测 work/interview")
    p.add_argument("--no-interview", action="store_true",
                   help="显式关闭访谈自动探测（只做 raw 初稿）")
    p.add_argument("--allow-thin", action="store_true", dest="allow_thin",
                   help="允许只有 raw 的薄稿：6 份文件与 build_summary 都会打“非成品，不可交付”标记，"
                        "下游 verify/package 会拦截；默认不开")
    p.add_argument("--skip-retrieval", action="store_true", help="skip the temporal/graph/FTS index step")
    p.add_argument("--apply-unsigned", dest="apply_unsigned", action="store_true", default=True,
                   help="apply L2 candidates as a pending zone in kit_next (default)")
    p.add_argument("--no-l2-apply", dest="apply_unsigned", action="store_false",
                   help="keep the first-pass kit unchanged")
    p.add_argument("--kit-next", default=None,
                   help="output of the unsigned layer-2 pending zone (default: <kit parent>/kit_next)")
    p.add_argument("--enforce-score", dest="enforce_score", action="store_true", default=True,
                   help="评分卡默认强制：未达阈值即失败；调试用 --no-enforce-score 关闭")
    p.add_argument("--no-enforce-score", dest="enforce_score", action="store_false",
                   help="关闭评分卡强制（仅调试用，不推荐）")
    p.add_argument("--ledger", default=None,
                   help="append one JSONL row per step to this pipeline ledger (issue #145)")
    p.set_defaults(func=build)

    p = sub.add_parser("l2-apply", help="apply L2 candidates as an unsigned pending zone")
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--l2", default=str(WORK / "layer2"))
    p.add_argument("--out", default=str(WORK / "kit_next"))
    p.set_defaults(func=l2_apply)

    p = sub.add_parser("retrieval", help="build temporal/graph indexes and run recall")
    p.add_argument("--db", default=str(WORK / "unified_index.db"))
    p.add_argument("--as-of", default=None)
    p.add_argument("--keyword", default=None)
    p.add_argument("--entity", default=None)
    p.add_argument("--hops", type=int, default=None, choices=[1, 2])
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--role", choices=["user", "assistant", "all"], default="all",
                   help="Filter keyword recall by role; default lists user first (#95).")
    p.set_defaults(func=retrieval)

    p = sub.add_parser("blind", help="S7 three-question blind-test package (issue #98)")
    p.add_argument("--kit", default=str(WORK / "kit"))
    p.add_argument("--out", default=str(WORK / "blind"))
    p.add_argument("--score", default=None, help="filled answer sheet to score")
    p.set_defaults(func=blind)

    p = sub.add_parser("backfill", help="run layer-2 deep backfill (if 05 exists)")
    p.add_argument("--profiles", default=None)
    p.add_argument("--first-pass", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--apply-signed", action="store_true")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--broad", action="store_true", help="also propose durable records not cited by the kit")
    p.add_argument("--init-signing-key", action="store_true",
                   help="create the per-user signing key once; required before signing")
    p.set_defaults(func=backfill)

    p = sub.add_parser("package", help="build a release zip without .git/work")
    p.add_argument("--out", default=str(ROOT / "dist" / "xh-dossier.zip"))
    p.set_defaults(func=package)

    p = sub.add_parser("coverage", help="reconcile raw export count against session list count (#93)")
    p.add_argument("--raw", default=str(WORK / "raw"))
    p.add_argument("--expected", type=int, required=True,
                   help="平台会话列表页看到的会话总数（不是导出文件数；一个会话可能导出多个文件）")
    p.add_argument("--list", dest="manifest", default=None, metavar="TITLES.txt",
                   help="可选：每行一个会话标题的清单；示例 `xh.py coverage --expected 938 --list titles.txt`")
    p.set_defaults(func=coverage)

    p = sub.add_parser("status", help="show work dirs and scripts; optional custom dataset views (#99)")
    p.add_argument("--raw", default=None, type=pathlib.Path, help="custom raw export dir to count")
    p.add_argument("--kit", default=None, type=pathlib.Path, help="custom kit dir to count")
    p.add_argument("--db", default=None, type=pathlib.Path, help="custom SQLite index to count records")
    p.add_argument("--report", default=None, type=pathlib.Path, help="custom report file to count lines")
    p.set_defaults(func=status)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
