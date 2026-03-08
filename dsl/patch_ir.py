"""
patch_ir.py — Patch Intermediate Representation

Adapted from intelligence/dsl/strategy_ir.py. The StrategyIR pattern
(frozen dataclass, UUID identity, to_dict/from_dict serialization) is
repurposed from trading strategies to code patch candidates.

A PatchIR is a pure data declaration: it describes what file to change,
the patch text, the strategy used, and a confidence score. It contains
no executable code — evaluation and application happen elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import uuid


@dataclass(frozen=True)
class PatchIR:
    """Typed representation of a candidate code patch.

    Parameters
    ----------
    id : str
        Unique identifier for lineage tracking. Auto-generated UUID.
    target_files : List[str]
        Paths of files this patch modifies, relative to repo root.
    patch_text : str
        The actual patch in unified diff format.
    strategy : str
        Name of the repair strategy used (e.g. 'fix_in_place',
        'add_guard', 'refactor_extract', 'add_test').
    description : str
        Human-readable description of what this patch does.
    confidence : float
        Confidence score from the generating agent (0.0 to 1.0).
    parent_ids : List[str]
        IDs of patches this one was derived from (for lineage).
    metadata : Dict[str, Any]
        Arbitrary metadata (author agent, model used, tokens, etc.).
    """

    target_files: List[str] = field(default_factory=list)
    patch_text: str = ""
    strategy: str = ""
    description: str = ""
    confidence: float = 0.0
    parent_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> Dict[str, Any]:
        """Serialise the patch IR to a plain dictionary."""
        return {
            "id": self.id,
            "target_files": list(self.target_files),
            "patch_text": self.patch_text,
            "strategy": self.strategy,
            "description": self.description,
            "confidence": self.confidence,
            "parent_ids": list(self.parent_ids),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PatchIR":
        """Deserialise a patch IR from a dictionary."""
        return cls(
            id=d.get("id", str(uuid.uuid4())),
            target_files=d.get("target_files", []),
            patch_text=d.get("patch_text", ""),
            strategy=d.get("strategy", ""),
            description=d.get("description", ""),
            confidence=d.get("confidence", 0.0),
            parent_ids=d.get("parent_ids", []),
            metadata=d.get("metadata", {}),
        )
