"""SpeculativeRouter + live Pure-Python HTTP clients for Ollama and Gemini API."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..core.secret_sanitizer import SecretSanitizerAgent
from ..modules.response_catcher import CaughtResponse, ResponseCatcher
from ..modules.test_impact import TestImpactMapper
from ..modules.tool_interceptor import ToolOutputInterceptor
from .router_egress import QuotaCircuitBreaker


class ProviderUnavailableError(RuntimeError):
    """Raised when an LLM tier is offline, missing credentials, or unreachable."""


class ProviderRequestError(RuntimeError):
    """Raised when an LLM tier returns an HTTP error or malformed payload."""


@dataclass(frozen=True)
class LLMGenerationResult:
    provider: str
    model: str
    text: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0


@dataclass(frozen=True)
class TierAttempt:
    tier: str
    status: str  # "ok" | "fail" | "skipped" | "error"
    model: str = ""
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    error: str = ""
    tests_run: list[str] = field(default_factory=list)
    test_runner: str = ""


@dataclass(frozen=True)
class VerificationOutcome:
    passed: bool
    compact_error: str = ""
    tests_run: list[str] = field(default_factory=list)
    test_runner: str = ""


@dataclass(frozen=True)
class SpeculativeDecision:
    resolved_by: str
    escalated_to_antigravity: bool
    patch_text: str
    diagnosis_block: str = ""
    attempts: list[str] = field(default_factory=list)
    attempt_details: list[TierAttempt] = field(default_factory=list)
    total_prompt_tokens: int = 0
    total_output_tokens: int = 0


DraftGeneratorFn = Callable[[str, str], str]
PatchVerifierFn = Callable[[str], VerificationOutcome]


class OllamaClient:
    """Zero-dependency HTTP client for local Ollama (/api/tags and /api/generate)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5-coder:7b",
        timeout_seconds: float = 60.0,
        temperature: float = 0.1,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

    def list_models(self, timeout: float = 1.5) -> list[str]:
        req = urllib.request.Request(f"{self.base_url}/api/tags", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            models = data.get("models") or []
            return [str(m.get("name", "")) for m in models if isinstance(m, dict) and m.get("name")]
        except Exception:
            return []

    def is_available(self, check_model: bool = False, timeout: float = 1.5) -> bool:
        req = urllib.request.Request(f"{self.base_url}/api/tags", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return False
                if not check_model:
                    return True
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                names = [str(m.get("name", "")) for m in (data.get("models") or []) if isinstance(m, dict)]
                base_model = self.model.split(":", 1)[0]
                return any(n == self.model or n.split(":", 1)[0] == base_model for n in names)
        except Exception:
            return False

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float | None = None,
        timeout: float | None = None,
    ) -> LLMGenerationResult:
        payload: dict = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": self.temperature if temperature is None else temperature},
        }
        if system_prompt:
            payload["system"] = system_prompt

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            raise ProviderRequestError(f"Ollama HTTP {exc.code}: {err_body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderUnavailableError(f"Ollama unreachable at {self.base_url}: {exc}") from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        try:
            data = json.loads(raw)
        except Exception as exc:
            raise ProviderRequestError(f"Ollama returned invalid JSON: {exc}") from exc

        text = str(data.get("response", ""))
        if not text.strip():
            raise ProviderRequestError("Ollama returned empty response text")

        return LLMGenerationResult(
            provider="local_ollama",
            model=str(data.get("model") or self.model),
            text=text,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
            latency_ms=elapsed_ms,
        )


class GeminiClient:
    """Zero-dependency HTTP client for Google Gemini Generative Language REST API (x-goog-api-key header)."""

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        api_key: str | None = None,
        api_key_env: str = "GEMINI_API_KEY",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout_seconds: float = 60.0,
        temperature: float = 0.1,
    ) -> None:
        self.model = model
        self._explicit_api_key = api_key
        self.api_key_env = api_key_env
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

    def _resolve_api_key(self) -> str:
        if self._explicit_api_key is not None:
            return self._explicit_api_key.strip()
        return os.environ.get(self.api_key_env, "").strip()

    def _scrub_secret(self, text: str, key: str) -> str:
        return text.replace(key, "<REDACTED_KEY>") if key else text

    def is_available(self) -> bool:
        return bool(self._resolve_api_key())

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float | None = None,
        response_mime_type: str | None = None,
        timeout: float | None = None,
    ) -> LLMGenerationResult:
        key = self._resolve_api_key()
        if not key:
            raise ProviderUnavailableError(
                f"Gemini API key missing (set environment variable {self.api_key_env})"
            )

        gen_cfg: dict = {
            "temperature": self.temperature if temperature is None else temperature,
        }
        if response_mime_type:
            gen_cfg["responseMimeType"] = response_mime_type

        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        url = f"{self.base_url}/models/{self.model}:generateContent"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = self._scrub_secret(exc.read().decode("utf-8", errors="replace")[:300], key)
            raise ProviderRequestError(f"Gemini HTTP {exc.code}: {err_body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            msg = self._scrub_secret(str(exc), key)
            raise ProviderUnavailableError(f"Gemini API unreachable: {msg}") from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        try:
            data = json.loads(raw)
        except Exception as exc:
            raise ProviderRequestError(f"Gemini returned invalid JSON: {exc}") from exc

        candidates = data.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            block_reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise ProviderRequestError(f"Gemini returned no candidates ({block_reason})")

        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        if not text.strip():
            raise ProviderRequestError("Gemini returned empty candidate text")

        usage = data.get("usageMetadata") or {}
        return LLMGenerationResult(
            provider="gemini_api",
            model=self.model,
            text=text,
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
            latency_ms=elapsed_ms,
        )


OPENAI_COMPAT_PRESETS: dict[str, dict[str, object]] = {
    "lmstudio": {"base_url": "http://127.0.0.1:1234/v1", "api_key_env": "", "default_model": "qwen2.5-coder-7b-instruct", "requires_key": False, "api_style": "openai"},
    "vllm": {"base_url": "http://127.0.0.1:8000/v1", "api_key_env": "", "default_model": "Qwen/Qwen2.5-Coder-7B-Instruct", "requires_key": False, "api_style": "openai"},
    "sglang": {"base_url": "http://127.0.0.1:30000/v1", "api_key_env": "", "default_model": "Qwen/Qwen2.5-Coder-7B-Instruct", "requires_key": False, "api_style": "openai"},
    "llamacpp": {"base_url": "http://127.0.0.1:8080/v1", "api_key_env": "", "default_model": "local-model", "requires_key": False, "api_style": "openai"},
    "localai": {"base_url": "http://127.0.0.1:8080/v1", "api_key_env": "", "default_model": "qwen2.5-coder", "requires_key": False, "api_style": "openai"},
    "jan": {"base_url": "http://127.0.0.1:1337/v1", "api_key_env": "", "default_model": "qwen2.5-coder", "requires_key": False, "api_style": "openai"},
    "anthropic": {"base_url": "https://api.anthropic.com/v1", "api_key_env": "ANTHROPIC_API_KEY", "default_model": "claude-sonnet-5-5", "requires_key": True, "api_style": "anthropic"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY", "default_model": "qwen/qwen-2.5-coder-32b-instruct", "requires_key": True, "api_style": "openai"},
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "api_key_env": "DEEPSEEK_API_KEY", "default_model": "deepseek-chat", "requires_key": True, "api_style": "openai"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "api_key_env": "GROQ_API_KEY", "default_model": "llama-3.3-70b-versatile", "requires_key": True, "api_style": "openai"},
    "together": {"base_url": "https://api.together.xyz/v1", "api_key_env": "TOGETHER_API_KEY", "default_model": "Qwen/Qwen2.5-Coder-32B-Instruct", "requires_key": True, "api_style": "openai"},
    "fireworks": {"base_url": "https://api.fireworks.ai/inference/v1", "api_key_env": "FIREWORKS_API_KEY", "default_model": "accounts/fireworks/models/deepseek-v3", "requires_key": True, "api_style": "openai"},
    "cerebras": {"base_url": "https://api.cerebras.ai/v1", "api_key_env": "CEREBRAS_API_KEY", "default_model": "llama-3.3-70b", "requires_key": True, "api_style": "openai"},
    "openai": {"base_url": "https://api.openai.com/v1", "api_key_env": "OPENAI_API_KEY", "default_model": "gpt-4o-mini", "requires_key": True, "api_style": "openai"},
}


class OpenAICompatibleClient:
    """Zero-dependency HTTP client for OpenAI-compatible servers (LM Studio, vLLM, SGLang, llama.cpp, OpenRouter, DeepSeek, Groq) and native Anthropic Messages API."""

    def __init__(
        self,
        base_url: str = "",
        model: str = "",
        api_key: str | None = None,
        api_key_env: str = "OPENROUTER_API_KEY",
        requires_key: bool | None = None,
        provider_name: str = "openai_compat",
        timeout_seconds: float = 60.0,
        temperature: float = 0.1,
        api_style: str = "openai",
        max_tokens: int = 8192,
        anthropic_version: str = "2023-06-01",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._explicit_api_key = api_key
        self.api_key_env = api_key_env
        self.provider_name = provider_name
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature
        self.api_style = api_style.lower().strip() or "openai"
        self.max_tokens = max_tokens
        self.anthropic_version = anthropic_version
        if requires_key is None:
            is_local = self.base_url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))
            self.requires_key = not is_local
        else:
            self.requires_key = requires_key

    @classmethod
    def from_preset(
        cls,
        preset: str,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> OpenAICompatibleClient:
        key = preset.lower().strip()
        if key not in OPENAI_COMPAT_PRESETS:
            raise ValueError(f"Unknown OpenAI-compatible preset: {preset!r}")
        spec = OPENAI_COMPAT_PRESETS[key]
        return cls(
            base_url=base_url or str(spec["base_url"]),
            model=model or str(spec["default_model"]),
            api_key=api_key,
            api_key_env=str(spec["api_key_env"]),
            requires_key=bool(spec["requires_key"]),
            provider_name=f"openai_compat:{key}",
            timeout_seconds=timeout_seconds,
            api_style=str(spec.get("api_style", "openai")),
        )

    def _resolve_api_key(self) -> str:
        if self._explicit_api_key is not None:
            return self._explicit_api_key.strip()
        if not self.api_key_env:
            return ""
        return os.environ.get(self.api_key_env, "").strip()

    @staticmethod
    def _scrub_secret(text: str, key: str) -> str:
        return text.replace(key, "<REDACTED_KEY>") if key else text

    def is_available(self, timeout: float = 1.5) -> bool:
        if not self.base_url or not self.model:
            return False
        key = self._resolve_api_key()
        if self.requires_key:
            return bool(key)
        # Local keyless server (LM Studio, vLLM, SGLang, llama.cpp, LocalAI, Jan): probe GET /models
        req = urllib.request.Request(f"{self.base_url}/models", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status == 200
        except Exception:
            return False

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float | None = None,
        timeout: float | None = None,
    ) -> LLMGenerationResult:
        if not self.base_url or not self.model:
            raise ProviderUnavailableError("OpenAI-compatible client base_url/model not configured")
        key = self._resolve_api_key()
        if self.requires_key and not key:
            raise ProviderUnavailableError(
                f"API key missing for {self.provider_name} (set environment variable {self.api_key_env})"
            )

        if self.api_style == "anthropic":
            endpoint = f"{self.base_url}/messages"
            payload: dict = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            }
            if system_prompt:
                payload["system"] = system_prompt
            # Omit temperature by default for Claude 5/5.5 compatibility (non-default sampling returns 400)
            if temperature is not None:
                payload["temperature"] = temperature
            headers = {
                "Content-Type": "application/json",
                "anthropic-version": self.anthropic_version,
            }
            if key:
                headers["x-api-key"] = key
        else:
            endpoint = f"{self.base_url}/chat/completions"
            messages: list[dict[str, str]] = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": self.temperature if temperature is None else temperature,
                "stream": False,
            }
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = self._scrub_secret(exc.read().decode("utf-8", errors="replace")[:300], key)
            raise ProviderRequestError(f"{self.provider_name} HTTP {exc.code}: {err_body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            msg = self._scrub_secret(str(exc), key)
            raise ProviderUnavailableError(f"{self.provider_name} unreachable: {msg}") from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        try:
            data = json.loads(raw)
        except Exception as exc:
            raise ProviderRequestError(f"{self.provider_name} returned invalid JSON: {exc}") from exc

        if self.api_style == "anthropic":
            blocks = data.get("content") or []
            text = "".join(
                str(b.get("text", ""))
                for b in blocks
                if isinstance(b, dict) and b.get("type") == "text"
            )
            if not text.strip():
                raise ProviderRequestError(f"{self.provider_name} returned no text content blocks")
            usage = data.get("usage") or {}
            return LLMGenerationResult(
                provider=self.provider_name,
                model=str(data.get("model") or self.model),
                text=text,
                prompt_tokens=int(usage.get("input_tokens") or 0),
                output_tokens=int(usage.get("output_tokens") or 0),
                latency_ms=elapsed_ms,
            )

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ProviderRequestError(f"{self.provider_name} returned no choices")

        text = str(((choices[0].get("message") or {}).get("content")) or "")
        if not text.strip():
            raise ProviderRequestError(f"{self.provider_name} returned empty message content")

        usage = data.get("usage") or {}
        return LLMGenerationResult(
            provider=self.provider_name,
            model=str(data.get("model") or self.model),
            text=text,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=elapsed_ms,
        )


class LiveTierGenerator:
    """Dispatches speculative draft prompts to live Ollama, OpenAI-compatible, and Gemini backends."""

    def __init__(
        self,
        ollama_client: OllamaClient | None = None,
        gemini_client: GeminiClient | None = None,
        openai_compat_client: OpenAICompatibleClient | None = None,
        system_prompt: str | None = None,
        probe_ollama_timeout: float = 1.5,
    ) -> None:
        self.ollama = ollama_client or OllamaClient()
        self.gemini = gemini_client or GeminiClient()
        self.openai_compat = openai_compat_client
        self.system_prompt = system_prompt
        self.probe_ollama_timeout = probe_ollama_timeout

    def generate_for_tier(self, tier: str, prompt: str) -> LLMGenerationResult:
        if tier == "local_ollama":
            if not self.ollama.is_available(timeout=self.probe_ollama_timeout):
                raise ProviderUnavailableError(f"Ollama server offline at {self.ollama.base_url}")
            return self.ollama.generate(prompt, system_prompt=self.system_prompt)
        if tier == "openai_compat" or tier.startswith("openai_compat:"):
            if self.openai_compat is None or not self.openai_compat.is_available(timeout=self.probe_ollama_timeout):
                raise ProviderUnavailableError("OpenAI-compatible tier not configured or unreachable")
            return self.openai_compat.generate(prompt, system_prompt=self.system_prompt)
        if tier == "gemini_api":
            if not self.gemini.is_available():
                raise ProviderUnavailableError(
                    f"Gemini API key not configured ({self.gemini.api_key_env})"
                )
            return self.gemini.generate(prompt, system_prompt=self.system_prompt)
        raise ProviderUnavailableError(f"Unsupported speculative draft tier: {tier}")

    def __call__(self, tier: str, prompt: str) -> str:
        return self.generate_for_tier(tier, prompt).text


_SANDBOX_IGNORE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".bg-logs",
    ".antigravity",
}

