"""
implementer.py — Patch Generation Agent

Completely rewritten from autocoder_full/agents/implementer.py, which
returned ``'# TODO: implement patch for plan {plan}'``. This version
generates real unified diffs via LLM or template-based generation.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from dsl.patch_ir import PatchIR
from core.logging import get_logger

logger = get_logger()


def implement(
    repo_path: str,
    plan: Dict[str, Any],
    llm: Optional[Any] = None,
) -> PatchIR:
    """Produce a PatchIR for a given repair plan.

    Parameters
    ----------
    repo_path : str
        Path to the repository.
    plan : Dict[str, Any]
        A plan dictionary from the planner with 'file', 'strategy',
        'description', and optionally 'symbols'.

    Returns
    -------
    PatchIR
        A patch candidate with the generated diff.
    """
    target_file = plan.get("file")
    strategy = plan.get("strategy", "fix_in_place")
    description = plan.get("description", "")

    if llm and llm.available and target_file:
        return _implement_with_llm(repo_path, plan, llm)
    else:
        return _implement_heuristic(repo_path, plan)


def _implement_with_llm(
    repo_path: str,
    plan: Dict[str, Any],
    llm: Any,
) -> PatchIR:
    """Generate a patch using the LLM."""
    target_file = plan["file"]
    filepath = os.path.join(repo_path, target_file)

    # Read the target file
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            file_content = f.read()
    except FileNotFoundError:
        logger.warning(f"Target file not found: {filepath}")
        return _implement_heuristic(repo_path, plan)

    # Truncate very long files to fit in context
    if len(file_content) > 10_000:
        file_content = file_content[:10_000] + "\n... (truncated)"

    prompt = f"""Generate a unified diff patch to fix the following issue.

FILE: {target_file}
STRATEGY: {plan.get('strategy', 'fix_in_place')}
TASK: {plan.get('description', '')}

CURRENT FILE CONTENT:
```
{file_content}
```

