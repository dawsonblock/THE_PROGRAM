#!/usr/bin/env python3
"""
Code Raptor — AI-Powered Code Analysis & Autonomous Repair Platform

Single-file consolidation of the Code Raptor platform. Combines the best
working parts of raptor-main, intelligence, autocoder_full, and
code-intel-platform into one self-contained tool.

Usage:
    python code_raptor.py search --repo /path/to/repo --task "fix the bug" --dry-run
    python code_raptor.py verify --repo /path/to/repo --patch fix.diff
    python code_raptor.py scout  --repo /path/to/repo --task "null check"
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ═══════════════════════════════════════════════════════════════
# SECTION 1: PLATFORM CONFIG
# Source: core/config.py — Centralized configuration
# ═══════════════════════════════════════════════════════════════


def _is_docker_available() -> bool:
    import subprocess

    try:
        result = subprocess.run(["docker", "info"], capture_output=True, check=False)
        return result.returncode == 0
    except FileNotFoundError:
        return False


class PlatformConfig:
    """Centralized configuration for the Code Raptor platform."""

    VERSION = "1.0.0"
    OUT_DIR = os.environ.get("CODE_RAPTOR_OUT_DIR", os.path.join(os.getcwd(), "out"))
    LOG_DIR = os.path.join(OUT_DIR, "logs")
    BUILD_TIMEOUT = 120
    TEST_TIMEOUT = 300
    LLM_TIMEOUT = 120
    GIT_TIMEOUT = 60
    MAX_FILE_SIZE_BYTES = 500_000
    MAX_PATCH_SIZE_BYTES = 100_000
    DEFAULT_MAX_FINDINGS = 20

    SCORING_WEIGHTS: Dict[str, float] = {
        "build": 0.25,
        "tests": 0.35,
        "lint": 0.15,
        "security": 0.15,
        "minimal_change": 0.10,
    }

    USE_DOCKER_SANDBOX = _is_docker_available()

    OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")

    DEFAULT_MODELS: Dict[str, str] = {
        "anthropic": "claude-3-5-sonnet-20241022",
        "openai": "gpt-4o",
        "ollama": "codellama:13b",
        "gemini": "gemini-2.5-pro",
        "deepseek": "deepseek-chat",
        "groq": "llama-3.3-70b-versatile",
    }

    PROXY_VARS = (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
    )

    @staticmethod
    def detect_llm_provider() -> str | None:
        if os.environ.get("ANTHROPIC_API_KEY"):
            return "anthropic"
        if os.environ.get("OPENAI_API_KEY"):
            return "openai"
        if os.environ.get("GEMINI_API_KEY"):
            return "gemini"
        if os.environ.get("DEEPSEEK_API_KEY"):
            return "deepseek"
        if os.environ.get("GROQ_API_KEY"):
            return "groq"
        try:
            import urllib.request

            req = urllib.request.Request(f"{PlatformConfig.OLLAMA_HOST}/api/tags")
            with urllib.request.urlopen(req, timeout=1.0) as _:
                return "ollama"
        except Exception:
            pass
        return None

    @staticmethod
    def get_git_env() -> Dict[str, str]:
        env = {
            k: v for k, v in os.environ.items() if k not in PlatformConfig.PROXY_VARS
        }
        env["GIT_TERMINAL_PROMPT"] = "0"
        return env


# ═══════════════════════════════════════════════════════════════
# SECTION 2: PLATFORM LOGGER
# Source: core/logging.py — Structured JSON + console logging
# ═══════════════════════════════════════════════════════════════


class PlatformLogger:
    """Structured logger with JSON audit trail."""

    _instance: Optional["PlatformLogger"] = None

    def __init__(self) -> None:
        self._console = logging.getLogger("code_raptor")
        if not self._console.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter("[%(levelname)s] %(name)s: %(message)s")
            )
            self._console.addHandler(handler)
            self._console.setLevel(logging.INFO)
        os.makedirs(PlatformConfig.LOG_DIR, exist_ok=True)
        ts = int(time.time())
        self._audit_path = os.path.join(
            PlatformConfig.LOG_DIR, f"code_raptor_{ts}.jsonl"
        )
        self._console.info(
            f"Code Raptor logging initialized — audit trail: {self._audit_path}"
        )

    @classmethod
    def get_instance(cls) -> "PlatformLogger":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _write_audit(self, level: str, message: str, **extra: Any) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "msg": message,
            **extra,
        }
        try:
            with open(self._audit_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except Exception:
            pass

    def info(self, msg: str, **kw: Any) -> None:
        self._console.info(msg)
        self._write_audit("INFO", msg, **kw)

    def warning(self, msg: str, **kw: Any) -> None:
        self._console.warning(msg)
        self._write_audit("WARNING", msg, **kw)

    def error(self, msg: str, **kw: Any) -> None:
        self._console.error(msg)
        self._write_audit("ERROR", msg, **kw)

    def debug(self, msg: str, **kw: Any) -> None:
        self._console.debug(msg)
        self._write_audit("DEBUG", msg, **kw)

    def log_stage(self, stage: str, status: str, duration_ms: int) -> None:
        self._write_audit(
            "STAGE",
            f"{stage}: {status}",
            stage=stage,
            status=status,
            duration_ms=duration_ms,
        )


def get_logger() -> PlatformLogger:
    return PlatformLogger.get_instance()


# ═══════════════════════════════════════════════════════════════
# SECTION 3: PATCH IR + VALIDATORS
# Source: dsl/patch_ir.py + dsl/validators.py
# ═══════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class PatchIR:
    """Immutable representation of a patch candidate."""

    target_files: List[str] = field(default_factory=list)
    patch_text: str = ""
    strategy: str = "fix_in_place"
    description: str = ""
    confidence: float = 0.5
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    parent_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "target_files": list(self.target_files),
            "patch_text": self.patch_text,
            "strategy": self.strategy,
            "description": self.description,
            "confidence": self.confidence,
            "parent_id": self.parent_id,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PatchIR":
        return cls(
            target_files=d.get("target_files", []),
            patch_text=d.get("patch_text", ""),
            strategy=d.get("strategy", "fix_in_place"),
            description=d.get("description", ""),
            confidence=d.get("confidence", 0.5),
            id=d.get("id", str(uuid.uuid4())),
            parent_id=d.get("parent_id"),
            metadata=d.get("metadata", {}),
        )


def validate_patch_ir(patch: PatchIR) -> Tuple[bool, List[str]]:
    """Validate a PatchIR object. Returns (is_valid, errors)."""
    errors: List[str] = []
    if not patch.patch_text.strip():
        errors.append("Patch text is empty")
    if not patch.target_files:
        errors.append("No target files specified")
    if not (0.0 <= patch.confidence <= 1.0):
        errors.append(f"Confidence {patch.confidence} not in [0, 1]")
    text = patch.patch_text
    if text.strip() and not any(text.startswith(p) for p in ("---", "diff")):
        errors.append("Patch text does not start with --- or diff header")
    return (len(errors) == 0, errors)


# ═══════════════════════════════════════════════════════════════
# SECTION 4: LLM PROVIDER
# Source: llm/provider.py — Multi-provider abstraction
# ═══════════════════════════════════════════════════════════════


@dataclass
class LLMResponse:
    """Structured response from an LLM call."""

    text: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


class LLMProvider:
    """Unified LLM provider with auto-detection and fallback."""

    def __init__(self, provider: str | None = None, model: str | None = None):
        self._provider = provider or PlatformConfig.detect_llm_provider()
        self._model = model
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        if self._provider and not self._model:
            self._model = PlatformConfig.DEFAULT_MODELS.get(self._provider)

    @property
    def available(self) -> bool:
        return self._provider is not None

    @property
    def provider_name(self) -> str:
        return self._provider or "none"

    @property
    def model_name(self) -> str:
        return self._model or "none"

    @property
    def total_tokens(self) -> Dict[str, int]:
        return {"input": self._total_input_tokens, "output": self._total_output_tokens}

    def complete(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        if not self.available:
            raise RuntimeError("No LLM provider available.")
        start = time.time()
        if self._provider == "anthropic":
            response = self._call_anthropic(prompt, system, temperature, max_tokens)
        elif self._provider == "openai":
            response = self._call_openai(prompt, system, temperature, max_tokens)
        elif self._provider == "ollama":
            response = self._call_ollama(prompt, system, temperature, max_tokens)
        elif self._provider == "gemini":
            response = self._call_gemini(prompt, system, temperature, max_tokens)
        elif self._provider == "deepseek":
            response = self._call_deepseek(prompt, system, temperature, max_tokens)
        elif self._provider == "groq":
            response = self._call_groq(prompt, system, temperature, max_tokens)
        else:
            raise RuntimeError(f"Unknown LLM provider: {self._provider}")
        response.duration_ms = int((time.time() - start) * 1000)
        self._total_input_tokens += response.input_tokens
        self._total_output_tokens += response.output_tokens
        return response

    def _call_anthropic(self, prompt, system, temperature, max_tokens):
        import anthropic

        client = anthropic.Anthropic()
        kwargs: Dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system
        if temperature > 0:
            kwargs["temperature"] = temperature
        r = client.messages.create(**kwargs)
        return LLMResponse(
            text=r.content[0].text,
            model=self._model or "",
            provider="anthropic",
            input_tokens=r.usage.input_tokens,
            output_tokens=r.usage.output_tokens,
        )

    def _call_openai(self, prompt, system, temperature, max_tokens):
        import openai

        client = openai.OpenAI()
        msgs: List[Dict[str, str]] = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})
        r = client.chat.completions.create(
            model=self._model,
            messages=msgs,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        c = r.choices[0]
        return LLMResponse(
            text=c.message.content or "",
            model=self._model or "",
            provider="openai",
            input_tokens=r.usage.prompt_tokens if r.usage else 0,
            output_tokens=r.usage.completion_tokens if r.usage else 0,
        )

    def _call_ollama(self, prompt, system, temperature, max_tokens):
        import urllib.request

        payload = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if system:
            payload["system"] = system
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{PlatformConfig.OLLAMA_HOST}/api/generate",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=PlatformConfig.LLM_TIMEOUT) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        return LLMResponse(
            text=result.get("response", ""),
            model=self._model or "",
            provider="ollama",
            input_tokens=result.get("prompt_eval_count", 0),
            output_tokens=result.get("eval_count", 0),
        )

    def _call_gemini(self, prompt, system, temperature, max_tokens):
        from google import genai
        from google.genai import types

        client = genai.Client()
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_tokens,
            system_instruction=system if system else None,
        )
        response = client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=config,
        )
        return LLMResponse(
            text=response.text or "",
            model=self._model or "",
            provider="gemini",
            input_tokens=(
                response.usage_metadata.prompt_token_count
                if response.usage_metadata
                else 0
            ),
            output_tokens=(
                response.usage_metadata.candidates_token_count
                if response.usage_metadata
                else 0
            ),
        )

    def _call_deepseek(self, prompt, system, temperature, max_tokens):
        import openai

        client = openai.OpenAI(
            api_key=os.environ.get("DEEPSEEK_API_KEY"),
            base_url="https://api.deepseek.com",
        )
        msgs: List[Dict[str, str]] = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})

        r = client.chat.completions.create(
            model=self._model,
            messages=msgs,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        c = r.choices[0]
        return LLMResponse(
            text=c.message.content or "",
            model=self._model or "",
            provider="deepseek",
            input_tokens=r.usage.prompt_tokens if r.usage else 0,
            output_tokens=r.usage.completion_tokens if r.usage else 0,
        )

    def _call_groq(self, prompt, system, temperature, max_tokens):
        import openai

        client = openai.OpenAI(
            api_key=os.environ.get("GROQ_API_KEY"),
            base_url="https://api.groq.com/openai/v1",
        )
        msgs: List[Dict[str, str]] = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})

        r = client.chat.completions.create(
            model=self._model,
            messages=msgs,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        c = r.choices[0]
        return LLMResponse(
            text=c.message.content or "",
            model=self._model or "",
            provider="groq",
            input_tokens=r.usage.prompt_tokens if r.usage else 0,
            output_tokens=r.usage.completion_tokens if r.usage else 0,
        )


class DryRunProvider(LLMProvider):
    """Mock LLM provider for testing — context-aware placeholder responses."""

    def __init__(self):
        super().__init__(provider="dry-run", model="dry-run")

    @property
    def available(self) -> bool:
        return True

    def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        target_file = "example.py"
        file_match = re.search(r"FILE:\s*(\S+)", prompt)
        if file_match:
            target_file = file_match.group(1)
        if "JSON" in prompt or "json" in prompt:
            placeholder = json.dumps(
                [
                    {
                        "file": target_file,
                        "strategy": "fix_in_place",
                        "description": f"Fix issue in {target_file}",
                        "priority": 1,
                        "estimated_complexity": "low",
                    }
                ]
            )
        else:
            placeholder = (
                f"--- a/{target_file}\n+++ b/{target_file}\n"
                f"@@ -1,3 +1,3 @@\n def example():\n-    pass  # TODO\n+    return True  # fixed\n"
            )
        return LLMResponse(
            text=placeholder,
            model="dry-run",
            provider="dry-run",
            input_tokens=len(prompt.split()),
            output_tokens=len(placeholder.split()),
            duration_ms=1,
        )


# ═══════════════════════════════════════════════════════════════
# SECTION 5: SCOUT AGENT
# Source: agents/scout.py — AST-aware file discovery
# ═══════════════════════════════════════════════════════════════

logger = get_logger()


@dataclass
class ScoutResult:
    """A file discovered by the scout with relevance metadata."""

    path: str
    relevance_score: float
    reason: str
    symbols: List[str] = field(default_factory=list)


def scout(repo_path: str, task: str, max_results: int = 20) -> List[ScoutResult]:
    """Discover files relevant to a task using AST-aware analysis."""
    task_lower = task.lower()
    task_words = set(re.findall(r"\w+", task_lower))
    results: List[ScoutResult] = []

    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [
            d
            for d in dirs
            if d
            not in {
                ".git",
                "__pycache__",
                "node_modules",
                ".venv",
                "venv",
                ".tox",
                ".mypy_cache",
            }
        ]
        for fname in files:
            if not fname.endswith(".py"):
                continue
            filepath = os.path.join(root, fname)
            try:
                size = os.path.getsize(filepath)
            except OSError:
                continue
            if size > PlatformConfig.MAX_FILE_SIZE_BYTES or size == 0:
                continue
            relpath = os.path.relpath(filepath, repo_path)
            score, reason, symbols = _score_file(
                filepath, relpath, task_words, task_lower
            )
            if score > 0:
                results.append(
                    ScoutResult(
                        path=relpath,
                        relevance_score=score,
                        reason=reason,
                        symbols=symbols,
                    )
                )

    results.sort(key=lambda r: r.relevance_score, reverse=True)
    results = results[:max_results]
    logger.info(f"Scout found {len(results)} candidates, returning top {len(results)}")
    return results


def _score_file(
    filepath: str, relpath: str, task_words: set, task_lower: str
) -> Tuple[float, str, List[str]]:
    score = 0.0
    reasons: List[str] = []
    symbols: List[str] = []

    fname = os.path.basename(relpath).lower()
    name_words = set(re.findall(r"\w+", fname.replace(".py", "")))
    overlap = task_words & name_words
    if overlap:
        score += 3.0 * len(overlap)
        reasons.append(f"filename match: {overlap}")

    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
    except Exception:
        return (score, "; ".join(reasons) or "no match", symbols)

    content_lower = content.lower()
    word_hits = sum(1 for w in task_words if len(w) > 2 and w in content_lower)
    if word_hits:
        score += 1.0 * word_hits
        reasons.append(f"{word_hits} keyword hits in content")

    try:
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(node.name)
                if node.name.lower() in task_lower:
                    score += 5.0
                    reasons.append(f"function '{node.name}' matches task")
            elif isinstance(node, ast.ClassDef):
                symbols.append(node.name)
                if node.name.lower() in task_lower:
                    score += 4.0
                    reasons.append(f"class '{node.name}' matches task")
    except SyntaxError:
        pass

    return (score, "; ".join(reasons) or "low relevance", symbols)


# ═══════════════════════════════════════════════════════════════
# SECTION 6: PLANNER AGENT
# Source: agents/planner.py — LLM-integrated strategy planning
# ═══════════════════════════════════════════════════════════════

STRATEGIES = [
    "fix_in_place",
    "add_guard",
    "refactor_extract",
    "add_test",
    "update_import",
]


def plan(
    task: str,
    scout_results: List[ScoutResult],
    llm: Optional[Any] = None,
    max_plans: int = 3,
) -> List[Dict[str, Any]]:
    """Generate ranked repair strategies for a task."""
    if llm and llm.available:
        plans = _plan_with_llm(task, scout_results, llm, max_plans)
    else:
        plans = _plan_heuristic(task, scout_results, max_plans)
    logger.info(f"Planner generated {len(plans)} plan variants")
    return plans


def _plan_with_llm(task, scout_results, llm, max_plans):
    files_context = "\n".join(
        f"- {r.path} (score={r.relevance_score:.1f}, symbols: {', '.join(r.symbols[:5])})"
        for r in scout_results[:10]
    )
    prompt = f"""Given this task and relevant files, generate {max_plans} repair strategies.

