"""
test_pipeline.py — Integration tests for Code Raptor.

Tests the individual components and the full pipeline with a
test fixture repository.
"""

import os
import sys

# Ensure project root is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from dsl.patch_ir import PatchIR
from dsl.validators import validate_patch_ir
from agents.scout import scout
from agents.critic import critique
from registry.lineage_store import LineageStore, LineageRecord
from selection.pareto_front import pareto_front


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixture")


# ── PatchIR tests ────────────────────────────────────────────────────


class TestPatchIR:
    def test_create_and_serialize(self):
        patch = PatchIR(
            target_files=["auth.py"],
            patch_text="--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-pass\n+return True\n",
            strategy="fix_in_place",
            description="fix auth",
            confidence=0.8,
        )
        d = patch.to_dict()
        assert d["strategy"] == "fix_in_place"
        assert d["confidence"] == 0.8
        assert "id" in d

    def test_roundtrip(self):
        patch = PatchIR(
            target_files=["x.py"],
            patch_text="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n",
            strategy="fix_in_place",
        )
        d = patch.to_dict()
        restored = PatchIR.from_dict(d)
        assert restored.target_files == patch.target_files
        assert restored.id == patch.id

    def test_frozen(self):
        patch = PatchIR(target_files=["a.py"], patch_text="diff")
        with pytest.raises(AttributeError):
            patch.strategy = "changed"  # noqa: should raise


# ── Validator tests ──────────────────────────────────────────────────


class TestValidators:
    def test_valid_patch(self):
        patch = PatchIR(
            target_files=["auth.py"],
            patch_text="--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-old\n+new\n",
            strategy="fix_in_place",
            confidence=0.5,
        )
        valid, errors = validate_patch_ir(patch)
        assert valid, errors

    def test_empty_patch(self):
        patch = PatchIR(target_files=["a.py"], patch_text="", strategy="fix")
        valid, errors = validate_patch_ir(patch)
        assert not valid
        assert any("empty" in e for e in errors)

    def test_no_target(self):
        patch = PatchIR(
            patch_text="--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n", strategy="fix"
        )
        valid, errors = validate_patch_ir(patch)
        assert not valid

    def test_bad_confidence(self):
        patch = PatchIR(
            target_files=["a.py"],
            patch_text="--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-a\n+b\n",
            strategy="fix",
            confidence=1.5,
        )
        valid, errors = validate_patch_ir(patch)
        assert not valid


# ── Scout tests ──────────────────────────────────────────────────────


class TestScout:
    def test_finds_auth(self):
        results = scout(FIXTURE_DIR, "authenticate user login")
        assert len(results) > 0
        paths = [r.path for r in results]
        assert any("auth.py" in p for p in paths)

    def test_extracts_symbols(self):
        results = scout(FIXTURE_DIR, "authenticate")
        auth_results = [
            r for r in results if "auth.py" in r.path and "test" not in r.path
        ]
        assert auth_results
        assert "authenticate" in auth_results[0].symbols


# ── Critic tests ─────────────────────────────────────────────────────


class TestCritic:
    def test_accepts_good_patch(self):
        patch = PatchIR(
            target_files=["auth.py"],
            patch_text="--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-pass\n+return True\n",
            strategy="fix",
        )
        result = critique(patch)
        assert result.accepted

    def test_rejects_dangerous_call(self):
        patch = PatchIR(
            target_files=["auth.py"],
            patch_text="--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-pass\n+eval(user_input)\n",
            strategy="fix",
        )
        result = critique(patch)
        assert not result.accepted

    def test_rejects_empty(self):
        patch = PatchIR(target_files=["a.py"], patch_text="")
        result = critique(patch)
        assert not result.accepted

    def test_rejects_test_deletion(self):
        patch = PatchIR(
            target_files=["test_auth.py"],
            patch_text="--- a/t.py\n+++ b/t.py\n@@ -1 +1 @@\n-def test_login():\n+# removed\n",
            strategy="fix",
        )
        result = critique(patch)
        assert not result.accepted


# ── Lineage tests ────────────────────────────────────────────────────


class TestLineage:
    def test_record_and_retrieve(self):
        store = LineageStore()
        store.record_lineage("patch-1", parent_ids=["parent-a"], notes="initial")
        store.record_promotion("patch-1", "evaluated")
        rec = store.get_record("patch-1")
        assert rec is not None
        assert rec.parent_ids == ["parent-a"]
        assert "evaluated" in rec.promotions


# ── Pareto tests ─────────────────────────────────────────────────────


class TestPareto:
    def test_simple_front(self):
        candidates = [
            ("a", {"score": 0.9, "size": 0.1}),
            ("b", {"score": 0.5, "size": 0.5}),
            ("c", {"score": 0.8, "size": 0.2}),
        ]
        front = pareto_front(candidates, ["score", "size"], maximize=[True, False])
        assert "a" in front  # dominates c on both dimensions


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