_SANDBOX_IGNORE_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".zip"}

# Zero-dependency fallback runner executing both unittest.TestCase and pytest-style def test_*() functions
_FALLBACK_TEST_RUNNER_CODE = r"""
import importlib.util, inspect, pathlib, sys, tempfile, traceback, unittest

paths = sys.argv[1:]
failures = []
passed = 0

for idx, rel in enumerate(paths):
    p = pathlib.Path(rel).resolve()
    spec = importlib.util.spec_from_file_location(f"_ag_sandbox_test_{idx}", p)
    if spec is None or spec.loader is None:
        failures.append(f"FAILED {rel} - ImportError: cannot load test module")
        continue
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        failures.append(f"FAILED {rel} - {type(exc).__name__}: {exc}")
        continue

    # 1. Run unittest.TestCase classes
    suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
    if suite.countTestCases() > 0:
        res = unittest.TestResult()
        suite.run(res)
        passed += res.testsRun - len(res.failures) - len(res.errors)
        for test_obj, tb in res.failures + res.errors:
            last = next((ln.strip() for ln in reversed(tb.splitlines()) if ln.strip()), "test failed")
            failures.append(f"FAILED {rel}::{test_obj.id()} - {last}")

    # 2. Run pytest-style top-level def test_*() functions
    for name, obj in inspect.getmembers(mod, inspect.isfunction):
        if not name.startswith("test_") or obj.__module__ != mod.__name__:
            continue
        sig = inspect.signature(obj)
        kwargs = {}
        tmp_ctx = None
        if "tmp_path" in sig.parameters:
            tmp_ctx = tempfile.TemporaryDirectory()
            kwargs["tmp_path"] = pathlib.Path(tmp_ctx.name)
        try:
            obj(**kwargs)
            passed += 1
        except Exception as exc:
            tb_lines = traceback.format_exception_only(type(exc), exc)
            msg = tb_lines[-1].strip() if tb_lines else f"{type(exc).__name__}: {exc}"
            failures.append(f"FAILED {rel}::{name} - {msg}")
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

for line in failures:
    print(line)
print(f"{len(failures)} failed, {passed} passed")
sys.exit(1 if failures else 0)
"""


