"""
validators.py — Patch IR Validation

Validates PatchIR objects for structural correctness: proper diff format,
reasonable size, non-empty targets. Adapted from intelligence/dsl/validators.py.
"""

from __future__ import annotations

from typing import List, Tuple

from .patch_ir import PatchIR
from core.config import PlatformConfig


def validate_patch_ir(patch: PatchIR) -> Tuple[bool, List[str]]:
    """Validate a PatchIR for structural correctness.

    Returns
    -------
    Tuple[bool, List[str]]
        (is_valid, list_of_error_messages)
    """
    errors: List[str] = []

    # Must have at least one target file
    if not patch.target_files:
        errors.append("PatchIR must specify at least one target_file")

    # Must have patch text
    if not patch.patch_text.strip():
        errors.append("PatchIR patch_text is empty")

    # Patch size limit
    if len(patch.patch_text.encode("utf-8")) > PlatformConfig.MAX_PATCH_SIZE_BYTES:
        errors.append(
            f"Patch exceeds max size ({PlatformConfig.MAX_PATCH_SIZE_BYTES} bytes)"
        )

    # Basic unified diff format check
    if patch.patch_text.strip() and not _looks_like_diff(patch.patch_text):
        errors.append("patch_text does not appear to be a valid unified diff")

    # Strategy must be non-empty
    if not patch.strategy:
        errors.append("PatchIR must specify a strategy name")

    # Confidence in range
    if not (0.0 <= patch.confidence <= 1.0):
        errors.append(f"confidence must be in [0.0, 1.0], got {patch.confidence}")

    return len(errors) == 0, errors


def _looks_like_diff(text: str) -> bool:
    """Heuristic check for unified diff format."""
    lines = text.strip().splitlines()
    has_minus = any(line.startswith("---") for line in lines)
    has_plus = any(line.startswith("+++") for line in lines)
    has_hunk = any(line.startswith("@@") for line in lines)
    has_changes = any(
        line.startswith("+") or line.startswith("-")
        for line in lines
        if not line.startswith("---") and not line.startswith("+++")
    )
    # Accept if it has at least some diff markers
    return (has_minus and has_plus) or has_hunk or has_changes