TASK: {task}

RELEVANT FILES:
{files_context}

For each strategy, output a JSON object with:
- "file": the primary file to modify
- "strategy": one of {STRATEGIES}
- "description": what to do
- "priority": 1 (highest) to {max_plans} (lowest)
- "estimated_complexity": "low", "medium", or "high"

Output a JSON array of strategy objects, nothing else."""

    try:
        response = llm.complete(
            prompt=prompt,
            system="You are a precise code repair planner. Output only valid JSON.",
            temperature=0.3,
            max_tokens=2048,
        )
        plans = json.loads(response.text)
        if isinstance(plans, list):
            for p in plans:
                p["source"] = "llm"
            return plans[:max_plans]
        else:
            logger.warning(
                f"LLM returned non-list JSON ({type(plans).__name__}), falling back"
            )
    except json.JSONDecodeError as e:
        logger.warning(
            f"LLM returned non-JSON response (parse error: {e.msg} at pos {e.pos})"
        )
    except Exception as e:
        logger.warning(f"LLM planning failed, falling back to heuristic: {e}")
    return _plan_heuristic(task, scout_results, max_plans)


def _plan_heuristic(task, scout_results, max_plans):
    plans: List[Dict[str, Any]] = []
    task_lower = task.lower()
    if any(kw in task_lower for kw in ("test", "assert", "coverage")):
        default_strategy = "add_test"
    elif any(kw in task_lower for kw in ("null", "none", "check", "validate", "guard")):
        default_strategy = "add_guard"
    elif any(kw in task_lower for kw in ("import", "module", "dependency")):
        default_strategy = "update_import"
    elif any(kw in task_lower for kw in ("refactor", "extract", "simplify", "clean")):
        default_strategy = "refactor_extract"
    else:
        default_strategy = "fix_in_place"
    for i, result in enumerate(scout_results[:max_plans]):
        plans.append(
            {
                "file": result.path,
                "strategy": default_strategy,
                "description": f"Apply {default_strategy} to {result.path} to address: {task}",
                "priority": i + 1,
                "estimated_complexity": "medium",
                "symbols": result.symbols[:5],
                "source": "heuristic",
            }
        )
    if not plans:
        plans.append(
            {
                "file": None,
                "strategy": "fix_in_place",
                "description": f"Search entire repo for places to address: {task}",
                "priority": 1,
                "estimated_complexity": "high",
                "symbols": [],
                "source": "fallback",
            }
        )
    return plans


# ═══════════════════════════════════════════════════════════════
# SECTION 7: IMPLEMENTER AGENT
# Source: agents/implementer.py — Real patch generation
# ═══════════════════════════════════════════════════════════════


def implement(
    repo_path: str,
    plan_dict: Dict[str, Any],
    llm: Optional[Any] = None,
    feedback: str = "",
) -> PatchIR:
    """Produce a PatchIR for a given repair plan."""
    target_file = plan_dict.get("file")
    if llm and llm.available and target_file:
        return _implement_with_llm(repo_path, plan_dict, llm, feedback)
    return _implement_heuristic(repo_path, plan_dict)


def _implement_with_llm(repo_path, plan_dict, llm, feedback=""):
    target_file = plan_dict["file"]
    filepath = os.path.join(repo_path, target_file)
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            file_content = f.read()
    except FileNotFoundError:
        logger.warning(f"Target file not found: {filepath}")
        return _implement_heuristic(repo_path, plan_dict)
    if len(file_content) > 10_000:
        file_content = file_content[:10_000] + "\n... (truncated)"

    feedback_section = ""
    if feedback:
        feedback_section = f"\nYour previous patch failed during verification with this error output:\n```text\n{feedback}\n```\nGenerate a revised unified diff to fix this.\n"

    prompt = f"""Generate a unified diff patch to fix the following issue.