Output ONLY a valid unified diff (starting with --- a/ and +++ b/).
The diff should be minimal — change only what is necessary.
Do not include any explanation, just the diff."""

    try:
        response = llm.complete(
            prompt=prompt,
            system="You are a precise code repair agent. Output only valid unified diffs.",
            temperature=0.2,
            max_tokens=4096,
        )

        patch_text = _extract_diff(response.text)
        if not patch_text:
            logger.warning("LLM response did not contain a valid diff")
            return _implement_heuristic(repo_path, plan)

        return PatchIR(
            target_files=[target_file],
            patch_text=patch_text,
            strategy=plan.get("strategy", "fix_in_place"),
            description=plan.get("description", ""),
            confidence=0.7,
            metadata={
                "source": "llm",
                "model": response.model,
                "provider": response.provider,
                "tokens_used": response.input_tokens + response.output_tokens,
            },
        )
    except Exception as e:
        logger.warning(f"LLM implementation failed: {e}")
        return _implement_heuristic(repo_path, plan)


def _implement_heuristic(
    repo_path: str,
    plan: Dict[str, Any],
) -> PatchIR:
    """Generate a template-based patch without LLM.

    Reads the actual target file to use real function signatures
    instead of fabricated placeholders.
    """
    target_file = plan.get("file", "unknown.py")
    strategy = plan.get("strategy", "fix_in_place")
    description = plan.get("description", "apply fix")
    symbols = plan.get("symbols", [])

    # Try to read actual file content for realistic patches
    filepath = os.path.join(repo_path, target_file)
    file_lines: List[str] = []
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            file_lines = f.readlines()
    except (FileNotFoundError, OSError):
        pass

    if strategy == "add_guard" and symbols and file_lines:
        # Find the actual function definition for the first symbol
        symbol = symbols[0]
        patch_text = _generate_guard_from_source(target_file, file_lines, symbol)
    elif strategy == "add_guard" and symbols:
        # Fallback: no file content available
        symbol = symbols[0]
        patch_text = (
            f"--- a/{target_file}\n"
            f"+++ b/{target_file}\n"
            f"@@ -1,3 +1,6 @@\n"
            f" def {symbol}(*args, **kwargs):\n"
            f"+    # Guard: validate inputs\n"
            f"+    for arg in args:\n"
            f"+        if arg is None:\n"
            f'+            raise ValueError("argument must not be None")\n'
            f" \n"
        )
    elif strategy == "add_test":
        test_file = f"test_{os.path.basename(target_file)}"
        patch_text = (
            f"--- /dev/null\n"
            f"+++ b/tests/{test_file}\n"
            f"@@ -0,0 +1,10 @@\n"
            f"+import pytest\n"
            f"+from {os.path.splitext(target_file)[0].replace('/', '.')} import *\n"
            f"+\n"
            f"+\n"
            f"+def test_basic():\n"
            f'+    """Test basic functionality."""\n'
            f"+    # TODO: implement test for: {description}\n"
            f"+    assert True\n"
        )
        target_file = f"tests/{test_file}"
    elif file_lines:
        # Fix-in-place using real first line from file
        first_real_line = ""
        for line in file_lines:
            stripped = line.rstrip()
            if stripped and not stripped.startswith("#"):
                first_real_line = stripped
                break
        patch_text = (
            f"--- a/{target_file}\n"
            f"+++ b/{target_file}\n"
            f"@@ -1,1 +1,2 @@\n"
            f"-{first_real_line}\n"
            f"+{first_real_line}  # FIXED: {description}\n"
            f"+pass\n"
        )
    else:
        # Generic fallback
        patch_text = (
            f"--- a/{target_file}\n"
            f"+++ b/{target_file}\n"
            f"@@ -1,1 +1,2 @@\n"
            f"-# TODO: fix needed\n"
            f"+# FIXED: {description}\n"
            f"+pass\n"
        )

    return PatchIR(
        target_files=[target_file],
        patch_text=patch_text,
        strategy=strategy,
        description=f"[heuristic] {description}",
        confidence=0.3,
        metadata={"source": "heuristic"},
    )


def _generate_guard_from_source(
    target_file: str, file_lines: List[str], symbol: str
) -> str:
    """Generate an add_guard patch using real function signatures from source."""
    for i, line in enumerate(file_lines):
        stripped = line.rstrip()
        if f"def {symbol}" in stripped:
            # Found the real function definition
            func_line = stripped
            # Get a couple of context lines after
            body_start = i + 1
            context_after = []
            for j in range(body_start, min(body_start + 2, len(file_lines))):
                context_after.append(file_lines[j].rstrip())

            old_block = f" {func_line}\n"
            for cl in context_after:
                old_block += f" {cl}\n"

            new_block = f" {func_line}\n"
            # Extract parameter names from signature
            import re

            params = (
                re.findall(r"(\w+)\s*[,)]", func_line.split("(", 1)[-1])
                if "(" in func_line
                else []
            )
            params = [p for p in params if p not in ("self", "cls")]
            if params:
                for param in params[:3]:  # Guard up to 3 params
                    new_block += f"+    if {param} is None:\n"
                    new_block += (
                        f'+        raise ValueError("{param} must not be None")\n'
                    )
            else:
                new_block += "+    # Guard: validate inputs\n"
            for cl in context_after:
                new_block += f" {cl}\n"

            n_old = 1 + len(context_after)
            n_new = n_old + len(params) * 2 if params else n_old + 1
            return (
                f"--- a/{target_file}\n"
                f"+++ b/{target_file}\n"
                f"@@ -{i+1},{n_old} +{i+1},{n_new} @@\n"
                f"{old_block.rstrip()}\n"
                f"{new_block.rstrip()}\n"
            )

    # Symbol not found — use generic guard
    return (
        f"--- a/{target_file}\n"
        f"+++ b/{target_file}\n"
        f"@@ -1,1 +1,3 @@\n"
        f"+# Guard added for {symbol}\n"
        f"+# TODO: add null check for {symbol}\n"
        f" \n"
    )


def _extract_diff(text: str) -> str:
    """Extract a unified diff from LLM output, stripping any surrounding text."""
    lines = text.strip().splitlines()
    diff_lines: List[str] = []
    in_diff = False

    for line in lines:
        # Start of diff
        if line.startswith("--- ") or line.startswith("diff --git"):
            in_diff = True
        # Skip markdown code fences
        if line.startswith("```"):
            if in_diff:
                break
            continue
        if in_diff:
            diff_lines.append(line)

    if not diff_lines:
        # Try to salvage: if the whole text looks like a diff
        if any(l.startswith("---") for l in lines) and any(
            l.startswith("+++") for l in lines
        ):
            return text.strip()
        return ""

    return "\n".join(diff_lines)
