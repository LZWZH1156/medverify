"""Ollama 本地推理客户端。

仅访问 ``base_url``（默认回环地址），不自动拉取模型。generate/chat 失败统一
抛 :class:`OllamaError`；连续失败达到阈值后熔断一段时间，直接拒绝请求。
"""

from __future__ import annotations

import time
from typing import Any, Sequence

import requests


class OllamaError(Exception):
    """Ollama 请求失败、响应异常或熔断打开时抛出。"""


class OllamaClient:
    """通过 HTTP 调用本地 Ollama 的 ``/api/generate`` 与 ``/api/chat``。"""

    CIRCUIT_FAILURE_THRESHOLD = 3
    CIRCUIT_COOLDOWN_SECONDS = 30.0

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "neuro-qwen:latest",
        timeout: float = 60,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self._consecutive_failures = 0
        self._circuit_opened_at: float | None = None

    # ---- 熔断状态 ----
    def _check_circuit(self) -> None:
        """熔断打开且仍在冷却期内时抛 :class:`OllamaError`。"""
        if self._circuit_opened_at is None:
            return
        if time.monotonic() - self._circuit_opened_at < self.CIRCUIT_COOLDOWN_SECONDS:
            raise OllamaError("circuit open")
        # 冷却结束：半开，允许一次试探，失败计数重置。
        self._circuit_opened_at = None
        self._consecutive_failures = 0

    def _record_success(self) -> None:
        self._consecutive_failures = 0
        self._circuit_opened_at = None

    def _record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.CIRCUIT_FAILURE_THRESHOLD:
            self._circuit_opened_at = time.monotonic()

    # ---- 健康检查 ----
    def health(self) -> bool:
        """GET /api/tags，状态码 200 且模型名在列表中时返回 True。"""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=self.timeout)
        except requests.RequestException:
            return False
        if resp.status_code != 200:
            return False
        try:
            models = resp.json().get("models", [])
        except ValueError:
            return False
        for entry in models:
            if isinstance(entry, dict) and entry.get("name") == self.model:
                return True
        return False

    # ---- 生成 ----
    def generate(
        self,
        prompt: str,
        num_predict: int = 512,
        temperature: float = 0.0,
        num_ctx: int = 4096,
    ) -> str:
        """POST /api/generate，返回响应中的 ``response`` 字段。"""
        self._check_circuit()
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "num_predict": num_predict,
                "temperature": temperature,
                "num_ctx": num_ctx,
            },
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/generate", json=payload, timeout=self.timeout
            )
        except requests.RequestException as exc:
            self._record_failure()
            raise OllamaError(str(exc)) from exc
        if resp.status_code != 200:
            self._record_failure()
            raise OllamaError(f"generate failed: HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            self._record_failure()
            raise OllamaError("generate failed: invalid JSON response") from exc
        if not isinstance(data, dict) or not isinstance(data.get("response"), str):
            self._record_failure()
            raise OllamaError("generate failed: missing 'response' field")
        self._record_success()
        return data["response"]

    def chat(
        self,
        messages: Sequence[dict[str, Any]],
        num_predict: int = 512,
        temperature: float = 0.0,
        num_ctx: int = 4096,
    ) -> str:
        """POST /api/chat，返回 ``message.content``。"""
        self._check_circuit()
        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
            "options": {
                "num_predict": num_predict,
                "temperature": temperature,
                "num_ctx": num_ctx,
            },
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat", json=payload, timeout=self.timeout
            )
        except requests.RequestException as exc:
            self._record_failure()
            raise OllamaError(str(exc)) from exc
        if resp.status_code != 200:
            self._record_failure()
            raise OllamaError(f"chat failed: HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            self._record_failure()
            raise OllamaError("chat failed: invalid JSON response") from exc
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            self._record_failure()
            raise OllamaError("chat failed: missing 'message.content' field")
        self._record_success()
        return message["content"]