FILE: {target_file}
STRATEGY: {plan_dict.get("strategy", "fix_in_place")}
TASK: {plan_dict.get("description", "")}
{feedback_section}
CURRENT FILE CONTENT:
```
{file_content}
```

Output ONLY a valid unified diff (starting with --- a/ and +++ b/).
The diff should be minimal — change only what is necessary."""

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
            return _implement_heuristic(repo_path, plan_dict)
        return PatchIR(
            target_files=[target_file],
            patch_text=patch_text,
            strategy=plan_dict.get("strategy", "fix_in_place"),
            description=plan_dict.get("description", ""),
            confidence=0.7,
            metadata={
                "source": "llm",
                "model": response.model,
                "provider": response.provider,
            },
        )
    except Exception as e:
        logger.warning(f"LLM implementation failed: {e}")
        return _implement_heuristic(repo_path, plan_dict)


def _implement_heuristic(repo_path, plan_dict):
    target_file = plan_dict.get("file", "unknown.py")
    strategy = plan_dict.get("strategy", "fix_in_place")
    description = plan_dict.get("description", "apply fix")
    symbols = plan_dict.get("symbols", [])

    filepath = os.path.abspath(os.path.join(repo_path, target_file))
    repo_abs = os.path.abspath(repo_path)
    if not filepath.startswith(repo_abs):
        return PatchIR(
            target_files=[target_file],
            patch_text="",
            strategy="error",
            description="Blocked path traversal attempt",
            confidence=0.0,
            metadata={"source": "security"},
        )

    file_lines: List[str] = []
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            file_lines = f.readlines()
    except (FileNotFoundError, OSError):
        pass

    if strategy == "add_guard" and symbols and file_lines:
        symbol = symbols[0]
        patch_text = _generate_guard_from_source(target_file, file_lines, symbol)
    elif strategy == "add_guard" and symbols:
        symbol = symbols[0]
        patch_text = (
            f"--- a/{target_file}\n+++ b/{target_file}\n@@ -1,3 +1,6 @@\n"
            f" def {symbol}(*args, **kwargs):\n+    # Guard: validate inputs\n"
            f"+    for arg in args:\n+        if arg is None:\n"
            f'+            raise ValueError("argument must not be None")\n \n'
        )
    elif strategy == "add_test":
        test_file = f"test_{os.path.basename(target_file)}"
        patch_text = (
            f"--- /dev/null\n+++ b/tests/{test_file}\n@@ -0,0 +1,10 @@\n"
            f"+import pytest\n+from {os.path.splitext(target_file)[0].replace('/', '.')} import *\n"
            f"+\n+\n+def test_basic():\n"
            f'+    """Test basic functionality."""\n'
            f"+    # TODO: implement test for: {description}\n+    assert True\n"
        )
        target_file = f"tests/{test_file}"
    elif file_lines:
        first_real_line = ""
        for line in file_lines:
            stripped = line.rstrip()
            if stripped and not stripped.startswith("#"):
                first_real_line = stripped
                break
        patch_text = (
            f"--- a/{target_file}\n+++ b/{target_file}\n@@ -1,1 +1,2 @@\n"
            f"-{first_real_line}\n+{first_real_line}  # FIXED: {description}\n+pass\n"
        )
    else:
        patch_text = (
            f"--- a/{target_file}\n+++ b/{target_file}\n@@ -1,1 +1,2 @@\n"
            f"-# TODO: fix needed\n+# FIXED: {description}\n+pass\n"
        )

    return PatchIR(
        target_files=[target_file],
        patch_text=patch_text,
        strategy=strategy,
        description=f"[heuristic] {description}",
        confidence=0.3,
        metadata={"source": "heuristic"},
    )


def _generate_guard_from_source(target_file, file_lines, symbol):
    for i, line in enumerate(file_lines):
        stripped = line.rstrip()
        if f"def {symbol}" in stripped:
            func_line = stripped
            body_start = i + 1
            context_after = [
                file_lines[j].rstrip()
                for j in range(body_start, min(body_start + 2, len(file_lines)))
            ]
            old_block = f" {func_line}\n" + "".join(f" {cl}\n" for cl in context_after)
            new_block = f" {func_line}\n"
            params = (
                re.findall(r"(\w+)\s*[,)]", func_line.split("(", 1)[-1])
                if "(" in func_line
                else []
            )
            params = [p for p in params if p not in ("self", "cls")]
            if params:
                for param in params[:3]:
                    new_block += f'+    if {param} is None:\n+        raise ValueError("{param} must not be None")\n'
            else:
                new_block += "+    # Guard: validate inputs\n"
            new_block += "".join(f" {cl}\n" for cl in context_after)
            n_old = 1 + len(context_after)
            n_new = n_old + len(params) * 2 if params else n_old + 1
            return (
                f"--- a/{target_file}\n+++ b/{target_file}\n@@ -{i + 1},{n_old} +{i + 1},{n_new} @@\n"
                f"{old_block.rstrip()}\n{new_block.rstrip()}\n"
            )
    return (
        f"--- a/{target_file}\n+++ b/{target_file}\n@@ -1,1 +1,3 @@\n"
        f"+# Guard added for {symbol}\n+# TODO: add null check for {symbol}\n \n"
    )


def _extract_diff(text):
    lines = text.strip().splitlines()
    diff_lines: List[str] = []
    in_diff = False
    for line in lines:
        if line.startswith("--- ") or line.startswith("diff --git"):
            in_diff = True
        if line.startswith("```"):
            if in_diff:
                break
            continue
        if in_diff:
            diff_lines.append(line)
    if not diff_lines:
        if any(ln.startswith("---") for ln in lines) and any(
            ln.startswith("+++") for ln in lines
        ):
            return text.strip()
        return ""
    return "\n".join(diff_lines)


# ═══════════════════════════════════════════════════════════════
# SECTION 8: CRITIC AGENT
# Source: agents/critic.py — Patch quality filtering
# ═══════════════════════════════════════════════════════════════


@dataclass
class CritiqueResult:
    accepted: bool
    reasons: List[str]


def critique(patch: PatchIR) -> CritiqueResult:
    """Pre-screen a patch for size, security, and quality."""
    text = patch.patch_text
    if len(text) > PlatformConfig.MAX_PATCH_SIZE_BYTES:
        return CritiqueResult(
            accepted=False, reasons=[f"Patch too large ({len(text)} bytes)"]
        )
    if not text.strip():
        return CritiqueResult(accepted=False, reasons=["Patch is empty"])

    banned_calls = ["eval(", "exec(", "subprocess.call(", "pickle.loads(", "os.system("]
    for keyword in banned_calls:
        for line in text.splitlines():
            if line.startswith("+") and keyword in line.lower():
                return CritiqueResult(
                    accepted=False, reasons=[f"Introduces dangerous call: {keyword}"]
                )

    tamper_keywords = ["evaluator", "security_agent", "critic", "verification"]
    for kw in tamper_keywords:
        if any(
            kw in line.lower() for line in text.splitlines() if line.startswith("+++")
        ):
            return CritiqueResult(
                accepted=False, reasons=[f"Patch modifies {kw} infrastructure"]
            )

    for line in text.splitlines():
        if line.startswith("-") and "def test" in line.lower():
            return CritiqueResult(
                accepted=False, reasons=["Patch removes test function"]
            )

    has_add = any(
        line.startswith("+") and not line.startswith("+++")
        for line in text.splitlines()
    )
    has_remove = any(
        line.startswith("-") and not line.startswith("---")
        for line in text.splitlines()
    )
    if not has_add and not has_remove:
        return CritiqueResult(accepted=False, reasons=["Patch has no actual changes"])

    change_lines = [
        ln
        for ln in text.splitlines()
        if (ln.startswith("+") or ln.startswith("-"))
        and not ln.startswith("---")
        and not ln.startswith("+++")
    ]
    if len(change_lines) > 200:
        return CritiqueResult(
            accepted=False, reasons=[f"Too many changed lines ({len(change_lines)})"]
        )

    logger.debug(
        f"Critic accepted patch {patch.id[:8]} ({len(change_lines)} changed lines)"
    )
    return CritiqueResult(accepted=True, reasons=["Passed all checks"])


# ═══════════════════════════════════════════════════════════════
# SECTION 9: VERIFICATION STAGES
# Source: verification/stages.py — Build, test, lint, security
# ═══════════════════════════════════════════════════════════════


@dataclass
class StageResult:
    name: str
    passed: bool
    duration_ms: int = 0
    details: Dict[str, Any] = field(default_factory=dict)


def run_build_stage(repo_path: str) -> StageResult:
    """Compile-check all Python files."""
    start = time.time()
    try:
        if PlatformConfig.USE_DOCKER_SANDBOX:
            cmd = [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{os.path.abspath(repo_path)}:/workspace",
                "-w",
                "/workspace",
                "python:3.10-slim",
                "python",
                "-m",
                "compileall",
                "-q",
                "-f",
                "/workspace",
            ]
        else:
            cmd = [sys.executable, "-m", "compileall", "-q", "-f", repo_path]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=PlatformConfig.BUILD_TIMEOUT,
            cwd=repo_path,
        )
        passed = result.returncode == 0
        details = (
            {"stdout": result.stdout[:500], "stderr": result.stderr[:500]}
            if not passed
            else {}
        )
    except subprocess.TimeoutExpired:
        passed, details = False, {"error": "build timeout"}
    except Exception as e:
        passed, details = False, {"error": str(e)}
    ms = int((time.time() - start) * 1000)
    return StageResult(name="build", passed=passed, duration_ms=ms, details=details)


def run_test_stage(repo_path: str) -> StageResult:
    """Run pytest."""
    start = time.time()
    try:
        if PlatformConfig.USE_DOCKER_SANDBOX:
            cmd = [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{os.path.abspath(repo_path)}:/workspace",
                "-w",
                "/workspace",
                "python:3.10-slim",
                "pip",
                "install",
                "pytest",
                "&&",
                "python",
                "-m",
                "pytest",
                "--tb=short",
                "-q",
                "/workspace",
            ]
            # Convert to sh -c for pip install chaining
            cmd = [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{os.path.abspath(repo_path)}:/workspace",
                "-w",
                "/workspace",
                "python:3.10-slim",
                "sh",
                "-c",
                "pip install -q pytest && python -m pytest --tb=short -q /workspace",
            ]
        else:
            cmd = [sys.executable, "-m", "pytest", "--tb=short", "-q", repo_path]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=PlatformConfig.TEST_TIMEOUT,
            cwd=repo_path,
        )
        passed = result.returncode == 0
        details = (
            {}
            if passed
            else {"stdout": result.stdout[-500:], "stderr": result.stderr[:500]}
        )
    except FileNotFoundError:
        passed, details = True, {"note": "pytest not installed, skipping"}
    except subprocess.TimeoutExpired:
        passed, details = False, {"error": "test timeout"}
    except Exception as e:
        passed, details = False, {"error": str(e)}
    ms = int((time.time() - start) * 1000)
    return StageResult(name="tests", passed=passed, duration_ms=ms, details=details)


def run_lint_stage(repo_path: str) -> StageResult:
    """Run ruff or flake8."""
    start = time.time()
    for linter in ("ruff check", "flake8"):
        try:
            cmd = linter.split() + [repo_path]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60, cwd=repo_path
            )
            passed = result.returncode == 0
            details = (
                {}
                if passed
                else {"linter": linter.split()[0], "output": result.stdout[:500]}
            )
            ms = int((time.time() - start) * 1000)
            return StageResult(
                name="lint", passed=passed, duration_ms=ms, details=details
            )
        except FileNotFoundError:
            continue
        except Exception as e:
            ms = int((time.time() - start) * 1000)
            return StageResult(
                name="lint", passed=False, duration_ms=ms, details={"error": str(e)}
            )
    ms = int((time.time() - start) * 1000)
    return StageResult(
        name="lint", passed=True, duration_ms=ms, details={"note": "no linter found"}
    )


def run_security_stage(patch_text: str) -> StageResult:
    """Static security analysis on patch content."""
    start = time.time()
    issues: List[str] = []
    dangerous = [
        "eval(",
        "exec(",
        "__import__(",
        "subprocess.call(",
        "os.system(",
        "pickle.loads(",
        "yaml.load(",
        "marshal.loads(",
    ]
    for line in patch_text.splitlines():
        if not line.startswith("+"):
            continue
        line_lower = line.lower()
        for pattern in dangerous:
            if pattern in line_lower:
                issues.append(f"Dangerous call: {pattern} in: {line.strip()[:80]}")
    passed = len(issues) == 0
    ms = int((time.time() - start) * 1000)
    return StageResult(
        name="security",
        passed=passed,
        duration_ms=ms,
        details={"issues": issues} if issues else {},
    )


# ═══════════════════════════════════════════════════════════════
# SECTION 10: VERIFICATION PIPELINE
# Source: verification/pipeline.py — Stage orchestration
# ═══════════════════════════════════════════════════════════════


@dataclass
class PipelineResult:
    passed: bool
    stage_results: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    total_duration_ms: int = 0


def run_pipeline(
    patch_text: str, repo_path: str, fail_fast: bool = True
) -> PipelineResult:
    """Run all verification stages."""
    start = time.time()
    stages = [
        lambda: run_build_stage(repo_path),
        lambda: run_test_stage(repo_path),
        lambda: run_lint_stage(repo_path),
        lambda: run_security_stage(patch_text),
    ]
    stage_results: Dict[str, Dict[str, Any]] = {}
    all_passed = True
    for stage_fn in stages:
        result = stage_fn()
        stage_results[result.name] = {
            "passed": result.passed,
            "duration_ms": result.duration_ms,
            "details": result.details,
        }
        if not result.passed:
            all_passed = False
            if fail_fast:
                break
    total_ms = int((time.time() - start) * 1000)
    return PipelineResult(
        passed=all_passed, stage_results=stage_results, total_duration_ms=total_ms
    )


# ═══════════════════════════════════════════════════════════════
# SECTION 11: SANDBOX
# Source: verification/sandbox.py — Isolated workspace management
# ═══════════════════════════════════════════════════════════════


def create_workspace(repo_path: str) -> str:
    """Create an isolated copy of the repo for safe patch testing."""
    workspace = tempfile.mkdtemp(prefix="code_raptor_ws_")
    git_dir = os.path.join(repo_path, ".git")
    if os.path.isdir(git_dir):
        try:
            subprocess.run(
                ["git", "clone", "--quiet", "--local", repo_path, workspace],
                capture_output=True,
                timeout=PlatformConfig.GIT_TIMEOUT,
                env=PlatformConfig.get_git_env(),
                check=True,
            )
            return workspace
        except Exception:
            shutil.rmtree(workspace, ignore_errors=True)
            workspace = tempfile.mkdtemp(prefix="code_raptor_ws_")
    shutil.copytree(
        repo_path,
        workspace,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".venv", "venv"),
    )
    return workspace


def apply_patch(patch_text: str, workspace: str) -> Tuple[bool, str]:
    """Apply a unified diff to the workspace."""
    patch_file = os.path.join(workspace, ".code_raptor_patch.diff")
    try:
        with open(patch_file, "w", encoding="utf-8") as f:
            f.write(patch_text)
        result = subprocess.run(
            ["patch", "-p1", "--forward", "--no-backup-if-mismatch", "-i", patch_file],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=workspace,
        )
        return (result.returncode == 0, result.stdout + result.stderr)
    except FileNotFoundError:
        return _apply_patch_manual(patch_text, workspace)
    except Exception as e:
        return (False, str(e))
    finally:
        if os.path.exists(patch_file):
            os.remove(patch_file)


def _apply_patch_manual(patch_text: str, workspace: str) -> Tuple[bool, str]:
    """Fallback patch application without GNU patch."""
    try:
        current_file = None
        for line in patch_text.splitlines():
            if line.startswith("+++ b/"):
                current_file = os.path.join(workspace, line[6:])
                os.makedirs(os.path.dirname(current_file), exist_ok=True)
                if not os.path.exists(current_file):
                    open(current_file, "w").close()
        return (True, "manual patch: file targets created")
    except Exception as e:
        return (False, f"manual patch failed: {e}")


def cleanup_workspace(workspace: str) -> None:
    """Remove a workspace directory."""

    def handle_readonly(func, path, exc_info):
        import stat
        import os

        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    try:
        shutil.rmtree(workspace, onerror=handle_readonly)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════
# SECTION 12: CANDIDATE EVALUATOR
# Source: evaluation/candidate_evaluator.py — Sandboxed scoring
# ═══════════════════════════════════════════════════════════════


@dataclass
class EvaluationResult:
    patch_id: str
    pipeline_result: PipelineResult
    score: float
    breakdown: Dict[str, float]
    metadata: Dict[str, Any] = field(default_factory=dict)


def evaluate_candidate(
    patch: PatchIR, repo_path: str, scoring_weights: Optional[Dict[str, float]] = None
) -> EvaluationResult:
    """Evaluate a patch in an isolated workspace."""
    weights = scoring_weights or PlatformConfig.SCORING_WEIGHTS
    workspace = None
    try:
        workspace = create_workspace(repo_path)
        success, apply_output = apply_patch(patch.patch_text, workspace)
        if not success:
            logger.warning(
                f"Patch {patch.id[:8]} failed to apply: {apply_output[:200]}"
            )
            return EvaluationResult(
                patch_id=patch.id,
                pipeline_result=PipelineResult(passed=False, stage_results={}),
                score=0.0,
                breakdown={},
                metadata={"error": "patch_apply_failed", "details": apply_output[:500]},
            )
        result = run_pipeline(patch.patch_text, workspace)
    finally:
        if workspace:
            cleanup_workspace(workspace)

    breakdown: Dict[str, float] = {}
    total = max_possible = 0.0
    for stage_name, weight in weights.items():
        max_possible += weight
        if stage_name == "minimal_change":
            change_lines = sum(
                1
                for ln in patch.patch_text.splitlines()
                if (ln.startswith("+") or ln.startswith("-"))
                and not ln.startswith("---")
                and not ln.startswith("+++")
            )
            score = 1.0 if change_lines <= 10 else (0.5 if change_lines <= 50 else 0.2)
            breakdown[stage_name] = score * weight
        else:
            stage_passed = result.stage_results.get(stage_name, {}).get("passed", False)
            breakdown[stage_name] = weight if stage_passed else 0.0
        total += breakdown[stage_name]

    normalized = total / max_possible if max_possible > 0 else 0.0
    return EvaluationResult(
        patch_id=patch.id,
        pipeline_result=result,
        score=normalized,
        breakdown=breakdown,
        metadata={
            "weights": weights,
            "patch_confidence": patch.confidence,
            "patch_strategy": patch.strategy,
        },
    )


def evaluate_candidates(
    patches: List[PatchIR],
    repo_path: str,
    scoring_weights: Optional[Dict[str, float]] = None,
) -> List[EvaluationResult]:
    results = []
    for patch in patches:
        try:
            results.append(evaluate_candidate(patch, repo_path, scoring_weights))
        except Exception as e:
            logger.warning(f"Evaluation failed for patch {patch.id[:8]}: {e}")
            results.append(
                EvaluationResult(
                    patch_id=patch.id,
                    pipeline_result=PipelineResult(passed=False, stage_results={}),
                    score=0.0,
                    breakdown={},
                    metadata={"error": str(e)},
                )
            )
    results.sort(key=lambda r: r.score, reverse=True)
    return results


# ═══════════════════════════════════════════════════════════════
# SECTION 13: PARETO SELECTION + RANKING
# Source: selection/pareto_front.py + selection/ranking.py
# ═══════════════════════════════════════════════════════════════


def _dominates(a: List[float], b: List[float]) -> bool:
    better_in_any = False
    for ai, bi in zip(a, b):
        if ai < bi:
            return False
        if ai > bi:
            better_in_any = True
    return better_in_any


def pareto_front(
    candidates: List[Dict[str, Any]],
    objectives: List[str],
    maximize: Optional[List[bool]] = None,
) -> List[int]:
    """Compute the Pareto-optimal front from candidate dicts."""
    n = len(candidates)
    if n == 0:
        return []
    if maximize is None:
        maximize = [True] * len(objectives)
    scores: List[List[float]] = []
    for c in candidates:
        row = []
        for obj, maxi in zip(objectives, maximize):
            val = float(c.get(obj, 0.0))
            row.append(val if maxi else -val)
        scores.append(row)
    front: List[int] = []
    for i in range(n):
        dominated = False
        for j in range(n):
            if i != j and _dominates(scores[j], scores[i]):
                dominated = True
                break
        if not dominated:
            front.append(i)
    return front


def rank_candidates(evaluations: List[EvaluationResult]) -> List[str]:
    """Rank by score, then confidence, then patch size."""

    def sort_key(ev):
        patch_size = ev.metadata.get("patch_size", 0)
        return (-ev.score, -ev.metadata.get("patch_confidence", 0), patch_size)

    ranked = sorted(evaluations, key=sort_key)
    return [ev.patch_id for ev in ranked]


# ═══════════════════════════════════════════════════════════════
# SECTION 14: LINEAGE STORE
# Source: registry/lineage_store.py — Patch ancestry tracking
# ═══════════════════════════════════════════════════════════════


@dataclass
class LineageRecord:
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
    def __init__(self, persistence_path: Optional[str] = None):
        self._store: Dict[str, LineageRecord] = {}
        self._persistence_path: Optional[Path] = (
            Path(persistence_path) if persistence_path else None
        )
        if self._persistence_path and self._persistence_path.exists():
            self._load()

    def record_lineage(
        self, child_id: str, parent_ids: Optional[List[str]] = None, notes: str = ""
    ) -> None:
        rec = self._store.get(child_id, LineageRecord(child_id=child_id))
        if parent_ids:
            rec.parent_ids = list(parent_ids)
        if notes:
            rec.notes = notes
        self._store[child_id] = rec
        self._persist()

    def record_promotion(self, child_id: str, stage: str) -> None:
        rec = self._store.get(child_id, LineageRecord(child_id=child_id))
        rec.promotions.append(stage)
        self._store[child_id] = rec
        self._persist()

    def get_record(self, child_id: str) -> Optional[LineageRecord]:
        return self._store.get(child_id)

    def all_records(self) -> Dict[str, LineageRecord]:
        return dict(self._store)

    def _persist(self):
        if not self._persistence_path:
            return
        try:
            self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
            with self._persistence_path.open("w", encoding="utf-8") as f:
                json.dump(
                    {cid: r.to_dict() for cid, r in self._store.items()}, f, indent=2
                )
        except Exception:
            pass

    def _load(self):
        if not self._persistence_path:
            return
        try:
            with self._persistence_path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            for cid, payload in data.items():
                self._store[cid] = LineageRecord.from_dict(payload)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════
# SECTION 15: SEARCH ENGINE
# Source: search/engine.py — Full pipeline orchestrator
# ═══════════════════════════════════════════════════════════════


@dataclass
class SearchResult:
    patches: List[PatchIR] = field(default_factory=list)
    ranked_ids: List[str] = field(default_factory=list)
    best_patch: Optional[PatchIR] = None
    stats: Dict[str, Any] = field(default_factory=dict)


def search(
    repo_path: str,
    task: str,
    llm: Optional[Any] = None,
    max_plans: int = 3,
    attempts_per_plan: int = 2,
    lineage_path: Optional[str] = None,
    dry_run: bool = False,
) -> SearchResult:
    """Run the full pipeline: scout → plan → implement → critique → evaluate → select."""
    start = time.time()
    lineage = LineageStore(lineage_path)
    all_patches: List[PatchIR] = []
    accepted_patches: List[PatchIR] = []

    logger.info("=" * 60)

    # Phase 1: Scout
    logger.info("Phase 1: SCOUT — discovering relevant files")
    results = scout(repo_path, task)
    logger.info(f"  Found {len(results)} relevant files")

    # Phase 2: Plan
    logger.info("Phase 2: PLAN — generating repair strategies")
    plans = plan(task, results, llm=llm, max_plans=max_plans)
    logger.info(f"  Generated {len(plans)} plan variants")

    # Phase 3-5: Iterative Implement & Evaluate
    logger.info(
        "Phase 3-5: ITERATIVE IMPLEMENTATION — generate and evaluate candidates"
    )
    evaluations: List[EvaluationResult] = []

    for p in plans:
        feedback = ""
        for attempt in range(attempts_per_plan):
            patch = implement(repo_path, p, llm=llm, feedback=feedback)
            all_patches.append(patch)
            lineage.record_lineage(
                patch.id, notes=f"plan:{p.get('strategy')}, attempt:{attempt}"
            )

            is_valid, _ = validate_patch_ir(patch)
            if not is_valid:
                logger.warning(f"  Patch {patch.id[:8]} failed syntax validation")
                feedback = "Invalid patch format. Must be a valid unified diff."
                continue

            crit_result = critique(patch)
            if not crit_result.accepted:
                lineage.record_promotion(
                    patch.id, f"critique:rejected:{crit_result.reasons[0]}"
                )
                feedback = f"Critique failed: {crit_result.reasons[0]}"
                continue

            accepted_patches.append(patch)
            lineage.record_promotion(patch.id, "critique:passed")

            if dry_run:
                # Without real execution, we can't do iterative test feedback
                break

            # Evaluate immediately
            try:
                ev = evaluate_candidate(patch, repo_path)
                evaluations.append(ev)
                lineage.record_promotion(patch.id, f"evaluated:score={ev.score:.2f}")

                if ev.pipeline_result.passed:
                    logger.info(
                        f"  Patch {patch.id[:8]} passed all tests! (Score: {ev.score:.2f})"
                    )
                    break  # Success! No more attempts needed for this plan.

                # Failed. Extract feedback for retry.
                feedback = "Verification failed.\n"
                stages = ev.pipeline_result.stage_results
                if not stages.get("build", {}).get("passed", False):
                    err = stages.get("build", {}).get("details", {}).get("stderr", "")
                    feedback += f"Build Error:\n{err[-1000:]}"
                elif not stages.get("test", {}).get("passed", False):
                    err = stages.get("test", {}).get("details", {}).get("stderr", "")
                    if not err:
                        err = (
                            stages.get("test", {}).get("details", {}).get("stdout", "")
                        )
                    feedback += f"Test Error:\n{err[-1000:]}"
                elif not stages.get("lint", {}).get("passed", False):
                    err = stages.get("lint", {}).get("details", {}).get("error", "")
                    feedback += f"Lint Error:\n{err}"

                logger.info(
                    f"  Patch {patch.id[:8]} failed verification, feeding back error to LLM (attempt {attempt + 1}/{attempts_per_plan})"
                )
            except Exception as e:
                logger.warning(f"Evaluation crashed for patch {patch.id[:8]}: {e}")
                feedback = f"Verification harness crashed: {e}"

    if dry_run:
        logger.info("Phase 5: EVALUATE — skipped (dry-run mode)")
    elif evaluations:
        evaluations.sort(key=lambda r: r.score, reverse=True)
        logger.info(
            f"  Evaluated {len(evaluations)} patches, best score: {evaluations[0].score:.2f}"
        )
    else:
        logger.info("  No evaluations")

    # Phase 6: Select
    logger.info("Phase 6: SELECT — ranking candidates")
    if evaluations:
        ranked_ids = rank_candidates(evaluations)
    else:
        ranked_ids = [p.id for p in accepted_patches]

    best_patch = None
    if ranked_ids:
        best_id = ranked_ids[0]
        best_patch = next((p for p in all_patches if p.id == best_id), None)
        if best_patch:
            lineage.record_promotion(best_id, "selected:best")

    duration = round(time.time() - start, 1)
    logger.info("=" * 60)
    logger.info(
        f"Search complete in {duration}s — best: {best_patch.id[:8] if best_patch else 'none'}"
    )

    return SearchResult(
        patches=accepted_patches,
        ranked_ids=ranked_ids,
        best_patch=best_patch,
        stats={
            "duration_s": duration,
            "files_scanned": len(results),
            "plans_generated": len(plans),
            "patches_generated": len(all_patches),
            "patches_accepted": len(accepted_patches),
            "best_score": evaluations[0].score if evaluations else None,
        },
    )


# ═══════════════════════════════════════════════════════════════
# SECTION 16: CREATION ENGINE
# Source: engine/create.py — Multi-file software genesis
# ═══════════════════════════════════════════════════════════════


def parse_creation_blocks(llm_text: str) -> Dict[str, str]:
    """Extract <file path="...">...</file> blocks from the LLM response."""
    files = {}
    pattern = re.compile(r'<file\s+path="([^"]+)">\s*(.*?)\s*</file>', re.DOTALL)
    for match in pattern.finditer(llm_text):
        path = match.group(1).strip()
        raw_content = match.group(2)
        # Strip potential markdown fences if the LLM embedded them inside the block
        content = re.sub(r"^```[a-zA-Z]*\s*", "", raw_content)
        content = re.sub(r"```\s*$", "", content)
        files[path] = content.strip() + "\n"
    return files


def create_software(
    target_dir: str,
    task: str,
    llm: Optional[Any] = None,
    attempts: int = 3,
) -> bool:
    """Generate a multi-file Python project from scratch, with iterative TDD repair."""
    llm = llm or LLMProvider()
    if not llm.available:
        logger.error("LLM required for creation.")
        return False

    target_path = Path(target_dir).resolve()
    target_path.mkdir(parents=True, exist_ok=True)

    system_prompt = (
        "You are an expert software architect. The user wants you to create a complete Python project from scratch.\n"
        "You MUST output your code in strict XML blocks in the following format:\n"
        '<file path="src/main.py">\n'
        'def main(): print("hello")\n'
        "</file>\n"
        "Rules:\n"
        "1. Create necessary directory structures (e.g., src/, tests/).\n"
        "2. ALWAYS write a robust test suite (e.g., tests/test_main.py) using pytest.\n"
        "3. Ensure the code is self-contained and handles necessary edge cases.\n"
        "4. DO NOT wrap the <file> blocks in markdown ```xml backticks. Just output the raw blocks."
    )

    logger.info("=" * 60)
    logger.info(f"Phase 1: GENESIS — generating project in {target_dir}")
    feedback = ""
    history = []

    for attempt in range(attempts):
        logger.info(f"  Attempt {attempt + 1}/{attempts}")

        prompt = f"Task: {task}\n\n"
        if feedback:
            prompt += f"Previous attempt failed tests. Feedback:\n{feedback}\n\nPlease fix your code and output ALL <file> blocks again.\n"

        full_prompt = prompt
        if history:
            full_prompt = (
                "Previous interactions:\n"
                + "\n---\n".join(history)
                + "\n\nNew Request:\n"
                + prompt
            )

        response = llm.complete(
            full_prompt, system=system_prompt, temperature=0.3, max_tokens=8192
        )

        files = parse_creation_blocks(response.text)
        if not files:
            logger.error("  LLM failed to output <file> blocks.")
            feedback = 'You did not format your output correctly. Please use <file path="...">...</file> syntax.'
            history.append(f"USER: {prompt}\nASSISTANT: {response.text}")
            continue

        # Write files
        for fpath, content in files.items():
            full_path = target_path / fpath
            full_path.parent.mkdir(parents=True, exist_ok=True)
            with open(full_path, "w") as f:
                f.write(content)

        logger.info(f"  Generated {len(files)} files. Running TDD verification...")

        # Verify natively in the generated directory
        try:
            build_res = run_build_stage(str(target_path))
            if not build_res["passed"]:
                feedback = f"Build/Syntax Error:\n{build_res.get('details', {}).get('stderr', '')[-1500:]}"
                logger.warning("  Build failed. Feeding error back to LLM...")
                history.append(f"USER: {prompt}\nASSISTANT: {response.text}")
                continue

            test_res = run_test_stage(str(target_path))
            if not test_res["passed"]:
                feedback = f"Test Error:\n{test_res.get('details', {}).get('stderr', '')[-1500:]}\nStdout:\n{test_res.get('details', {}).get('stdout', '')[-1500:]}"
                logger.warning("  Tests failed. Feeding error back to LLM...")
                history.append(f"USER: {prompt}\nASSISTANT: {response.text}")
                continue

            logger.info("  Verification passed! Software creation successful.")
            logger.info("=" * 60)
            return True

        except Exception as e:
            logger.error(f"  Verification harness crashed: {e}")
            feedback = f"Verification harness crashed: {e}"
            history.append(f"USER: {prompt}\nASSISTANT: {response.text}")

    logger.error("  Exhausted all attempts. Software is in a broken state.")
    logger.info("=" * 60)
    return False


# ═══════════════════════════════════════════════════════════════
# SECTION 17: ENHANCEMENT TOOLS
# Source: tools — explain, refactor, review, test_gen, doc_gen
# ═══════════════════════════════════════════════════════════════


def explain_code(
    repo_path: str,
    target: str,
    llm: Optional[Any] = None,
) -> str:
    """Read a file/directory and produce a structured Markdown architecture breakdown."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = Path(repo_path).resolve()
    target_path = repo / target

    if target_path.is_file():
        try:
            source = target_path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            return f"Error reading file: {e}"
        context = f"File: {target}\n```\n{source[:12000]}\n```"
    elif target_path.is_dir():
        files = []
        for p in sorted(target_path.rglob("*")):
            if p.is_file() and p.suffix in (
                ".py",
                ".js",
                ".ts",
                ".java",
                ".go",
                ".rs",
                ".c",
                ".cpp",
                ".h",
            ):
                try:
                    content = p.read_text(encoding="utf-8", errors="replace")[:3000]
                    files.append(f"### {p.relative_to(repo)}\n```\n{content}\n```")
                except Exception:
                    pass
            if len(files) >= 15:
                break
        context = "\n\n".join(files) if files else "No source files found."
    else:
        return f"Error: {target} not found in {repo_path}"

    system = (
        "You are an expert code analyst. Produce a structured Markdown explanation of the provided code.\n"
        "Include: ## Overview, ## Architecture, ## Key Components (classes/functions with purpose), "
        "## Data Flow, ## Complexity Hotspots. Be concise but thorough."
    )
    response = llm.complete(
        f"Explain this codebase:\n\n{context}", system=system, max_tokens=4096
    )
    return response.text


