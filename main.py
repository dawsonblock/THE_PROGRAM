#!/usr/bin/env python3
"""
Code Raptor — Unified CLI Entry Point

Combines the best working parts of raptor-main, intelligence,
autocoder_full, and code-intel-platform into a single AI-powered
code analysis and autonomous repair platform.

Usage:
    python main.py search --repo /path/to/repo --task "fix the null pointer in auth.py"
    python main.py search --repo ./myproject --task "add input validation" --dry-run
    python main.py verify --repo /path/to/repo --patch patch.diff
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# Ensure project root is on sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cmd_search(args: argparse.Namespace) -> int:
    """Run the full search pipeline."""
    from search.engine import search
    from llm.provider import LLMProvider, DryRunProvider
    from core.logging import get_logger

    logger = get_logger()
    logger.info(f"Code Raptor search — repo: {args.repo}, task: {args.task}")

    # Set up LLM provider
    if args.dry_run:
        llm = DryRunProvider()
        logger.info("Using dry-run LLM provider")
    else:
        llm = LLMProvider(
            provider=args.llm_provider,
            model=args.llm_model,
        )
        if llm.available:
            logger.info(f"Using LLM: {llm.provider_name}/{llm.model_name}")
        else:
            logger.warning(
                "No LLM provider available — using heuristic mode. "
                "Set ANTHROPIC_API_KEY, OPENAI_API_KEY, or run Ollama."
            )

    # Run search
    result = search(
        repo_path=os.path.abspath(args.repo),
        task=args.task,
        llm=llm if llm.available else None,
        max_plans=args.plans,
        attempts_per_plan=args.attempts,
        lineage_path=args.lineage_file,
        dry_run=args.dry_run,
    )

    # Output results
    if args.output_format == "json":
        output = {
            "stats": result.stats,
            "patches": [p.to_dict() for p in result.patches],
            "ranked_ids": result.ranked_ids,
            "best_patch": result.best_patch.to_dict() if result.best_patch else None,
        }
        if args.output:
            with open(args.output, "w") as f:
                json.dump(output, f, indent=2)
            logger.info(f"Results written to {args.output}")
        else:
            print(json.dumps(output, indent=2))
    else:
        print(f"\n{'='*60}")
        print("\nCode Raptor Search Results")
        print(f"{'='*60}")
        print(f"  Task:     {args.task}")
        print(f"  Repo:     {args.repo}")
        print(f"  Duration: {result.stats.get('duration_s', '?')}s")
        print(f"  Files:    {result.stats.get('files_scanned', 0)} scanned")
        print(f"  Plans:    {result.stats.get('plans_generated', 0)} generated")
        print(
            f"  Patches:  {result.stats.get('patches_generated', 0)} generated → {result.stats.get('patches_accepted', 0)} accepted"
        )

        if result.best_patch:
            print(f"\n  Best patch: {result.best_patch.id[:12]}")
            print(f"  Strategy:   {result.best_patch.strategy}")
            print(f"  Confidence: {result.best_patch.confidence:.2f}")
            print(f"  Files:      {', '.join(result.best_patch.target_files)}")
            print(f"\n{'-'*60}")
            print(result.best_patch.patch_text)
            print(f"{'-'*60}")
        else:
            print("\n  No valid patches found.")
        print()

    if llm and llm.available and not args.dry_run:
        tokens = llm.total_tokens
        logger.info(
            f"Total LLM tokens: input={tokens['input']} output={tokens['output']}"
        )

    return 0 if result.best_patch else 1


def cmd_verify(args: argparse.Namespace) -> int:
    """Run the verification pipeline on a patch file."""
    from verification.pipeline import run_pipeline
    from verification.sandbox import create_workspace, apply_patch, cleanup_workspace
    from core.logging import get_logger

    logger = get_logger()

    # Read patch
    with open(args.patch, "r") as f:
        patch_text = f.read()

    logger.info(f"Verifying patch {args.patch} against {args.repo}")

    # Create isolated workspace, apply patch, then verify
    workspace = None
    try:
        workspace = create_workspace(os.path.abspath(args.repo))
        success, apply_output = apply_patch(patch_text, workspace)

        if not success:
            print(f"\nPatch failed to apply: {apply_output[:300]}")
            return 1

        result = run_pipeline(patch_text, workspace, fail_fast=args.fail_fast)
    finally:
        if workspace:
            cleanup_workspace(workspace)

    print(f"\n{'='*60}")
    print("Verification Results")
    print(f"{'='*60}")
    print(f"  Overall: {'PASSED' if result.passed else 'FAILED'}")
    print(f"  Duration: {result.total_duration_ms}ms")
    for stage, info in result.stage_results.items():
        status = "✅" if info["passed"] else "❌"
        print(f"  {status} {stage}: {info['duration_ms']}ms")
        if not info["passed"] and info.get("details"):
            for k, v in info["details"].items():
                if v:
                    print(f"      {k}: {v}")
    print()

    return 0 if result.passed else 1


def cmd_scout(args: argparse.Namespace) -> int:
    """Run the scout agent on a repository."""
    from agents.scout import scout
    from core.logging import get_logger

    get_logger()
    results = scout(os.path.abspath(args.repo), args.task, max_results=args.max_results)

    print(f"\nScout found {len(results)} relevant files:\n")
    for r in results:
        print(f"  {r.relevance_score:5.1f}  {r.path}")
        print(f"         {r.reason}")
        if r.symbols:
            print(f"         symbols: {', '.join(r.symbols[:5])}")
    print()

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="code-raptor",
        description=(
            "Code Raptor — AI-powered code analysis and autonomous repair. "
            "Combines security analysis, intelligent code generation, "
            "multi-stage verification, and Pareto-optimal candidate selection."
        ),
    )
    parser.add_argument("--version", action="version", version="Code Raptor 1.0.0")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # ── search ───────────────────────────────────────────────────────
    p_search = subparsers.add_parser("search", help="Search for patch candidates")
    p_search.add_argument("--repo", required=True, help="Path to the repository")
    p_search.add_argument("--task", required=True, help="Task description")
    p_search.add_argument(
        "--plans", type=int, default=3, help="Number of plan variants"
    )
    p_search.add_argument("--attempts", type=int, default=2, help="Attempts per plan")
    p_search.add_argument(
        "--dry-run", action="store_true", help="Skip LLM and evaluation"
    )
    p_search.add_argument("--llm-provider", choices=["anthropic", "openai", "ollama"])
    p_search.add_argument("--llm-model", help="LLM model name")
    p_search.add_argument("--output", help="Output file path")
    p_search.add_argument("--output-format", choices=["text", "json"], default="text")
    p_search.add_argument("--lineage-file", help="Path for lineage persistence")

    # ── verify ───────────────────────────────────────────────────────
    p_verify = subparsers.add_parser("verify", help="Verify a patch")
    p_verify.add_argument("--repo", required=True, help="Path to the repository")
    p_verify.add_argument("--patch", required=True, help="Path to patch file")
    p_verify.add_argument(
        "--fail-fast", action="store_true", help="Stop at first failure"
    )

    # ── scout ────────────────────────────────────────────────────────
    p_scout = subparsers.add_parser("scout", help="Discover relevant files for a task")
    p_scout.add_argument("--repo", required=True, help="Path to the repository")
    p_scout.add_argument("--task", required=True, help="Task description")
    p_scout.add_argument("--max-results", type=int, default=20, help="Max results")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    commands = {
        "search": cmd_search,
        "verify": cmd_verify,
        "scout": cmd_scout,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
