#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Issue #90: review_status pending -> confirmed gate; verify blocks until a
human confirms. The Agent cannot self-confirm through the build path.
"""

import argparse
import importlib
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

XH = importlib.import_module("xh")


def test_missing_sidecar_counts_as_pending_and_blocks(tmp_path: pathlib.Path) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    assert XH._read_review_status(kit) == XH.REVIEW_PENDING
    blocker = XH.review_block_reason(kit)
    assert blocker is not None
    assert "pending_review" in blocker
    assert "review --confirm" in blocker


def test_corrupt_sidecar_falls_back_to_pending(tmp_path: pathlib.Path) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    sidecar = kit / XH.REVIEW_STATUS_REL
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text("{not json", encoding="utf-8")
    assert XH._read_review_status(kit) == XH.REVIEW_PENDING
    assert XH.review_block_reason(kit) is not None


def test_confirm_flips_status_and_opens_the_gate(tmp_path: pathlib.Path) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    for name in XH.KIT_FILES:
        (kit / name).write_text("", encoding="utf-8")
    rc = XH.review(argparse.Namespace(
        kit=str(kit), confirm=True, note="本人复核通过", signer=None, show=False))
    assert rc == 0
    assert XH._read_review_status(kit) == XH.REVIEW_CONFIRMED
    assert XH.review_block_reason(kit) is None
    sidecar = (kit / XH.REVIEW_STATUS_REL).read_text(encoding="utf-8")
    assert "reviewed" in sidecar
    # Batch-2: the signed sidecar records the six file hashes and one digest.
    data = json.loads(sidecar)
    assert set(data["files"]) == set(XH.KIT_FILES)
    assert data["hashes_digest"]
    assert data["signer"]


def test_review_read_only_reports_pending_without_writing(tmp_path: pathlib.Path) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    rc = XH.review(argparse.Namespace(kit=str(kit), confirm=False, note=None))
    assert rc == 1  # pending exits non-zero for the read-only status check
    assert not (kit / XH.REVIEW_STATUS_REL).exists()


def test_verify_passes_scorecard_flags_after_confirm(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    kit = tmp_path / "kit"
    kit.mkdir()
    for name in XH.KIT_FILES:
        (kit / name).write_text("", encoding="utf-8")
    # Batch-2: a valid gate opener is a signed sidecar with file hashes; a
    # legacy status-only sidecar must be rejected as REVIEW_LEGACY.
    XH._write_signed_review(kit, "tester", "confirm")
    captured: dict[str, object] = {}

    def fake_validate(ns: argparse.Namespace) -> int:
        captured["ns"] = ns
        return 0

    monkeypatch.setattr(XH, "validate", fake_validate)
    rc = XH.verify(argparse.Namespace(
        kit=str(kit), strict=True, enforce_score=True, no_scorecard=False))
    assert rc == 0
    ns = captured["ns"]
    assert getattr(ns, "enforce_score", False) is True
    assert getattr(ns, "no_scorecard", False) is False


def test_build_sidecar_starts_pending(tmp_path: pathlib.Path) -> None:
    kit = tmp_path / "kit"
    XH._write_review_status(kit, XH.REVIEW_PENDING, note="fresh build; pending personal review")
    assert XH._read_review_status(kit) == XH.REVIEW_PENDING
    # Re-confirming later must be a separate, explicit action.
    XH._write_review_status(kit, XH.REVIEW_CONFIRMED)
    assert XH._read_review_status(kit) == XH.REVIEW_CONFIRMED
