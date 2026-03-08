"""
sandbox.py — Isolated Workspace Management

Adapted from autocoder_full/patch_engine.py and workers/workspace.py.
Provides git-based workspace snapshot, patch application, and rollback.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple

from core.config import PlatformConfig
from core.logging import get_logger

logger = get_logger()


def create_workspace(repo_path: str) -> str:
    """Create an isolated workspace copy of a repository.

    Creates a temporary directory with a copy of the repository
    for safe patch application and testing.

    Parameters
    ----------
    repo_path : str
        Path to the original repository.

    Returns
    -------
    str
        Path to the temporary workspace.
    """
    workspace = tempfile.mkdtemp(prefix="code_raptor_ws_")
    try:
        # Use git clone if it's a git repo (preserves history for rollback)
        git_dir = os.path.join(repo_path, ".git")
        if os.path.isdir(git_dir):
            result = subprocess.run(
                [
                    "git",
                    "clone",
                    "--local",
                    "--no-hardlinks",
                    repo_path,
                    workspace + "/repo",
                ],
                capture_output=True,
                text=True,
                timeout=PlatformConfig.GIT_TIMEOUT,
                env=PlatformConfig.get_git_env(),
            )
            if result.returncode == 0:
                actual_ws = os.path.join(workspace, "repo")
                logger.debug(f"Created git workspace: {actual_ws}")
                return actual_ws

        # Fallback: copy the directory
        target = os.path.join(workspace, "repo")
        shutil.copytree(
            repo_path,
            target,
            ignore=shutil.ignore_patterns(
                ".git", "__pycache__", "node_modules", ".venv"
            ),
        )
        logger.debug(f"Created copy workspace: {target}")
        return target

    except Exception as e:
        logger.error(f"Failed to create workspace: {e}")
        shutil.rmtree(workspace, ignore_errors=True)
        raise


def apply_patch(patch_text: str, workspace: str) -> Tuple[bool, str]:
    """Apply a unified diff to a workspace.

    Adapted from autocoder_full/patch_engine.py.

    Parameters
    ----------
    patch_text : str
        The patch in unified diff format.
    workspace : str
        Path to the workspace directory.

    Returns
    -------
    Tuple[bool, str]
        (success, output_message)
    """
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".patch", delete=False) as f:
            f.write(patch_text)
            patch_file = f.name

        result = subprocess.run(
            ["patch", "-p1", "--forward", "-i", patch_file],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
        )
        os.unlink(patch_file)

        if result.returncode == 0:
            logger.debug(f"Patch applied successfully to {workspace}")
            return True, result.stdout

        return False, result.stdout + result.stderr

    except FileNotFoundError:
        return False, "patch command not found (install GNU patch)"
    except Exception as e:
        return False, str(e)


def revert_workspace(workspace: str) -> None:
    """Revert all changes in a workspace.

    Adapted from autocoder_full/patch_engine.py.
    """
    git_dir = os.path.join(workspace, ".git")
    if os.path.isdir(git_dir):
        subprocess.run(
            ["git", "checkout", "--", "."],
            cwd=workspace,
            capture_output=True,
            timeout=PlatformConfig.GIT_TIMEOUT,
        )
        subprocess.run(
            ["git", "clean", "-fd"],
            cwd=workspace,
            capture_output=True,
            timeout=PlatformConfig.GIT_TIMEOUT,
        )
    logger.debug(f"Reverted workspace: {workspace}")


def cleanup_workspace(workspace: str) -> None:
    """Remove a temporary workspace."""
    try:
        shutil.rmtree(workspace, ignore_errors=True)
        logger.debug(f"Cleaned up workspace: {workspace}")
    except Exception as e:
        logger.warning(f"Failed to clean up workspace {workspace}: {e}")
