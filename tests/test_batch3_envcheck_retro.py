# -*- coding: utf-8 -*-
"""Batch 3 (2026-12-04): env-check readiness scan + retro gate candidates.

Covers:
- `xh.py env-check` prints [OK]/[GAP] with evidence, next step and owner;
  missing extension + unwritable export dir -> ENVCHECK_GAP, exit 1;
  all-ready simulation -> ENVCHECK_OK, exit 0. Never interactive.
- `xh.py retro` writes a four-section candidate skeleton; judgment paragraphs
  stay `<!-- 芯火本人填写 -->` placeholders; INDEX.md gets a row; re-running
  the same topic refuses to overwrite.
- `doctor`-side helper `gates_pending` counts 未落地 rows, returns None when
  INDEX.md is absent (no crash).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from importlib import import_module

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

xh = import_module("xh")
envmod = xh.envmod


def _ns(**kw: object) -> argparse.Namespace:
    base: dict[str, object] = {
        "root": None, "browser": "edge", "download_dir": None,
        "from_run": None, "notes": None, "topic": None,
    }
    base.update(kw)
    return argparse.Namespace(**base)


def _seed_work_dirs(root: pathlib.Path, raw: int = 0, interview: int = 0) -> None:
    raw_dir = root / "work" / "raw"
    iv_dir = root / "work" / "interview"
    raw_dir.mkdir(parents=True, exist_ok=True)
    iv_dir.mkdir(parents=True, exist_ok=True)
    for i in range(raw):
        (raw_dir / f"raw-{i}.md").write_text("原件", encoding="utf-8")
    for i in range(interview):
        (iv_dir / f"stage-{i}.md").write_text("访谈", encoding="utf-8")


def test_env_check_gaps_without_extension_and_unwritable_dir(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed_work_dirs(tmp_path)
    monkeypatch.setattr(envmod, "detect_managers", lambda browser: [])
    monkeypatch.setattr(envmod, "detect_afterchat", lambda browser: {"found": False, "hits": []})
    monkeypatch.setattr(envmod, "profile_dirs", lambda browser: [])
    monkeypatch.setattr(
        envmod, "download_settings",
        lambda browser, override=None: {"directory": str(tmp_path / "dl"),
                                        "prompt_for_download": False, "source": "test"},
    )
    monkeypatch.setattr(envmod, "writable_directory", lambda p: (False, "不可写：拒绝访问"))

    rc = xh.env_check(_ns(root=tmp_path))
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "ENVCHECK_GAP n=6" in out
    # Every GAP item carries evidence, next step and an owner label.
    assert out.count("[GAP]") == 6
    assert "下一步：" in out
    assert "归属：必须本人点一下" in out
    # Python/FTS5 is the only OK item in this scenario.
    assert "[OK] Python / SQLite FTS5" in out
    # No browser launch / input prompt leaked into the non-interactive path.
    assert "是否现在打开" not in out


def test_env_check_all_ready_simulation(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed_work_dirs(tmp_path, raw=2, interview=1)
    prof = tmp_path / "prof"
    prof.mkdir()
    (prof / "Preferences").write_text(
        json.dumps({"extensions": {"ui": {"developer_mode": True}}}), encoding="utf-8")
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()

    monkeypatch.setattr(
        envmod, "detect_managers",
        lambda browser: [{"name": "scriptcat", "profile": "Default",
                          "id": "liilgpjgabokdklappibcjfablkpcekh"}],
    )
    monkeypatch.setattr(
        envmod, "detect_afterchat",
        lambda browser: {"found": True, "hits": ["Default/scriptcat/x.ldb"]},
    )
    monkeypatch.setattr(envmod, "profile_dirs", lambda browser: [prof])
    monkeypatch.setattr(
        envmod, "download_settings",
        lambda browser, override=None: {"directory": str(dl_dir),
                                        "prompt_for_download": False, "source": "test"},
    )
    monkeypatch.setattr(envmod, "writable_directory", lambda p: (True, "可写"))

    rc = xh.env_check(_ns(root=tmp_path))
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "ENVCHECK_OK" in out
    assert "[GAP]" not in out


def _write_receipt(root: pathlib.Path, payload: dict[str, object]) -> pathlib.Path:
    work = root / "work"
    work.mkdir(parents=True, exist_ok=True)
    receipt = work / "xh-build.json"
    receipt.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


def test_retro_writes_skeleton_registers_index_and_refuses_overwrite(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = _write_receipt(tmp_path, {
        "ok": False,
        "at": "2026-12-04T20:00:00+08:00",
        "raw": "work/raw",
        "db": "work/unified_index.db",
        "kit": "work/kit",
        "review_status": "pending_review",
    })
    notes = tmp_path / "notes.md"
    notes.write_text("这次导出漏了两个会话；我怀疑是分页没翻到底。\n", encoding="utf-8")

    rc = xh.retro(_ns(root=tmp_path, from_run=str(receipt), notes=str(notes),
                      topic="导出丢记录"))
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "RETRO_OK" in out

    gates_dir = tmp_path / "docs" / "gates"
    files = list(gates_dir.glob("*.md"))
    files = [f for f in files if f.name != "INDEX.md"]
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")

    # Fixed four-section skeleton.
    for heading in ("## 这次错在哪", "## 该加什么检查", "## 怎么验证", "## 状态"):
        assert heading in body
    # Judgment paragraphs are placeholders; the machine does not draft verdicts.
    assert body.count("<!-- 芯火本人填写") == 3
    # Mechanically extracted receipt facts are quoted, marked machine-extracted.
    assert "ok=false" in body
    assert "机器提取，待本人判断" in body
    # Personal notes are carried through verbatim, not rewritten.
    assert "这次导出漏了两个会话；我怀疑是分页没翻到底。" in body
    # Default status stays pending.
    assert "候选·未落地" in body

    index = (gates_dir / "INDEX.md").read_text(encoding="utf-8")
    assert "| 日期 | 主题 | 状态 | 文件 |" in index
    assert "导出丢记录" in index
    assert files[0].name in index

    # Re-run the same topic: refuse to overwrite, keep the original body.
    before = hashlib.sha256(files[0].read_bytes()).hexdigest()
    rc2 = xh.retro(_ns(root=tmp_path, from_run=str(receipt), notes=str(notes),
                       topic="导出丢记录"))
    out2 = capsys.readouterr().out
    assert rc2 == 0
    assert "RETRO_SKIP_EXISTS" in out2
    after = hashlib.sha256(files[0].read_bytes()).hexdigest()
    assert before == after


def test_retro_missing_receipt_still_emits_skeleton(tmp_path: pathlib.Path) -> None:
    rc = xh.retro(_ns(root=tmp_path, topic="空回执场景"))
    assert rc == 0
    gates_dir = tmp_path / "docs" / "gates"
    files = [f for f in gates_dir.glob("*.md") if f.name != "INDEX.md"]
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")
    assert "回执文件未找到" in body
    assert "<!-- 芯火本人填写" in body


def test_gates_pending_counts_unlanded_rows(tmp_path: pathlib.Path) -> None:
    # No INDEX.md -> None, not an error.
    assert xh.gates_pending(tmp_path) is None

    gates_dir = tmp_path / "docs" / "gates"
    gates_dir.mkdir(parents=True)
    index = gates_dir / "INDEX.md"
    index.write_text(
        "| 日期 | 主题 | 状态 | 文件 |\n"
        "|---|---|---|---|\n"
        "| 2026-12-03 | 旧主题 | 候选·未落地 | 2026-12-03-old.md |\n"
        "| 2026-12-04 | 新主题 | 候选·未落地 | 2026-12-04-new.md |\n"
        "| 2026-12-04 | 已落地主题 | 已落地 | 2026-12-04-done.md |\n",
        encoding="utf-8",
    )
    assert xh.gates_pending(tmp_path) == 2
