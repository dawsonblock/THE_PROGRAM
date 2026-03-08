"""
ranking.py — Candidate Ranking

Simple score-based ranking with tiebreaking by confidence and patch size.
"""

from __future__ import annotations

from typing import List

from evaluation.candidate_evaluator import EvaluationResult
from dsl.patch_ir import PatchIR


def rank_candidates(
    evaluations: List[EvaluationResult],
    patches: List[PatchIR],
) -> List[str]:
    """Rank patch candidates by evaluation score.

    Returns a list of patch IDs sorted by (evaluation score, confidence,
    -patch_size).

    Parameters
    ----------
    evaluations : List[EvaluationResult]
        Evaluation results from the candidate evaluator.
    patches : List[PatchIR]
        The corresponding patch objects.

    Returns
    -------
    List[str]
        Patch IDs sorted best-first.
    """
    patch_map = {p.id: p for p in patches}

    def sort_key(ev: EvaluationResult):
        patch = patch_map.get(ev.patch_id)
        confidence = patch.confidence if patch else 0.0
        size = len(patch.patch_text) if patch else 0
        return (ev.score, confidence, -size)

    sorted_evals = sorted(evaluations, key=sort_key, reverse=True)
    return [ev.patch_id for ev in sorted_evals]