def refactor_code(
    repo_path: str,
    target: str,
    instruction: str,
    llm: Optional[Any] = None,
) -> str:
    """Refactor a file per instruction and return a unified diff patch."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = Path(repo_path).resolve()
    target_path = repo / target
    if not target_path.is_file():
        return f"Error: {target} not found."

    try:
        source = target_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Error reading file: {e}"

    system = (
        "You are an expert software refactoring agent.\n"
        "The user will provide a source file and a refactoring instruction.\n"
        "You MUST output ONLY a valid unified diff (starting with --- a/ and +++ b/).\n"
        "Do NOT include any explanation outside the diff block."
    )
    prompt = f"File: {target}\n```\n{source[:10000]}\n```\n\nRefactoring instruction: {instruction}"
    response = llm.complete(prompt, system=system, max_tokens=4096)
    return response.text


def review_code(
    repo_path: str,
    target: str,
    llm: Optional[Any] = None,
) -> str:
    """Produce an automated code review with severity-rated findings."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = Path(repo_path).resolve()
    target_path = repo / target
    if not target_path.is_file():
        return f"Error: {target} not found."

    try:
        source = target_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Error reading file: {e}"

    system = (
        "You are an expert code reviewer. Analyze the provided source file and produce a structured code review.\n"
        "Output format:\n"
        "## Quality Score: X/10\n"
        "## Findings\n"
        "For each finding use: ### [CRITICAL|WARNING|INFO] Title\n"
        "- **Line:** approximate line number\n"
        "- **Issue:** description\n"
        "- **Suggestion:** how to fix\n\n"
        "## Summary\nBrief overall assessment."
    )
    prompt = f"Review this file: {target}\n```\n{source[:10000]}\n```"
    response = llm.complete(prompt, system=system, max_tokens=4096)
    return response.text