def _extract_defined_symbols(paths: list[Path]) -> list[str]:
    symbols: list[str] = []
    for p in paths:
        if p.suffix.lower() != ".py" or not p.is_file():
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name not in symbols:
                    symbols.append(node.name)
                if isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("__"):
                            if item.name not in symbols:
                                symbols.append(item.name)
    return symbols


def _copy_repo_to_sandbox(repo_root: Path, sandbox_root: Path) -> None:
    def _ignore(_directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for name in names:
            if name in _SANDBOX_IGNORE_DIRS:
                ignored.add(name)
            elif any(name.endswith(suf) for suf in _SANDBOX_IGNORE_SUFFIXES):
                ignored.add(name)
        return ignored

    shutil.copytree(repo_root, sandbox_root, dirs_exist_ok=True, ignore=_ignore)


def _discover_impacted_test_files(
    sandbox_root: Path,
    modified_rel_files: list[str],
    tests_dir: str = "tests",
) -> list[str]:
    modified_paths = [sandbox_root / rel for rel in modified_rel_files]
    changed_symbols = _extract_defined_symbols(modified_paths)
    mapper = TestImpactMapper(sandbox_root, tests_dir=tests_dir, max_impacted_tests=10)
    impacted = mapper.find_impacted_tests(modified_rel_files, changed_symbols)
    rel_tests: list[str] = [item.rel_path for item in impacted]
    for rel in modified_rel_files:
        norm = rel.replace("\\", "/")
        if (norm.startswith(f"{tests_dir}/") or Path(norm).name.startswith("test_")) and norm not in rel_tests:
            rel_tests.append(norm)
    return rel_tests


def _run_impacted_tests_in_sandbox(
    sandbox_root: Path,
    impacted_tests: list[str],
    verify_cmd: list[str] | None = None,
    timeout_seconds: int = 60,
    fallback_to_unittest: bool = True,
) -> tuple[bool, str, str]:
    """Executes impacted test files inside sandbox_root using pytest or Pure-Python fallback."""
    if not impacted_tests:
        return True, "", "none"

    env = dict(os.environ)
    py_entries: list[str] = []
    if (sandbox_root / "src").is_dir():
        py_entries.append(str(sandbox_root / "src"))
    py_entries.append(str(sandbox_root))
    if env.get("PYTHONPATH"):
        py_entries.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(py_entries)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"

    cmd: list[str] | None = None
    runner_name = "none"

    if verify_cmd and len(verify_cmd) >= 1:
        exe = verify_cmd[0]
        if shutil.which(exe) or Path(exe).is_file():
            cmd = [*verify_cmd, *impacted_tests]
            runner_name = Path(exe).name

    if cmd is None and importlib.util.find_spec("pytest") is not None:
        cmd = [sys.executable, "-m", "pytest", "-q", "--maxfail=1", *impacted_tests]
        runner_name = "pytest"

    if cmd is None and fallback_to_unittest:
        cmd = [sys.executable, "-c", _FALLBACK_TEST_RUNNER_CODE, *impacted_tests]
        runner_name = "unittest_fallback"

    if cmd is None:
        return True, "", "none"

    try:
        proc = subprocess.run(
            cmd,
            cwd=sandbox_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Sandbox impacted tests timed out after {timeout_seconds}s ({', '.join(impacted_tests)})", runner_name

    if proc.returncode == 0:
        return True, "", runner_name

    raw_out = f"{proc.stdout}\n{proc.stderr}".strip()
    compact = ToolOutputInterceptor(max_summary_lines=12).compress_output(f"{runner_name} impacted", raw_out)
    return False, compact, runner_name


def verify_draft_patch_in_sandbox(
    repo_root: Path,
    raw_reply: str,
    secret_map: dict[str, str] | None = None,
    run_ruff: bool = True,
    run_pytest: bool = True,
    verify_cmd: list[str] | None = None,
    tests_dir: str = "tests",
    test_timeout_seconds: int = 60,
    fallback_to_unittest: bool = True,
    apply_on_success: bool = False,
) -> tuple[VerificationOutcome, CaughtResponse]:
    """Validates an LLM draft in an isolated sandbox (patch + AST + Ruff + impacted pytest).

    Never mutates live repository files if any check fails; applies to live repo only when
    `apply_on_success=True` and every sandbox check has already passed.
    """
    from ..app.patch_applier import ResilientPatchApplier

    sanitizer = SecretSanitizerAgent(secret_map) if secret_map else None
    caught = ResponseCatcher(strip_think_tags=True, sanitizer=sanitizer).parse(raw_reply)
    if not caught.has_applicable_patch:
        return (
            VerificationOutcome(
                passed=False,
                compact_error="Model reply did not contain a valid SEARCH/REPLACE or unified diff patch",
            ),
            caught,
        )

    if not caught.target_files:
        return (
            VerificationOutcome(
                passed=False,
                compact_error="Draft patch missing FILE: path header for sandbox verification",
            ),
            caught,
        )

    root = repo_root.resolve()
    for rel in caught.target_files:
        clean_rel = rel.strip().strip("`\"'")
        src = (root / clean_rel).resolve()
        if not src.is_relative_to(root) or not src.is_file():
            return (
                VerificationOutcome(
                    passed=False,
                    compact_error=f"Target file not found inside repo: {clean_rel}",
                ),
                caught,
            )

    impacted_tests: list[str] = []
    runner_used = "none"

    with tempfile.TemporaryDirectory() as tmp:
        sandbox_root = Path(tmp).resolve()
        if run_pytest and (root / tests_dir).is_dir():
            _copy_repo_to_sandbox(root, sandbox_root)
        else:
            for rel in caught.target_files:
                clean_rel = rel.strip().strip("`\"'")
                src = (root / clean_rel).resolve()
                dst = sandbox_root / src.relative_to(root)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

        sandbox_applier = ResilientPatchApplier(
            sandbox_root,
            run_ruff=run_ruff,
            run_pytest=False,
        )
        rep = sandbox_applier.apply(
            caught.cleaned_text, caught.patch_format, hint_files=caught.target_files
        )
        if not rep.ok:
            return VerificationOutcome(passed=False, compact_error=rep.message), caught

        if run_pytest:
            impacted_tests = _discover_impacted_test_files(
                sandbox_root, rep.files_modified, tests_dir=tests_dir
            )
            if impacted_tests:
                ok_tests, err_tests, runner_used = _run_impacted_tests_in_sandbox(
                    sandbox_root=sandbox_root,
                    impacted_tests=impacted_tests,
                    verify_cmd=verify_cmd,
                    timeout_seconds=test_timeout_seconds,
                    fallback_to_unittest=fallback_to_unittest,
                )
                if not ok_tests:
                    return (
                        VerificationOutcome(
                            passed=False,
                            compact_error=err_tests,
                            tests_run=impacted_tests,
                            test_runner=runner_used,
                        ),
                        caught,
                    )

    if apply_on_success:
        live_applier = ResilientPatchApplier(root, run_ruff=run_ruff, run_pytest=False)
        live_rep = live_applier.apply(
            caught.cleaned_text, caught.patch_format, hint_files=caught.target_files
        )
        if not live_rep.ok:
            return (
                VerificationOutcome(
                    passed=False,
                    compact_error=live_rep.message,
                    tests_run=impacted_tests,
                    test_runner=runner_used,
                ),
                caught,
            )

    return (
        VerificationOutcome(
            passed=True,
            compact_error="",
            tests_run=impacted_tests,
            test_runner=runner_used,
        ),
        caught,
    )


class SpeculativeRouter:
    """Attempts cheaper tiers (Ollama -> Gemini) with verification before spending Antigravity quota."""

    def __init__(
        self,
        draft_tiers: tuple[str, ...] = ("local_ollama", "gemini_api"),
        max_draft_attempts: int = 2,
        escalate_on_fail: bool = True,
        circuit_breaker: QuotaCircuitBreaker | None = None,
    ) -> None:
        self.draft_tiers = draft_tiers
        self.max_draft_attempts = max_draft_attempts
        self.escalate_on_fail = escalate_on_fail
        self.circuit_breaker = circuit_breaker

    def execute(
        self,
        compressed_prompt: str,
        generator: DraftGeneratorFn,
        verifier: PatchVerifierFn,
    ) -> SpeculativeDecision:
        attempts: list[str] = []
        details: list[TierAttempt] = []
        last_error = ""
        total_in = 0
        total_out = 0

        for tier in self.draft_tiers[: self.max_draft_attempts]:
            prompt_with_hint = compressed_prompt
            if last_error:
                prompt_with_hint = f"{compressed_prompt}\n\n[PREVIOUS_DRAFT_FAILURE]\n{last_error}"

            gen_meta: LLMGenerationResult | None = None
            t0 = time.perf_counter()
            try:
                if isinstance(generator, LiveTierGenerator):
                    gen_meta = generator.generate_for_tier(tier, prompt_with_hint)
                    patch = gen_meta.text
                    total_in += gen_meta.prompt_tokens
                    total_out += gen_meta.output_tokens
                else:
                    patch = generator(tier, prompt_with_hint)
            except ProviderUnavailableError as exc:
                reason = str(exc).strip()[:200]
                attempts.append(f"{tier}:SKIPPED")
                details.append(TierAttempt(tier=tier, status="skipped", error=reason))
                if not last_error:
                    last_error = reason
                continue
            except ProviderRequestError as exc:
                reason = str(exc).strip()[:300]
                attempts.append(f"{tier}:ERROR")
                details.append(
                    TierAttempt(
                        tier=tier,
                        status="error",
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        error=reason,
                    )
                )
                last_error = reason
                if self.circuit_breaker is not None:
                    self.circuit_breaker.record_failure()
                continue

            outcome = verifier(patch)
            elapsed_ms = gen_meta.latency_ms if gen_meta else round((time.perf_counter() - t0) * 1000.0, 2)
            model_name = gen_meta.model if gen_meta else ""
            attempts.append(f"{tier}:{'OK' if outcome.passed else 'FAIL'}")
            details.append(
                TierAttempt(
                    tier=tier,
                    status="ok" if outcome.passed else "fail",
                    model=model_name,
                    latency_ms=elapsed_ms,
                    prompt_tokens=gen_meta.prompt_tokens if gen_meta else 0,
                    output_tokens=gen_meta.output_tokens if gen_meta else 0,
                    error="" if outcome.passed else outcome.compact_error.strip()[:300],
                    tests_run=list(outcome.tests_run),
                    test_runner=outcome.test_runner,
                )
            )
            if outcome.passed:
                if self.circuit_breaker is not None:
                    self.circuit_breaker.record_success()
                return SpeculativeDecision(
                    resolved_by=tier,
                    escalated_to_antigravity=False,
                    patch_text=patch,
                    attempts=attempts,
                    attempt_details=details,
                    total_prompt_tokens=total_in,
                    total_output_tokens=total_out,
                )

            last_error = outcome.compact_error.strip()[:600]
            if self.circuit_breaker is not None:
                self.circuit_breaker.record_failure()

        diagnosis = (
            "[SPECULATIVE_FAILURE_DIAGNOSIS]\n"
            f"tried={', '.join(attempts) if attempts else 'none'}\n"
            f"last_error={last_error or 'verification failed'}"
        )
        return SpeculativeDecision(
            resolved_by="antigravity" if self.escalate_on_fail else "failed",
            escalated_to_antigravity=self.escalate_on_fail,
            patch_text="",
            diagnosis_block=diagnosis,
            attempts=attempts,
            attempt_details=details,
            total_prompt_tokens=total_in,
            total_output_tokens=total_out,
        )

    def execute_live(
        self,
        compressed_prompt: str,
        repo_root: Path,
        ollama_client: OllamaClient | None = None,
        gemini_client: GeminiClient | None = None,
        openai_compat_client: OpenAICompatibleClient | None = None,
        system_prompt: str | None = None,
        secret_map: dict[str, str] | None = None,
        run_ruff: bool = True,
        run_pytest: bool = True,
        verify_cmd: list[str] | None = None,
        tests_dir: str = "tests",
        test_timeout_seconds: int = 60,
        fallback_to_unittest: bool = True,
        apply_on_success: bool = False,
    ) -> SpeculativeDecision:
        """Runs live Ollama -> OpenAI-compat -> Gemini draft cascade with sandbox verification."""
        live_gen = LiveTierGenerator(
            ollama_client=ollama_client,
            gemini_client=gemini_client,
            openai_compat_client=openai_compat_client,
            system_prompt=system_prompt,
        )
        last_cleaned_patch: list[str] = [""]

        def _verifier(raw_reply: str) -> VerificationOutcome:
            outcome, caught = verify_draft_patch_in_sandbox(
                repo_root=repo_root,
                raw_reply=raw_reply,
                secret_map=secret_map,
                run_ruff=run_ruff,
                run_pytest=run_pytest,
                verify_cmd=verify_cmd,
                tests_dir=tests_dir,
                test_timeout_seconds=test_timeout_seconds,
                fallback_to_unittest=fallback_to_unittest,
                apply_on_success=apply_on_success,
            )
            if outcome.passed:
                last_cleaned_patch[0] = caught.cleaned_text
            return outcome

        decision = self.execute(compressed_prompt, generator=live_gen, verifier=_verifier)
        if not decision.escalated_to_antigravity and last_cleaned_patch[0]:
            return SpeculativeDecision(
                resolved_by=decision.resolved_by,
                escalated_to_antigravity=False,
                patch_text=last_cleaned_patch[0],
                diagnosis_block=decision.diagnosis_block,
                attempts=decision.attempts,
                attempt_details=decision.attempt_details,
                total_prompt_tokens=decision.total_prompt_tokens,
                total_output_tokens=decision.total_output_tokens,
            )
        return decision
