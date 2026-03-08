"""
candidate_evaluator.py — Patch Candidate Evaluation Engine

Pattern adapted from intelligence/evaluation/candidate_backtester.py.
The backtester's deterministic, structured-result approach is repurposed
for evaluating code patches through the verification pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from dsl.patch_ir import PatchIR
from verification.pipeline import run_pipeline, PipelineResult
from verification.sandbox import create_workspace, apply_patch, cleanup_workspace
from core.logging import get_logger

logger = get_logger()


@dataclass
class EvaluationResult:
    """Container for patch evaluation outputs.

    Mirrors intelligence's BacktestResult pattern: structured,
    deterministic, transparent.
    """

    patch_id: str
    pipeline_result: PipelineResult
    score: float
    breakdown: Dict[str, float]
    metadata: Dict[str, Any] = field(default_factory=dict)


def evaluate_candidate(
    patch: PatchIR,
    repo_path: str,
    scoring_weights: Optional[Dict[str, float]] = None,
) -> EvaluationResult:
    """Evaluate a single patch candidate through the verification pipeline.

    Creates an isolated workspace, applies the patch, runs the verification
    pipeline, then cleans up. This ensures the original repo is never modified.

    Parameters
    ----------
    patch : PatchIR
        The patch to evaluate.
    repo_path : str
        Path to the original repository.
    scoring_weights : dict, optional
        Custom weights for scoring dimensions.

    Returns
    -------
    EvaluationResult
        Evaluation with score breakdown.
    """
    from core.config import PlatformConfig

    weights = scoring_weights or PlatformConfig.SCORING_WEIGHTS

    # Create isolated workspace and apply patch
    workspace = None
    try:
        workspace = create_workspace(repo_path)
        success, apply_output = apply_patch(patch.patch_text, workspace)

        if not success:
            logger.warning(
                f"Patch {patch.id[:8]} failed to apply: {apply_output[:200]}"
            )
            return EvaluationResult(
                patch_id=patch.id,
                pipeline_result=PipelineResult(passed=False, stage_results={}),
                score=0.0,
                breakdown={},
                metadata={"error": "patch_apply_failed", "details": apply_output[:500]},
            )

        # Run the verification pipeline on the patched workspace
        result = run_pipeline(patch.patch_text, workspace)

    finally:
        if workspace:
            cleanup_workspace(workspace)

    # Compute score breakdown
    breakdown: Dict[str, float] = {}
    total = 0.0
    max_possible = 0.0

    for stage_name, weight in weights.items():
        max_possible += weight
        if stage_name == "minimal_change":
            # Score based on patch size (smaller = better)
            change_lines = sum(
                1
                for line in patch.patch_text.splitlines()
                if (line.startswith("+") or line.startswith("-"))
                and not line.startswith("---")
                and not line.startswith("+++")
            )
            # Normalize: 0-10 changes = 1.0, 10-50 = 0.5, 50+ = 0.2
            if change_lines <= 10:
                score = 1.0
            elif change_lines <= 50:
                score = 0.5
            else:
                score = 0.2
            breakdown[stage_name] = score * weight
            total += breakdown[stage_name]
        else:
            # Map from pipeline stage results
            stage_passed = result.stage_results.get(stage_name, {}).get("passed", False)
            breakdown[stage_name] = weight if stage_passed else 0.0
            total += breakdown[stage_name]

    # Normalize to 0-1
    normalized_score = total / max_possible if max_possible > 0 else 0.0

    return EvaluationResult(
        patch_id=patch.id,
        pipeline_result=result,
        score=normalized_score,
        breakdown=breakdown,
        metadata={
            "weights": weights,
            "patch_confidence": patch.confidence,
            "patch_strategy": patch.strategy,
        },
    )


def evaluate_candidates(
    patches: List[PatchIR],
    repo_path: str,
    scoring_weights: Optional[Dict[str, float]] = None,
) -> List[EvaluationResult]:
    """Evaluate multiple patches and return results sorted by score."""
    results = []
    for patch in patches:
        try:
            result = evaluate_candidate(patch, repo_path, scoring_weights)
            results.append(result)
        except Exception as e:
            logger.warning(f"Evaluation failed for patch {patch.id[:8]}: {e}")
            results.append(
                EvaluationResult(
                    patch_id=patch.id,
                    pipeline_result=PipelineResult(passed=False, stage_results={}),
                    score=0.0,
                    breakdown={},
                    metadata={"error": str(e)},
                )
            )

    results.sort(key=lambda r: r.score, reverse=True)
    return results
