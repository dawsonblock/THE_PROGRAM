"""
pipeline.py — Verification Pipeline Orchestrator

Combines code-intel-platform's sandbox policy model with autocoder's
evaluation pipeline into a real stage orchestrator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from verification.stages import (
    StageResult,
    run_build_stage,
    run_test_stage,
    run_lint_stage,
    run_security_stage,
)
from core.logging import get_logger

logger = get_logger()


@dataclass
class PipelineResult:
    """Aggregate result from running all verification stages."""

    passed: bool
    stage_results: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    total_duration_ms: int = 0


def run_pipeline(
    patch_text: str,
    repo_path: str,
    fail_fast: bool = False,
) -> PipelineResult:
    """Run the full verification pipeline on a patch.

    Executes stages in order: build → tests → lint → security.
    In fail_fast mode, stops at the first failure.

    Parameters
    ----------
    patch_text : str
        The unified diff to verify.
    repo_path : str
        Path to the repository (with patch already applied).
    fail_fast : bool
        If True, stop at the first failing stage.

    Returns
    -------
    PipelineResult
        Aggregate pass/fail with per-stage breakdown.
    """
    stages: List[StageResult] = []
    all_passed = True

    # Stage 1: Build / Syntax
    build = run_build_stage(repo_path)
    stages.append(build)
    if not build.passed:
        all_passed = False
        if fail_fast:
            return _build_result(stages, all_passed)
    logger.log_stage("build", "passed" if build.passed else "failed", build.duration_ms)

    # Stage 2: Tests
    tests = run_test_stage(repo_path)
    stages.append(tests)
    if not tests.passed:
        all_passed = False
        if fail_fast:
            return _build_result(stages, all_passed)
    logger.log_stage("tests", "passed" if tests.passed else "failed", tests.duration_ms)

    # Stage 3: Lint
    lint = run_lint_stage(repo_path)
    stages.append(lint)
    if not lint.passed:
        all_passed = False
        if fail_fast:
            return _build_result(stages, all_passed)
    logger.log_stage("lint", "passed" if lint.passed else "failed", lint.duration_ms)

    # Stage 4: Security (operates on patch text, not repo)
    security = run_security_stage(patch_text)
    stages.append(security)
    if not security.passed:
        all_passed = False
    logger.log_stage(
        "security", "passed" if security.passed else "failed", security.duration_ms
    )

    return _build_result(stages, all_passed)


def _build_result(stages: List[StageResult], all_passed: bool) -> PipelineResult:
    """Build a PipelineResult from a list of stage results."""
    stage_results = {}
    total_ms = 0
    for s in stages:
        stage_results[s.stage] = {
            "passed": s.passed,
            "duration_ms": s.duration_ms,
            "details": s.details,
        }
        total_ms += s.duration_ms

    return PipelineResult(
        passed=all_passed,
        stage_results=stage_results,
        total_duration_ms=total_ms,
    )
