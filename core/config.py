#!/usr/bin/env python3
"""
Code Raptor — Centralized Configuration

Adapted from raptor-main/core/config.py (Gadi Evron et al., MIT License).
Provides centralized configuration management for the combined platform,
including paths, timeouts, limits, LLM provider settings, and workspace config.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class PlatformConfig:
    """Centralized configuration for the Code Raptor platform."""

    # Version
    VERSION = "1.0.0"

    # Path Configuration
    REPO_ROOT = Path(__file__).resolve().parent.parent
    BASE_OUT_DIR = REPO_ROOT / "out"

    # Timeout Configuration (seconds)
    DEFAULT_TIMEOUT = 1800  # 30 minutes
    SUBPROCESS_TIMEOUT = 300  # 5 minutes per subprocess
    LLM_TIMEOUT = 120  # 2 minutes per LLM call
    BUILD_TIMEOUT = 600  # 10 minutes for builds
    TEST_TIMEOUT = 600  # 10 minutes for test suites
    GIT_TIMEOUT = 60  # 1 minute for git operations

    # Resource Limits
    MAX_PATCH_SIZE_BYTES = 50_000  # 50KB max patch size
    MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MiB max file read
    MAX_CANDIDATES_PER_SEARCH = 20  # max patch candidates per run

    # Agent Pipeline Defaults
    DEFAULT_PLANS = 3  # number of plan variants to generate
    DEFAULT_ATTEMPTS_PER_PLAN = 2  # attempts per plan
    DEFAULT_MAX_FINDINGS = 10  # max findings to process

    # Scoring Weights (correctness, security, style, minimal_change)
    SCORING_WEIGHTS = {
        "build": 3.0,
        "tests": 5.0,
        "security": 4.0,
        "lint": 1.0,
        "minimal_change": 2.0,
    }

    # LLM Provider Configuration
    OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")

    # Supported LLM providers (auto-detected from env vars)
    LLM_PROVIDER_ENV_KEYS = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
        "ollama": "OLLAMA_HOST",
    }

    # Default models per provider
    DEFAULT_MODELS = {
        "anthropic": "claude-sonnet-4-20250514",
        "openai": "gpt-4o",
        "ollama": "codellama:13b",
    }

    # Proxy variables to strip for security (from raptor-main)
    PROXY_ENV_VARS = [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
    ]

    # Git Configuration
    GIT_ENV_VARS = {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "true",
    }

    # Logging Configuration
    LOG_DIR = BASE_OUT_DIR / "logs"
    LOG_FORMAT_CONSOLE = "[%(levelname)s] %(module)s: %(message)s"
    LOG_FORMAT_FILE = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

    # Environment Variables
    ENV_OUT_DIR = "CODE_RAPTOR_OUT_DIR"

    @staticmethod
    def get_out_dir() -> Path:
        """Resolve the output directory, honoring CODE_RAPTOR_OUT_DIR env var."""
        base = os.environ.get(PlatformConfig.ENV_OUT_DIR)
        return Path(base).resolve() if base else PlatformConfig.BASE_OUT_DIR

    @staticmethod
    def get_safe_env() -> dict:
        """Create a safe environment dict with proxy variables removed."""
        env = os.environ.copy()
        for var in PlatformConfig.PROXY_ENV_VARS:
            env.pop(var, None)
        env["PYTHONUNBUFFERED"] = "1"
        return env

    @staticmethod
    def get_git_env() -> dict:
        """Create environment for safe git operations."""
        env = PlatformConfig.get_safe_env()
        env.update(PlatformConfig.GIT_ENV_VARS)
        return env

    @staticmethod
    def detect_llm_provider() -> str | None:
        """Auto-detect the best available LLM provider from env vars."""
        for provider, env_key in PlatformConfig.LLM_PROVIDER_ENV_KEYS.items():
            if provider == "ollama":
                continue  # check last
            if os.environ.get(env_key):
                return provider
        # Check Ollama availability
        try:
            import urllib.request

            req = urllib.request.Request(
                f"{PlatformConfig.OLLAMA_HOST}/api/tags", method="GET"
            )
            with urllib.request.urlopen(req, timeout=2):
                return "ollama"
        except Exception:
            pass
        return None

    @staticmethod
    def ensure_directories() -> None:
        """Create all required directories if they don't exist."""
        directories = [
            PlatformConfig.BASE_OUT_DIR,
            PlatformConfig.LOG_DIR,
        ]
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
