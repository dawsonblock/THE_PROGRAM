"""
pareto_front.py — Multi-Objective Pareto Selection

Extracted from intelligence/selection/pareto_front.py. Originally used
for trading strategy selection, here applied to patch candidates with
objectives like correctness, security, and minimal change.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple


def pareto_front(
    candidates: Iterable[Tuple[Any, Dict[str, float]]],
    objectives: List[str],
    maximize: Optional[List[bool]] = None,
) -> List[Any]:
    """Compute the Pareto front for a set of candidates.

    A candidate dominates another if it is at least as good on all
    objectives and strictly better on at least one. The Pareto front
    consists of those candidates not dominated by any others.

    Parameters
    ----------
    candidates : iterable of (obj, metrics)
        Each item is a tuple where ``obj`` is an arbitrary object
        (e.g. a patch ID) and ``metrics`` is a mapping from objective
        names to numeric values.
    objectives : list of str
        Names of the metrics to consider.
    maximize : list of bool, optional
        For each objective, True if higher is better. If None, all
        objectives are assumed to be maximised.

    Returns
    -------
    list
        The objects corresponding to Pareto-optimal candidates.
    """
    cand_list = list(candidates)
    if maximize is None:
        maximize = [True] * len(objectives)

    front: List[Any] = []
    for i, (obj_i, metrics_i) in enumerate(cand_list):
        dominated = False
        for j, (obj_j, metrics_j) in enumerate(cand_list):
            if i == j:
                continue
            better_or_equal = True
            strictly_better = False
            for k, key in enumerate(objectives):
                v_i = metrics_i[key]
                v_j = metrics_j[key]
                if maximize[k]:
                    if v_j < v_i:
                        better_or_equal = False
                        break
                    if v_j > v_i:
                        strictly_better = True
                else:
                    if v_j > v_i:
                        better_or_equal = False
                        break
                    if v_j < v_i:
                        strictly_better = True
            if better_or_equal and strictly_better:
                dominated = True
                break
        if not dominated:
            front.append(obj_i)
    return front