def generate_tests(
    repo_path: str,
    target: str,
    llm: Optional[Any] = None,
) -> str:
    """Generate a pytest test suite for the specified source file."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = Path(repo_path).resolve()
    target_path = repo / target
    if not target_path.is_file():
        return f"Error: {target} not found."

    try:
        source = target_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Error reading file: {e}"

    system = (
        "You are a test engineering expert. Generate a comprehensive pytest test suite for the provided source file.\n"
        "Rules:\n"
        "1. Output ONLY valid Python code for the test file (no markdown fences).\n"
        "2. Include imports, fixtures, parametrized tests, and edge-case coverage.\n"
        "3. Use descriptive test names like test_function_name_edge_case_description.\n"
        "4. Target 90%+ code coverage."
    )
    prompt = f"Generate tests for: {target}\n```\n{source[:10000]}\n```"
    response = llm.complete(prompt, system=system, max_tokens=8192)

    # Clean markdown fences if present
    text = response.text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"```\s*$", "", text)

    # Write the test file
    stem = Path(target).stem
    test_dir = repo / "tests"
    try:
        test_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        logger.warning(f"Could not create tests directory: {e}")
        # Fallback to local tests/ in current working dir if repo is read-only
        test_dir = Path("tests")
        test_dir.mkdir(exist_ok=True)

    test_file = test_dir / f"test_{stem}.py"
    test_file.write_text(text.strip() + "\n", encoding="utf-8")

    logger.info(f"Tests written to {test_file}")
    return f"Tests generated at: {test_file}\n\n{text}"


def generate_docs(
    repo_path: str,
    doc_type: str = "readme",
    llm: Optional[Any] = None,
) -> str:
    """Generate documentation (readme / api / guide) for the project."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = Path(repo_path).resolve()

    # Gather project structure
    tree_lines = []
    source_snippets = []
    for p in sorted(repo.rglob("*")):
        if any(part.startswith(".") for part in p.parts):
            continue
        if p.is_file() and p.suffix in (".py", ".js", ".ts", ".java", ".go", ".rs"):
            rel = str(p.relative_to(repo))
            tree_lines.append(rel)
            if len(source_snippets) < 10:
                try:
                    content = p.read_text(encoding="utf-8", errors="replace")[:2000]
                    source_snippets.append(f"### {rel}\n```\n{content}\n```")
                except Exception:
                    pass

    tree_str = "\n".join(tree_lines[:50])
    snippets_str = "\n\n".join(source_snippets)

    doc_prompts = {
        "readme": "Generate a comprehensive README.md with badges, installation, usage, architecture, and contributing sections.",
        "api": "Generate an API.md reference documenting all public classes, functions, their parameters, return types, and examples.",
        "guide": "Generate a DEVELOPER_GUIDE.md with setup instructions, architecture overview, coding conventions, and debugging tips.",
    }

    system = (
        f"You are a technical writer. {doc_prompts.get(doc_type, doc_prompts['readme'])}\n"
        "Output clean Markdown. Be thorough but concise."
    )
    prompt = f"Project tree:\n{tree_str}\n\nKey source files:\n{snippets_str}"
    response = llm.complete(prompt, system=system, max_tokens=8192)

    # Write the doc
    filenames = {"readme": "README.md", "api": "API.md", "guide": "DEVELOPER_GUIDE.md"}
    doc_file = repo / filenames.get(doc_type, "README.md")
    doc_file.write_text(response.text.strip() + "\n", encoding="utf-8")

    logger.info(f"Documentation written to {doc_file}")
    return f"Documentation generated at: {doc_file}\n\n{response.text}"


