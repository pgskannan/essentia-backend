import time
import hashlib
import json
from typing import Any, Dict, Optional

class LLMClientInterface:
    """Abstract LLM client. Implementations must provide `call` method."""
    def call(self, prompt: str, max_tokens: int = 512, temperature: float = 0.0, timeout: int = 30, **kwargs) -> Dict[str, Any]:
        raise NotImplementedError()

class DummyLLMClient(LLMClientInterface):
    """Dummy client for local testing that echoes back structured JSON placeholders."""
    def call(self, prompt: str, max_tokens: int = 512, temperature: float = 0.0, timeout: int = 30, **kwargs) -> Dict[str, Any]:
        # deterministic pseudo-response
        h = hashlib.sha256(prompt.encode('utf-8')).hexdigest()[:8]
        time.sleep(0.1)
        return {"id": h, "output": f"DUMMY_SUMMARY for prompt hash {h}"}

class ResilientLLMClient:
    """Wrapper that adds retry and timeout behaviour over a concrete client."""
    def __init__(self, client: LLMClientInterface, retries: int = 3, backoff: float = 1.0, timeout: int = 30):
        self.client = client
        self.retries = retries
        self.backoff = backoff
        self.timeout = timeout

    def call(self, prompt: str, max_tokens: int = 512, temperature: float = 0.0, **kwargs) -> Dict[str, Any]:
        last_exc = None
        for attempt in range(self.retries):
            try:
                return self.client.call(prompt=prompt, max_tokens=max_tokens, temperature=temperature, timeout=self.timeout, **kwargs)
            except Exception as e:
                last_exc = e
                time.sleep(self.backoff * (2 ** attempt))
        raise last_exc
