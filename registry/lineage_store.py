"""
lineage_store.py — Patch Lineage Tracking

Extracted from intelligence/registry/lineage_store.py. Records ancestry
and promotion history for patch candidates, enabling traceability from
generated patches back to their parent strategies.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class LineageRecord:
    """A record linking a child patch to its parent(s) and lifecycle events."""

    child_id: str
    parent_ids: List[str] = field(default_factory=list)
    notes: str = ""
    promotions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "child_id": self.child_id,
            "parent_ids": list(self.parent_ids),
            "notes": self.notes,
            "promotions": list(self.promotions),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "LineageRecord":
        return cls(
            child_id=d["child_id"],
            parent_ids=d.get("parent_ids", []),
            notes=d.get("notes", ""),
            promotions=d.get("promotions", []),
        )


class LineageStore:
    """Persistent store for patch lineage and promotion events.

    Tracks which patches were derived from which, enabling attribution
    and analysis of what strategies produce the best results.
    """

    def __init__(self, persistence_path: Optional[str] = None) -> None:
        self._store: Dict[str, LineageRecord] = {}
        self._persistence_path: Optional[Path] = (
            Path(persistence_path) if persistence_path else None
        )
        if self._persistence_path and self._persistence_path.exists():
            self._load_from_disk()

    def record_lineage(
        self, child_id: str, parent_ids: Optional[List[str]] = None, notes: str = ""
    ) -> None:
        """Create or update a lineage record for a patch."""
        rec = self._store.get(child_id, LineageRecord(child_id=child_id))
        if parent_ids:
            rec.parent_ids = list(parent_ids)
        if notes:
            rec.notes = notes
        self._store[child_id] = rec
        self._persist_to_disk()

    def record_promotion(self, child_id: str, stage: str) -> None:
        """Append a promotion stage (e.g. 'evaluated', 'selected', 'applied')."""
        rec = self._store.get(child_id)
        if not rec:
            rec = LineageRecord(child_id=child_id)
        rec.promotions.append(stage)
        self._store[child_id] = rec
        self._persist_to_disk()

    def get_record(self, child_id: str) -> Optional[LineageRecord]:
        return self._store.get(child_id)

    def all_records(self) -> Dict[str, LineageRecord]:
        return dict(self._store)

    def _persist_to_disk(self) -> None:
        if not self._persistence_path:
            return
        data = {cid: rec.to_dict() for cid, rec in self._store.items()}
        try:
            self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
            with self._persistence_path.open("w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except Exception:
            pass

    def _load_from_disk(self) -> None:
        if not self._persistence_path:
            return
        try:
            with self._persistence_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            for cid, payload in data.items():
                self._store[cid] = LineageRecord.from_dict(payload)
        except Exception:
            pass