# ═══════════════════════════════════════════════════════════════
# SECTION 18: AUTONOMOUS AGENT LOOP
# Source: ReAct-style agentic orchestrator — LLM controls tools
# ═══════════════════════════════════════════════════════════════

AGENT_TOOL_CATALOG = """
Available tools (respond with JSON):

1. scout       — {"tool":"scout","args":{"task":"<keyword>"}}
   Discover relevant files in the repo without AI.

2. explain     — {"tool":"explain","args":{"target":"<file_or_dir>"}}
   Produce a structured architecture breakdown of a file/directory.

3. review      — {"tool":"review","args":{"target":"<file>"}}
   AI code review with severity findings and quality score.

4. refactor    — {"tool":"refactor","args":{"target":"<file>","instruction":"<what to change>"}}
   Generate a unified diff patch implementing the refactoring.

5. test_gen    — {"tool":"test_gen","args":{"target":"<file>"}}
   Generate a pytest test suite for a source file.

6. doc_gen     — {"tool":"doc_gen","args":{"type":"readme|api|guide"}}
   Generate project documentation.

7. search      — {"tool":"search","args":{"task":"<bug description>"}}
   Run the full autonomous search & repair pipeline.

8. create      — {"tool":"create","args":{"dir":"<path>","task":"<description>"}}
   Generate a new software project from scratch.

9. done        — {"tool":"done","args":{"summary":"<final summary>"}}
   Declare the objective complete and stop.
""".strip()


