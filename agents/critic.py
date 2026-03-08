"""
critic.py — Patch Quality Filtering Agent

Enhanced from autocoder_full/agents/critic.py (42 lines) and
autocoder_full/evaluator/security_agent.py (45 lines). Combines both
into a comprehensive pre-screening filter that catches bad patches
before expensive evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from dsl.patch_ir import PatchIR
from core.config import PlatformConfig
from core.logging import get_logger

logger = get_logger()


@dataclass
class CritiqueResult:
    """Result of patch critique."""

    accepted: bool
    reasons: List[str]


def critique(patch: PatchIR) -> CritiqueResult:
    """Decide whether a candidate patch is worth evaluating further.

    Combines size checks (from autocoder), security scanning (from
    autocoder's security_agent), and additional quality heuristics.

    Parameters
    ----------
    patch : PatchIR
        The candidate patch to evaluate.

    Returns
    -------
    CritiqueResult
        Whether the patch should proceed to evaluation, with reasons.
    """
    reasons: List[str] = []
    text = patch.patch_text

    # --- Size check (from autocoder/critic.py) ---
    if len(text) > PlatformConfig.MAX_PATCH_SIZE_BYTES:
        reasons.append(
            f"Patch too large ({len(text)} bytes > {PlatformConfig.MAX_PATCH_SIZE_BYTES})"
        )
        return CritiqueResult(accepted=False, reasons=reasons)

    # --- Empty patch ---
    if not text.strip():
        reasons.append("Patch is empty")
        return CritiqueResult(accepted=False, reasons=reasons)

    # --- Security checks (from autocoder/security_agent.py) ---
    lower_patch = text.lower()

    # Dangerous call keywords that should not be introduced
    banned_calls = ["eval(", "exec(", "subprocess.call(", "pickle.loads(", "os.system("]
    for keyword in banned_calls:
        if keyword in lower_patch:
            # Only flag if it's in an added line
            for line in text.splitlines():
                if line.startswith("+") and keyword in line.lower():
                    reasons.append(f"Introduces dangerous call: {keyword}")
                    return CritiqueResult(accepted=False, reasons=reasons)

    # Reject patches that tamper with evaluation infrastructure
    tamper_keywords = ["evaluator", "security_agent", "critic", "verification"]
    for kw in tamper_keywords:
        if any(
            kw in line.lower() for line in text.splitlines() if line.startswith("+++")
        ):
            reasons.append(f"Patch modifies {kw} infrastructure")
            return CritiqueResult(accepted=False, reasons=reasons)

    # --- Test preservation (from autocoder/critic.py) ---
    for line in text.splitlines():
        if line.startswith("-"):
            lower_line = line.lower()
            if "def test" in lower_line:
                reasons.append("Patch removes test function")
                return CritiqueResult(accepted=False, reasons=reasons)

    # --- Diff coherence ---
    has_add = any(
        line.startswith("+") and not line.startswith("+++")
        for line in text.splitlines()
    )
    has_remove = any(
        line.startswith("-") and not line.startswith("---")
        for line in text.splitlines()
    )
    if not has_add and not has_remove:
        reasons.append("Patch has no actual changes (no + or - lines)")
        return CritiqueResult(accepted=False, reasons=reasons)

    # --- Minimal change ratio ---
    lines = text.splitlines()
    change_lines = [
        l
        for l in lines
        if (l.startswith("+") or l.startswith("-"))
        and not l.startswith("---")
        and not l.startswith("+++")
    ]
    context_lines = [l for l in lines if l.startswith(" ")]
    if len(change_lines) > 200:
        reasons.append(f"Too many changed lines ({len(change_lines)})")
        return CritiqueResult(accepted=False, reasons=reasons)

    # Accept
    logger.debug(
        f"Critic accepted patch {patch.id[:8]} ({len(change_lines)} changed lines)"
    )
    return CritiqueResult(accepted=True, reasons=["Passed all checks"])
