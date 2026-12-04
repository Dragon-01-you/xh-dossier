#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch-2 trust: hash-based sign-off that actually goes stale.

`review --confirm` records the six archive sha256 hashes (no HMAC key).
`verify --strict` recomputes them: a drifted file -> REVIEW_STALE (non-zero),
an old status-only sidecar -> REVIEW_LEGACY (re-sign required), a restored
file passes again.
"""

import argparse
import importlib
import io
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

XH = importlib.import_module("xh")


def _kit_with_files(tmp_path: pathlib.Path, content: str = "v1") -> pathlib.Path:
    kit = tmp_path / "kit"
    kit.mkdir()
    for name in XH.KIT_FILES:
        (kit / name).write_text(content + "｜" + name, encoding="utf-8")
    return kit


def _sign(kit: pathlib.Path, signer: str = "tester") -> None:
    rc = XH.review(argparse.Namespace(
        kit=str(kit), confirm=True, note="batch-2 test", signer=signer, show=False))
    assert rc == 0


def _run_verify(kit: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, str]:
    captured: dict[str, object] = {}

    def fake_validate(ns: argparse.Namespace) -> int:
        captured["ns"] = ns
        return 0

    monkeypatch.setattr(XH, "validate", fake_validate)
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        rc = XH.verify(argparse.Namespace(kit=str(kit), strict=True))
    finally:
        sys.stdout = old_stdout
    return rc, buf.getvalue()


def test_sign_then_verify_passes(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 0, out


def test_tampered_file_is_review_stale(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    target = kit / "01-身份与当前主线.md"
    target.write_text(target.read_text(encoding="utf-8") + "x", encoding="utf-8")

    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 1
    assert "REVIEW_STALE" in out
    assert "01-身份与当前主线.md" in out


def test_restored_file_passes_again(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    target = kit / "01-身份与当前主线.md"
    original = target.read_text(encoding="utf-8")
    target.write_text(original + "x", encoding="utf-8")
    rc, _ = _run_verify(kit, monkeypatch)
    assert rc == 1
    # Restore the exact signed bytes; verify must pass again.
    target.write_text(original, encoding="utf-8")
    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 0, out


def test_legacy_sidecar_is_review_legacy(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    sidecar = kit / XH.REVIEW_STATUS_REL
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    # Old format: status/at/note only, no file hashes.
    sidecar.write_text(json.dumps(
        {"status": "reviewed", "at": "2026-11-01T00:00:00+08:00", "note": "legacy"},
        ensure_ascii=False), encoding="utf-8")

    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 1
    assert "REVIEW_LEGACY" in out
    assert "review --confirm" in out


def test_hand_edited_sidecar_digest_is_stale(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    sidecar = kit / XH.REVIEW_STATUS_REL
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    # Flip one hash character in the recorded files without touching the archives.
    name = "02-核心判断准则.md"
    old = data["files"][name]
    data["files"][name] = ("0" if old[0] != "0" else "1") + old[1:]
    sidecar.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 1
    assert "REVIEW_STALE" in out


def test_missing_file_after_sign_is_stale(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    (kit / "04-正反例避坑账.md").unlink()
    rc, out = _run_verify(kit, monkeypatch)
    assert rc == 1
    assert "REVIEW_STALE" in out
    assert "04-正反例避坑账.md" in out


def test_review_show_lists_six_hashes(tmp_path: pathlib.Path) -> None:
    kit = _kit_with_files(tmp_path)
    _sign(kit)
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        rc = XH.review(argparse.Namespace(
            kit=str(kit), confirm=False, note=None, signer=None, show=True))
    finally:
        sys.stdout = old_stdout
    assert rc == 0
    out = buf.getvalue()
    for name in XH.KIT_FILES:
        assert name in out
    assert "hashes_digest=" in out


def test_review_show_on_legacy_sidecar_asks_to_resign(tmp_path: pathlib.Path) -> None:
    kit = _kit_with_files(tmp_path)
    sidecar = kit / XH.REVIEW_STATUS_REL
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps(
        {"status": "reviewed", "at": "2026-11-01T00:00:00+08:00", "note": "legacy"},
        ensure_ascii=False), encoding="utf-8")
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        rc = XH.review(argparse.Namespace(
            kit=str(kit), confirm=False, note=None, signer=None, show=True))
    finally:
        sys.stdout = old_stdout
    assert rc == 1
    assert "REVIEW_LEGACY" in buf.getvalue()