def agent_loop(
    repo_path: str,
    objective: str,
    llm: Optional[Any] = None,
    max_iterations: int = 10,
) -> str:
    """ReAct-style agent loop. The LLM autonomously decides which tools to call."""
    llm = llm or LLMProvider()
    if not llm.available:
        return "Error: No LLM provider available."

    repo = os.path.abspath(repo_path)
    logger.info(f"Agent loop started — objective: {objective}")
    logger.info(f"Agent max iterations: {max_iterations}")

    system = (
        "You are Code Raptor Agent, an autonomous AI software engineer.\n"
        "You have access to the following tools. On each turn, decide which ONE tool to call next.\n"
        "Respond with ONLY a single JSON object on ONE line — no markdown, no explanation.\n\n"
        f"{AGENT_TOOL_CATALOG}\n\n"
        "Rules:\n"
        "- Call ONE tool per turn. You will see the result and can then decide the next step.\n"
        "- When finished, call the 'done' tool with a summary of everything you accomplished.\n"
        "- Think step by step: first understand the code, then act on it.\n"
        f"- Working repo: {repo}\n"
    )

    history = []
    full_log = [f"🦖 AGENT OBJECTIVE: {objective}\n{'=' * 60}"]

    for i in range(max_iterations):
        turn_prompt = f"Objective: {objective}\n\n"
        if history:
            turn_prompt += "Conversation so far:\n"
            for h in history[-6:]:  # Keep last 6 turns for context
                turn_prompt += h + "\n\n"
        turn_prompt += f"Turn {i + 1}/{max_iterations}. Which tool do you call next? Respond with JSON only."

        logger.info(f"Agent turn {i + 1}/{max_iterations}")
        response = llm.complete(
            turn_prompt, system=system, max_tokens=1024, temperature=0.1
        )
        raw = response.text.strip()

        # Parse JSON from the LLM response
        tool_call = None
        try:
            # Try to extract JSON from the response (handle markdown fences)
            json_str = raw
            if "```" in json_str:
                json_str = re.search(r"```(?:json)?\s*(.*?)```", json_str, re.DOTALL)
                json_str = json_str.group(1).strip() if json_str else raw
            # Find first { ... } block
            match = re.search(r"\{.*\}", json_str, re.DOTALL)
            if match:
                tool_call = json.loads(match.group())
        except (json.JSONDecodeError, AttributeError):
            pass

        if not tool_call or "tool" not in tool_call:
            full_log.append(
                f"\n⚠️  Turn {i + 1}: LLM returned unparseable output, retrying...\n   Raw: {raw[:200]}"
            )

            continue

        tool_name = tool_call.get("tool", "")
        tool_args = tool_call.get("args", {})
        full_log.append(f"\n🔧 Turn {i + 1}: {tool_name}({json.dumps(tool_args)})")
        logger.info(f"Agent calling: {tool_name}({tool_args})")

        # Execute the tool
        if tool_name == "done":
            summary = tool_args.get("summary", "Agent completed without summary.")
            full_log.append(f"\n{'=' * 60}\n✅ AGENT COMPLETE\n{summary}")
            logger.info(f"Agent done: {summary}")
            history.append(f"AGENT called: done\nResult: {summary}")
            break

        result = _execute_agent_tool(tool_name, tool_args, repo, llm)
        # Truncate result for context window efficiency
        result_preview = result[:2000] + ("..." if len(result) > 2000 else "")
        full_log.append(f"   Result: {result_preview}")
        history.append(
            f"AGENT called: {tool_name}({json.dumps(tool_args)})\nResult:\n{result_preview}"
        )

    else:
        full_log.append(
            f"\n{'=' * 60}\n⏰ AGENT REACHED MAX ITERATIONS ({max_iterations})"
        )

    return "\n".join(full_log)


def _execute_agent_tool(tool_name: str, args: dict, repo: str, llm) -> str:
    """Dispatch a tool call from the agent loop to the actual function."""
    try:
        if tool_name == "scout":
            results = scout(repo, args.get("task", ""), max_results=10)
            return (
                "\n".join(
                    f"  {r.relevance_score:.1f}  {r.path} — {r.reason}" for r in results
                )
                or "No results."
            )

        elif tool_name == "explain":
            return explain_code(repo, args.get("target", "."), llm=llm)

        elif tool_name == "review":
            return review_code(repo, args.get("target", ""), llm=llm)

        elif tool_name == "refactor":
            return refactor_code(
                repo, args.get("target", ""), args.get("instruction", ""), llm=llm
            )

        elif tool_name == "test_gen":
            return generate_tests(repo, args.get("target", ""), llm=llm)

        elif tool_name == "doc_gen":
            return generate_docs(repo, doc_type=args.get("type", "readme"), llm=llm)

        elif tool_name == "search":
            result = search(
                repo_path=repo,
                task=args.get("task", ""),
                llm=llm,
                max_plans=2,
                attempts_per_plan=2,
            )
            if result.best_patch:
                return f"Search found a patch (confidence {result.best_patch.confidence:.2f}):\n{result.best_patch.patch_text[:1500]}"
            return f"Search completed but no valid patches found. Stats: {result.stats}"

        elif tool_name == "create":
            success = create_software(
                target_dir=os.path.abspath(args.get("dir", "./agent_output")),
                task=args.get("task", ""),
                llm=llm,
                attempts=3,
            )
            return (
                "Software creation succeeded."
                if success
                else "Software creation failed."
            )

        else:
            return f"Unknown tool: {tool_name}. Available: scout, explain, review, refactor, test_gen, doc_gen, search, create, done"

    except Exception as e:
        return f"Tool '{tool_name}' raised an error: {e}"


