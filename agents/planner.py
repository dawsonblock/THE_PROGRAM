"""
planner.py — Repair Strategy Planning Agent

Enhanced from autocoder_full/agents/planner.py. The original created one
trivial strategy per file. This version generates ranked repair strategies
using LLM intelligence when available, with heuristic fallback.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from agents.scout import ScoutResult
from core.logging import get_logger

logger = get_logger()


# Available repair strategy types
STRATEGIES = [
    "fix_in_place",  # Direct fix in the target file
    "add_guard",  # Add input validation or null checks
    "refactor_extract",  # Extract and simplify problematic code
    "add_test",  # Add or fix a test case
    "update_import",  # Fix import or dependency issues
]


def plan(
    task: str,
    scout_results: List[ScoutResult],
    llm: Optional[Any] = None,
    max_plans: int = 3,
) -> List[Dict[str, Any]]:
    """Generate ranked repair strategies for a given task.

    Parameters
    ----------
    task : str
        The textual description of the task.
    scout_results : List[ScoutResult]
        Candidate files identified by the scout.
    llm : Optional[LLMProvider]
        If available, use LLM for intelligent planning.
    max_plans : int
        Maximum number of plan variants to generate.

    Returns
    -------
    List[Dict[str, Any]]
        A list of plan dictionaries ranked by estimated quality.
    """
    if llm and llm.available:
        plans = _plan_with_llm(task, scout_results, llm, max_plans)
    else:
        plans = _plan_heuristic(task, scout_results, max_plans)

    logger.info(f"Planner generated {len(plans)} plan variants")
    return plans


def _plan_with_llm(
    task: str,
    scout_results: List[ScoutResult],
    llm: Any,
    max_plans: int,
) -> List[Dict[str, Any]]:
    """Use LLM to generate intelligent repair plans."""
    files_context = "\n".join(
        f"- {r.path} (score={r.relevance_score:.1f}, symbols: {', '.join(r.symbols[:5])})"
        for r in scout_results[:10]
    )

    prompt = f"""Given this task and relevant files, generate {max_plans} repair strategies.

TASK: {task}

RELEVANT FILES:
{files_context}

For each strategy, output a JSON object with:
- "file": the primary file to modify
- "strategy": one of {STRATEGIES}
- "description": what to do
- "priority": 1 (highest) to {max_plans} (lowest)
- "estimated_complexity": "low", "medium", or "high"

Output a JSON array of strategy objects, nothing else."""

    try:
        response = llm.complete(
            prompt=prompt,
            system="You are a precise code repair planner. Output only valid JSON.",
            temperature=0.3,
            max_tokens=2048,
        )
        import json

        plans = json.loads(response.text)
        if isinstance(plans, list):
            for p in plans:
                p["source"] = "llm"
            return plans[:max_plans]
        else:
            logger.warning(
                f"LLM returned non-list JSON ({type(plans).__name__}), falling back to heuristic"
            )
    except json.JSONDecodeError as e:
        logger.warning(
            f"LLM returned non-JSON response, falling back to heuristic "
            f"(parse error: {e.msg} at pos {e.pos})"
        )
    except Exception as e:
        logger.warning(f"LLM planning failed, falling back to heuristic: {e}")

    return _plan_heuristic(task, scout_results, max_plans)


def _plan_heuristic(
    task: str,
    scout_results: List[ScoutResult],
    max_plans: int,
) -> List[Dict[str, Any]]:
    """Generate plans using heuristic analysis (no LLM needed)."""
    plans: List[Dict[str, Any]] = []

    task_lower = task.lower()

    # Determine likely strategy from task keywords
    if any(kw in task_lower for kw in ("test", "assert", "coverage")):
        default_strategy = "add_test"
    elif any(kw in task_lower for kw in ("null", "none", "check", "validate", "guard")):
        default_strategy = "add_guard"
    elif any(kw in task_lower for kw in ("import", "module", "dependency")):
        default_strategy = "update_import"
    elif any(kw in task_lower for kw in ("refactor", "extract", "simplify", "clean")):
        default_strategy = "refactor_extract"
    else:
        default_strategy = "fix_in_place"

    # Create one plan per top relevant file
    for i, result in enumerate(scout_results[:max_plans]):
        plans.append(
            {
                "file": result.path,
                "strategy": default_strategy,
                "description": f"Apply {default_strategy} to {result.path} to address: {task}",
                "priority": i + 1,
                "estimated_complexity": "medium",
                "symbols": result.symbols[:5],
                "source": "heuristic",
            }
        )

    # Fallback if no files found
    if not plans:
        plans.append(
            {
                "file": None,
                "strategy": "fix_in_place",
                "description": f"Search entire repo for places to address: {task}",
                "priority": 1,
                "estimated_complexity": "high",
                "symbols": [],
                "source": "fallback",
            }
        )

    return plans
