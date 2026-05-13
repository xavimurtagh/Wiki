"""Ollama HTTP client for local inference.

Ollama exposes an OpenAI-shaped /api/generate endpoint that runs a local
GGUF model on CPU or GPU. We request JSON format mode (Ollama supports
`format: "json"` since v0.1.34) so the model's output is constrained to valid
JSON, eliminating most parse failures.

Default model is `qwen2.5:7b-instruct-q4_K_M` — about 5GB on disk, 6-8GB
VRAM, runs at ~30 tokens/s on an 8GB consumer GPU. The model is configurable
so users can swap in Llama-3.1-8B, Phi-3-mini, or a fine-tuned variant.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)


@dataclass
class LlmConfig:
    base_url: str = "http://localhost:11434"
    model: str = "qwen2.5:7b-instruct-q4_K_M"
    temperature: float = 0.1
    timeout: float = 90.0


class OllamaClient:
    def __init__(self, config: LlmConfig | None = None) -> None:
        self.config = config or LlmConfig()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=20),
        reraise=True,
    )
    def generate(self, prompt: str) -> str:
        payload = {
            "model": self.config.model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": self.config.temperature},
        }
        with httpx.Client(timeout=self.config.timeout) as client:
            resp = client.post(f"{self.config.base_url}/api/generate", json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data.get("response", "")
