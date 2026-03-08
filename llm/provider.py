"""
provider.py — Multi-Provider LLM Abstraction

Adapted from raptor-main's LLM integration pattern. Provides a unified
interface to Anthropic, OpenAI, and Ollama with auto-detection from
environment variables, token tracking, and graceful degradation.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List

from core.config import PlatformConfig
from core.logging import get_logger

logger = get_logger()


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
    """Unified LLM provider with auto-detection and fallback.

    Usage::

        provider = LLMProvider()
        if provider.available:
            response = provider.complete(
                system="You are a code repair agent.",
                prompt="Fix the null pointer in this function: ...",
            )
            print(response.text)
    """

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
        return {
            "input": self._total_input_tokens,
            "output": self._total_output_tokens,
        }

    def complete(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        """Send a completion request to the configured LLM provider.

        Raises RuntimeError if no provider is available.
        """
        if not self.available:
            raise RuntimeError(
                "No LLM provider available. Set ANTHROPIC_API_KEY, "
                "OPENAI_API_KEY, or run Ollama locally."
            )

        start = time.time()

        if self._provider == "anthropic":
            response = self._call_anthropic(prompt, system, temperature, max_tokens)
        elif self._provider == "openai":
            response = self._call_openai(prompt, system, temperature, max_tokens)
        elif self._provider == "ollama":
            response = self._call_ollama(prompt, system, temperature, max_tokens)
        else:
            raise RuntimeError(f"Unknown LLM provider: {self._provider}")

        response.duration_ms = int((time.time() - start) * 1000)
        self._total_input_tokens += response.input_tokens
        self._total_output_tokens += response.output_tokens

        logger.debug(
            f"LLM call: {response.provider}/{response.model} "
            f"in={response.input_tokens} out={response.output_tokens} "
            f"duration={response.duration_ms}ms"
        )
        return response

    def _call_anthropic(
        self, prompt: str, system: str, temperature: float, max_tokens: int
    ) -> LLMResponse:
        """Call Anthropic Claude API."""
        try:
            import anthropic
        except ImportError:
            raise RuntimeError("anthropic package not installed: pip install anthropic")

        client = anthropic.Anthropic()
        messages = [{"role": "user", "content": prompt}]
        kwargs: Dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        if temperature > 0:
            kwargs["temperature"] = temperature

        resp = client.messages.create(**kwargs)
        return LLMResponse(
            text=resp.content[0].text,
            model=self._model,
            provider="anthropic",
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            raw={"id": resp.id, "stop_reason": resp.stop_reason},
        )

    def _call_openai(
        self, prompt: str, system: str, temperature: float, max_tokens: int
    ) -> LLMResponse:
        """Call OpenAI API."""
        try:
            import openai
        except ImportError:
            raise RuntimeError("openai package not installed: pip install openai")

        client = openai.OpenAI()
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        choice = resp.choices[0]
        return LLMResponse(
            text=choice.message.content or "",
            model=self._model,
            provider="openai",
            input_tokens=resp.usage.prompt_tokens if resp.usage else 0,
            output_tokens=resp.usage.completion_tokens if resp.usage else 0,
            raw={"id": resp.id, "finish_reason": choice.finish_reason},
        )

    def _call_ollama(
        self, prompt: str, system: str, temperature: float, max_tokens: int
    ) -> LLMResponse:
        """Call Ollama API via HTTP."""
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
            model=self._model,
            provider="ollama",
            input_tokens=result.get("prompt_eval_count", 0),
            output_tokens=result.get("eval_count", 0),
            raw=result,
        )


class DryRunProvider(LLMProvider):
    """A mock LLM provider for testing that returns context-aware placeholder responses."""

    def __init__(self):
        super().__init__(provider="dry-run", model="dry-run")

    @property
    def available(self) -> bool:
        return True

    def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        """Generate a context-aware placeholder response.

        Parses the prompt for the target filename and generates a diff
        that references the actual file, not a hardcoded example.
        """
        # Try to extract target file from prompt
        target_file = "example.py"
        file_match = re.search(r"FILE:\s*(\S+)", prompt)
        if file_match:
            target_file = file_match.group(1)

        # Try to detect if this is a JSON request (planner) vs diff request (implementer)
        if "JSON" in prompt or "json" in prompt:
            # Planner wants JSON strategies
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
            # Implementer wants a diff
            placeholder = (
                f"--- a/{target_file}\n"
                f"+++ b/{target_file}\n"
                f"@@ -1,3 +1,3 @@\n"
                f" def example():\n"
                f"-    pass  # TODO\n"
                f"+    return True  # fixed\n"
            )

        return LLMResponse(
            text=placeholder,
            model="dry-run",
            provider="dry-run",
            input_tokens=len(prompt.split()),
            output_tokens=len(placeholder.split()),
            duration_ms=1,
        )