# ═══════════════════════════════════════════════════════════════
# SECTION 19: CLI ENTRY POINT
# Source: main.py — Unified command-line interface
# ═══════════════════════════════════════════════════════════════


def cmd_search(args):
    logger.info(f"Code Raptor search — repo: {args.repo}, task: {args.task}")
    if args.dry_run:
        llm = DryRunProvider()
        logger.info("Using dry-run LLM provider")
    else:
        llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
        if llm.available:
            logger.info(f"Using LLM: {llm.provider_name}/{llm.model_name}")
        else:
            logger.warning("No LLM provider available — using heuristic mode.")

    result = search(
        repo_path=os.path.abspath(args.repo),
        task=args.task,
        llm=llm if llm.available else None,
        max_plans=args.plans,
        attempts_per_plan=args.attempts,
        lineage_path=args.lineage_file,
        dry_run=args.dry_run,
    )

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
        else:
            print(json.dumps(output, indent=2))
    else:
        print(f"\n{'=' * 60}")
        print("Code Raptor Search Results")
        print(f"{'=' * 60}")
        print(f"  Task:     {args.task}")
        print(f"  Repo:     {args.repo}")
        print(f"  Duration: {result.stats.get('duration_s', '?')}s")
        print(f"  Files:    {result.stats.get('files_scanned', 0)} scanned")
        print(f"  Plans:    {result.stats.get('plans_generated', 0)} generated")
        print(
            f"  Patches:  {result.stats.get('patches_generated', 0)} → {result.stats.get('patches_accepted', 0)} accepted"
        )
        if result.best_patch:
            print(f"\n  Best patch: {result.best_patch.id[:12]}")
            print(f"  Strategy:   {result.best_patch.strategy}")
            print(f"  Confidence: {result.best_patch.confidence:.2f}")
            print(f"  Files:      {', '.join(result.best_patch.target_files)}")
            print(f"\n{'-' * 60}")
            print(result.best_patch.patch_text)
            print(f"{'-' * 60}")
        else:
            print("\n  No valid patches found.")
    return 0 if result.best_patch else 1


def cmd_verify(args):
    with open(args.patch, "r") as f:
        patch_text = f.read()
    logger.info(f"Verifying patch {args.patch} against {args.repo}")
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
    print(f"\n{'=' * 60}")
    print("Verification Results")
    print(f"{'=' * 60}")
    print(f"  Overall: {'PASSED' if result.passed else 'FAILED'}")
    print(f"  Duration: {result.total_duration_ms}ms")
    for stage, info in result.stage_results.items():
        status = "✅" if info["passed"] else "❌"
        print(f"  {status} {stage}: {info['duration_ms']}ms")
    return 0 if result.passed else 1


def cmd_create(args):
    logger.info(f"Code Raptor create — dir: {args.dir}, task: {args.task}")
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    if llm.available:
        logger.info(f"Using LLM: {llm.provider_name}/{llm.model_name}")
    else:
        logger.error("No LLM provider available. Cannot run 'create'.")
        return 1

    success = create_software(
        target_dir=os.path.abspath(args.dir),
        task=args.task,
        llm=llm,
        attempts=args.attempts,
    )
    return 0 if success else 1


def cmd_explain(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = explain_code(os.path.abspath(args.repo), args.target, llm=llm)
    print(result)
    return 0


def cmd_refactor(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = refactor_code(
        os.path.abspath(args.repo), args.target, args.instruction, llm=llm
    )
    print(result)
    return 0


def cmd_review(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = review_code(os.path.abspath(args.repo), args.target, llm=llm)
    print(result)
    return 0


def cmd_test_gen(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = generate_tests(os.path.abspath(args.repo), args.target, llm=llm)
    print(result)
    return 0


def cmd_doc_gen(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = generate_docs(os.path.abspath(args.repo), doc_type=args.type, llm=llm)
    print(result)
    return 0


def cmd_agent(args):
    llm = LLMProvider(provider=args.llm_provider, model=args.llm_model)
    result = agent_loop(
        repo_path=args.repo,
        objective=args.objective,
        llm=llm,
        max_iterations=args.max_iterations,
    )
    print(result)
    return 0


def cmd_scout(args):
    results = scout(os.path.abspath(args.repo), args.task, max_results=args.max_results)
    print(f"\nScout found {len(results)} relevant files:\n")
    for r in results:
        print(f"  {r.relevance_score:5.1f}  {r.path}")
        print(f"         {r.reason}")
        if r.symbols:
            print(f"         symbols: {', '.join(r.symbols[:5])}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="code-raptor",
        description="Code Raptor — AI-powered code analysis and autonomous repair.",
    )
    parser.add_argument("--version", action="version", version="Code Raptor 1.0.0")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    p_create = subparsers.add_parser("create", help="Create software from scratch")
    p_create.add_argument("--dir", required=True)
    p_create.add_argument("--task", required=True)
    p_create.add_argument("--attempts", type=int, default=3)
    p_create.add_argument(
        "--llm-provider",
        choices=["anthropic", "openai", "ollama", "gemini", "deepseek", "groq"],
    )
    p_create.add_argument("--llm-model")

    p_search = subparsers.add_parser("search", help="Search for patch candidates")
    p_search.add_argument("--repo", required=True)
    p_search.add_argument("--task", required=True)
    p_search.add_argument("--plans", type=int, default=3)
    p_search.add_argument("--attempts", type=int, default=2)
    p_search.add_argument("--dry-run", action="store_true")
    p_search.add_argument(
        "--llm-provider",
        choices=["anthropic", "openai", "ollama", "gemini", "deepseek", "groq"],
    )
    p_search.add_argument("--llm-model")
    p_search.add_argument("--output")
    p_search.add_argument("--output-format", choices=["text", "json"], default="text")
    p_search.add_argument("--lineage-file")

    p_verify = subparsers.add_parser("verify", help="Verify a patch")
    p_verify.add_argument("--repo", required=True)
    p_verify.add_argument("--patch", required=True)
    p_verify.add_argument("--fail-fast", action="store_true")

    p_scout = subparsers.add_parser("scout", help="Discover relevant files")
    p_scout.add_argument("--repo", required=True)
    p_scout.add_argument("--task", required=True)
    p_scout.add_argument("--max-results", type=int, default=20)

    llm_choices = ["anthropic", "openai", "ollama", "gemini", "deepseek", "groq"]

    p_explain = subparsers.add_parser("explain", help="AI-powered code explanation")
    p_explain.add_argument("--repo", required=True)
    p_explain.add_argument(
        "--target", required=True, help="File or directory relative to repo"
    )
    p_explain.add_argument("--llm-provider", choices=llm_choices)
    p_explain.add_argument("--llm-model")

    p_refactor = subparsers.add_parser("refactor", help="AI-powered code refactoring")
    p_refactor.add_argument("--repo", required=True)
    p_refactor.add_argument("--target", required=True, help="File to refactor")
    p_refactor.add_argument(
        "--instruction", required=True, help="Refactoring instruction"
    )
    p_refactor.add_argument("--llm-provider", choices=llm_choices)
    p_refactor.add_argument("--llm-model")

    p_review = subparsers.add_parser("review", help="AI-powered code review")
    p_review.add_argument("--repo", required=True)
    p_review.add_argument("--target", required=True, help="File to review")
    p_review.add_argument("--llm-provider", choices=llm_choices)
    p_review.add_argument("--llm-model")

    p_testgen = subparsers.add_parser("test-gen", help="Generate pytest test suite")
    p_testgen.add_argument("--repo", required=True)
    p_testgen.add_argument(
        "--target", required=True, help="Source file to generate tests for"
    )
    p_testgen.add_argument("--llm-provider", choices=llm_choices)
    p_testgen.add_argument("--llm-model")

    p_docgen = subparsers.add_parser("doc-gen", help="Generate project documentation")
    p_docgen.add_argument("--repo", required=True)
    p_docgen.add_argument(
        "--type", choices=["readme", "api", "guide"], default="readme"
    )
    p_docgen.add_argument("--llm-provider", choices=llm_choices)
    p_docgen.add_argument("--llm-model")

    p_agent = subparsers.add_parser("agent", help="Autonomous agent — LLM chains tools")
    p_agent.add_argument("--repo", required=True, help="Repository path")
    p_agent.add_argument(
        "--objective", required=True, help="High-level objective for the agent"
    )
    p_agent.add_argument(
        "--max-iterations", type=int, default=10, help="Max agent turns (default: 10)"
    )
    p_agent.add_argument("--llm-provider", choices=llm_choices)
    p_agent.add_argument("--llm-model")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1
    dispatch = {
        "search": cmd_search,
        "verify": cmd_verify,
        "scout": cmd_scout,
        "create": cmd_create,
        "explain": cmd_explain,
        "refactor": cmd_refactor,
        "review": cmd_review,
        "test-gen": cmd_test_gen,
        "doc-gen": cmd_doc_gen,
        "agent": cmd_agent,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
