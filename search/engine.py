"""
engine.py — Search Engine (Agent Pipeline Orchestrator)

Adapted from autocoder_full/search/search_engine.py. Orchestrates the
full pipeline: scout → planner → implementer → critic → evaluate → select.
This version uses real agent implementations instead of stubs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from agents.scout import scout
from agents.planner import plan
from agents.implementer import implement
from agents.critic import critique
from dsl.patch_ir import PatchIR
from dsl.validators import validate_patch_ir
from evaluation.candidate_evaluator import evaluate_candidates, EvaluationResult
from selection.ranking import rank_candidates
from registry.lineage_store import LineageStore
from core.config import PlatformConfig
from core.logging import get_logger

logger = get_logger()


@dataclass
class SearchResult:
    """Result of a full search run."""

    patches: List[PatchIR]
    evaluations: List[EvaluationResult]
    ranked_ids: List[str]
    best_patch: Optional[PatchIR]
    stats: Dict[str, Any] = field(default_factory=dict)


def search(
    repo_path: str,
    task: str,
    llm: Optional[Any] = None,
    max_plans: int = 3,
    attempts_per_plan: int = 2,
    lineage_path: Optional[str] = None,
    dry_run: bool = False,
) -> SearchResult:
    """Run the complete search pipeline for patch candidates.

    Parameters
    ----------
    repo_path : str
        Path to the repository.
    task : str
        Textual description of the task.
    llm : Optional[LLMProvider]
        LLM provider for intelligent generation.
    max_plans : int
        Number of plan variants to generate.
    attempts_per_plan : int
        Implementation attempts per plan.
    lineage_path : str, optional
        File path for lineage persistence.
    dry_run : bool
        If True, skip evaluation and return raw patches.

    Returns
    -------
    SearchResult
        Full pipeline results with ranked patches.
    """
    start_time = time.time()
    lineage = LineageStore(lineage_path)

    # ── Phase 1: Scout ───────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("Phase 1: SCOUT — discovering relevant files")
    scout_results = scout(
        repo_path, task, max_results=PlatformConfig.DEFAULT_MAX_FINDINGS
    )
    logger.info(f"  Found {len(scout_results)} relevant files")

    # ── Phase 2: Plan ────────────────────────────────────────────────
    logger.info("Phase 2: PLAN — generating repair strategies")
    plans = plan(task, scout_results, llm=llm, max_plans=max_plans)
    logger.info(f"  Generated {len(plans)} plan variants")

    # ── Phase 3: Implement ───────────────────────────────────────────
    logger.info("Phase 3: IMPLEMENT — generating patch candidates")
    all_patches: List[PatchIR] = []
    for i, p in enumerate(plans):
        for attempt in range(attempts_per_plan):
            try:
                patch = implement(repo_path, p, llm=llm)
                # Validate
                valid, errors = validate_patch_ir(patch)
                if valid:
                    all_patches.append(patch)
                    lineage.record_lineage(
                        patch.id,
                        notes=f"plan={i} attempt={attempt} strategy={p.get('strategy', '?')}",
                    )
                else:
                    logger.debug(f"  Plan {i}, attempt {attempt}: invalid — {errors}")
            except Exception as e:
                logger.warning(f"  Plan {i}, attempt {attempt} failed: {e}")
    logger.info(f"  Generated {len(all_patches)} valid patches")

    # ── Phase 4: Critique ────────────────────────────────────────────
    logger.info("Phase 4: CRITIQUE — filtering candidates")
    accepted_patches: List[PatchIR] = []
    for patch in all_patches:
        result = critique(patch)
        if result.accepted:
            accepted_patches.append(patch)
            lineage.record_promotion(patch.id, "critique_passed")
        else:
            logger.debug(f"  Rejected {patch.id[:8]}: {result.reasons}")
    logger.info(f"  {len(accepted_patches)}/{len(all_patches)} passed critique")

    if not accepted_patches:
        logger.warning("No patches passed critique")
        return SearchResult(
            patches=[],
            evaluations=[],
            ranked_ids=[],
            best_patch=None,
            stats=_build_stats(start_time, scout_results, plans, all_patches, []),
        )

    # ── Phase 5: Evaluate ────────────────────────────────────────────
    if dry_run:
        logger.info("Phase 5: EVALUATE — skipped (dry-run mode)")
        evaluations = []
        ranked_ids = [p.id for p in accepted_patches]
    else:
        logger.info("Phase 5: EVALUATE — running verification pipeline")
        evaluations = evaluate_candidates(accepted_patches, repo_path)
        for ev in evaluations:
            lineage.record_promotion(ev.patch_id, f"evaluated:score={ev.score:.2f}")
        if evaluations:
            logger.info(
                f"  Evaluated {len(evaluations)} patches, "
                f"best score: {evaluations[0].score:.2f}"
            )
        else:
            logger.info("  No evaluations")

        # ── Phase 6: Select ──────────────────────────────────────────
        logger.info("Phase 6: SELECT — ranking candidates")
        ranked_ids = rank_candidates(evaluations, accepted_patches)

    # Find best patch
    patch_map = {p.id: p for p in accepted_patches}
    best_patch = patch_map.get(ranked_ids[0]) if ranked_ids else None
    if best_patch:
        lineage.record_promotion(best_patch.id, "selected_best")

    elapsed = time.time() - start_time
    logger.info("=" * 60)
    logger.info(
        f"Search complete in {elapsed:.1f}s — best: {best_patch.id[:8] if best_patch else 'none'}"
    )

    return SearchResult(
        patches=accepted_patches,
        evaluations=evaluations,
        ranked_ids=ranked_ids,
        best_patch=best_patch,
        stats=_build_stats(
            start_time, scout_results, plans, all_patches, accepted_patches
        ),
    )


def _build_stats(
    start_time, scout_results, plans, all_patches, accepted
) -> Dict[str, Any]:
    return {
        "duration_s": round(time.time() - start_time, 2),
        "files_scanned": len(scout_results),
        "plans_generated": len(plans),
        "patches_generated": len(all_patches),
        "patches_accepted": len(accepted),
    }
