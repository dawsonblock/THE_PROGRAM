"""
stages.py — Verification Stages

Rebuilt from code-intel-platform's 3-line stubs with real logic from
autocoder_full/evaluator/pipeline.py. Each stage runs an actual tool
and returns structured results.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from core.config import PlatformConfig


@dataclass
class StageResult:
    """Result of a single verification stage."""

    stage: str
    passed: bool
    duration_ms: int
    details: Dict[str, Any]


def run_build_stage(repo_path: str) -> StageResult:
    """Syntax/compile check using Python's compileall.

    Adapted from autocoder_full/evaluator/pipeline.py Stage 1.
    """
    start = time.time()
    try:
        result = subprocess.run(
            ["python", "-m", "compileall", "-q", "-f", "-j", "0", "."],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=PlatformConfig.BUILD_TIMEOUT,
        )
        passed = result.returncode == 0
        details = {"stdout": result.stdout[:500], "stderr": result.stderr[:500]}
    except subprocess.TimeoutExpired:
        passed = False
        details = {"error": "build timeout"}
    except Exception as e:
        passed = False
        details = {"error": str(e)}

    duration_ms = int((time.time() - start) * 1000)
    return StageResult(
        stage="build", passed=passed, duration_ms=duration_ms, details=details
    )


def run_test_stage(repo_path: str) -> StageResult:
    """Run test suite if detected.

    Adapted from autocoder_full/evaluator/pipeline.py Stage 2.
    """
    start = time.time()

    # Detect test files
    has_tests = False
    for root, _, files in os.walk(repo_path):
        for fname in files:
            if (fname.startswith("test_") and fname.endswith(".py")) or fname.endswith(
                "_test.py"
            ):
                has_tests = True
                break
        if has_tests:
            break

    if not has_tests:
        duration_ms = int((time.time() - start) * 1000)
        return StageResult(
            stage="tests",
            passed=False,
            duration_ms=duration_ms,
            details={"skipped": True, "reason": "no test files detected"},
        )

    try:
        result = subprocess.run(
            ["python", "-m", "pytest", "-q", "--tb=short"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=PlatformConfig.TEST_TIMEOUT,
        )
        passed = result.returncode == 0
        # Parse test counts from pytest output
        details = {
            "stdout": result.stdout[-500:],
            "stderr": result.stderr[:200],
            "returncode": result.returncode,
        }
    except FileNotFoundError:
        passed = False
        details = {"error": "pytest not installed"}
    except subprocess.TimeoutExpired:
        passed = False
        details = {"error": "test timeout"}
    except Exception as e:
        passed = False
        details = {"error": str(e)}

    duration_ms = int((time.time() - start) * 1000)
    return StageResult(
        stage="tests", passed=passed, duration_ms=duration_ms, details=details
    )


def run_lint_stage(repo_path: str) -> StageResult:
    """Run linting with ruff or flake8."""
    start = time.time()

    # Try ruff first, fall back to flake8
    for tool in ["ruff check .", "flake8 --max-line-length=120 ."]:
        try:
            parts = tool.split()
            result = subprocess.run(
                parts,
                cwd=repo_path,
                capture_output=True,
                text=True,
                timeout=120,
            )
            passed = result.returncode == 0
            duration_ms = int((time.time() - start) * 1000)
            return StageResult(
                stage="lint",
                passed=passed,
                duration_ms=duration_ms,
                details={"tool": parts[0], "issues": result.stdout[:500]},
            )
        except FileNotFoundError:
            continue
        except Exception as e:
            duration_ms = int((time.time() - start) * 1000)
            return StageResult(
                stage="lint",
                passed=False,
                duration_ms=duration_ms,
                details={"error": str(e)},
            )

    duration_ms = int((time.time() - start) * 1000)
    return StageResult(
        stage="lint",
        passed=True,
        duration_ms=duration_ms,
        details={"skipped": True, "reason": "no linter available"},
    )


def run_security_stage(patch_text: str) -> StageResult:
    """Security scan of the patch text.

    Adapted from autocoder_full/evaluator/security_agent.py.
    """
    start = time.time()
    issues = []

    lower_patch = patch_text.lower()

    # Check for dangerous calls in added lines
    banned_calls = ["eval(", "exec(", "subprocess.call(", "pickle.loads(", "os.system("]
    for line in patch_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            for keyword in banned_calls:
                if keyword in line.lower():
                    issues.append(f"Introduces {keyword}")

    # Check for removal of critical imports
    for line in patch_text.splitlines():
        if line.startswith("-"):
            lower_line = line.lower()
            if "import os" in lower_line or "import sys" in lower_line:
                issues.append("Removes critical import")

    passed = len(issues) == 0
    duration_ms = int((time.time() - start) * 1000)
    return StageResult(
        stage="security",
        passed=passed,
        duration_ms=duration_ms,
        details={"issues": issues},
    )
