"""
scout.py — AST-Aware File Discovery Agent

Enhanced from autocoder_full/agents/scout.py. The original used naive
keyword matching across .py files. This version adds AST-based analysis
to find function/class definitions, import chains, and relevance scoring.
"""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from typing import List, Optional

from core.logging import get_logger

logger = get_logger()


@dataclass
class ScoutResult:
    """A candidate file with relevance information."""

    path: str
    relevance_score: float
    reason: str
    symbols: List[str]  # function/class names found


def scout(repo_path: str, task: str, max_results: int = 20) -> List[ScoutResult]:
    """Identify files in the repository relevant to a task description.

    Uses a two-pass approach:
    1. Fast keyword scan (from autocoder) for initial candidates
    2. AST analysis for Python files to extract symbols and refine ranking

    Parameters
    ----------
    repo_path : str
        Path to the repository on disk.
    task : str
        Textual description of the work to be done.
    max_results : int
        Maximum number of candidate files to return.

    Returns
    -------
    List[ScoutResult]
        Ranked list of relevant files with metadata.
    """
    keywords = _extract_keywords(task)
    candidates: List[ScoutResult] = []

    for root, dirs, files in os.walk(repo_path):
        # Skip hidden dirs, __pycache__, node_modules, .git
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in ("__pycache__", "node_modules", ".git")
        ]
        for fname in files:
            if not _is_source_file(fname):
                continue
            filepath = os.path.join(root, fname)
            rel_path = os.path.relpath(filepath, repo_path)
            result = _analyze_file(filepath, rel_path, keywords)
            if result and result.relevance_score > 0:
                candidates.append(result)

    # Sort by relevance score descending
    candidates.sort(key=lambda r: r.relevance_score, reverse=True)
    selected = candidates[:max_results]

    logger.info(
        f"Scout found {len(candidates)} candidates, returning top {len(selected)}"
    )
    return selected


def _extract_keywords(task: str) -> List[str]:
    """Extract meaningful keywords from a task description."""
    stopwords = {
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "may",
        "might",
        "can",
        "shall",
        "to",
        "of",
        "in",
        "for",
        "on",
        "with",
        "at",
        "by",
        "from",
        "as",
        "into",
        "through",
        "during",
        "before",
        "after",
        "and",
        "but",
        "or",
        "nor",
        "not",
        "so",
        "if",
        "then",
        "than",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "fix",
        "bug",
        "issue",
        "error",
        "problem",
        "code",
    }
    words = task.lower().split()
    return [w for w in words if len(w) > 2 and w not in stopwords]


def _is_source_file(fname: str) -> bool:
    """Check if a filename is a source code file worth analyzing."""
    extensions = {
        ".py",
        ".js",
        ".ts",
        ".jsx",
        ".tsx",
        ".java",
        ".go",
        ".rs",
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".rb",
        ".php",
    }
    return any(fname.endswith(ext) for ext in extensions)


def _analyze_file(
    filepath: str, rel_path: str, keywords: List[str]
) -> Optional[ScoutResult]:
    """Analyze a single file for relevance."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
    except Exception:
        return None

    if not content.strip():
        return None

    # --- Keyword scoring ---
    content_lower = content.lower()
    keyword_hits = sum(1 for kw in keywords if kw in content_lower)

    # --- Filename scoring ---
    fname_lower = os.path.basename(rel_path).lower()
    fname_hits = sum(1 for kw in keywords if kw in fname_lower)

    # --- AST analysis for Python files ---
    symbols: List[str] = []
    ast_bonus = 0.0
    if filepath.endswith(".py"):
        try:
            tree = ast.parse(content, filename=filepath)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(node.name)
                    # Bonus if function name contains a keyword
                    if any(kw in node.name.lower() for kw in keywords):
                        ast_bonus += 2.0
                elif isinstance(node, ast.ClassDef):
                    symbols.append(node.name)
                    if any(kw in node.name.lower() for kw in keywords):
                        ast_bonus += 2.0
        except SyntaxError:
            pass

    # Compute composite score
    score = (keyword_hits * 1.0) + (fname_hits * 3.0) + ast_bonus

    if score <= 0:
        return None

    reason_parts = []
    if keyword_hits:
        reason_parts.append(f"{keyword_hits} keyword hits in content")
    if fname_hits:
        reason_parts.append(f"filename matches keywords")
    if ast_bonus:
        reason_parts.append(f"symbol names match keywords")

    return ScoutResult(
        path=rel_path,
        relevance_score=score,
        reason="; ".join(reason_parts),
        symbols=symbols[:20],  # cap to avoid huge lists
    )
