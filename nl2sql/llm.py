"""Minimal Ollama chat client (stdlib only). Provider payloads stay in this module."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

DEFAULT_MODEL = os.environ.get("NL2SQL_MODEL", "qwen3.5:4b")
DEFAULT_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")


class LLMError(Exception):
    pass


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: dict = field(default_factory=dict)  # the provider message, echoed back into history


class OllamaClient:
    def __init__(self, model: str = DEFAULT_MODEL, url: str = DEFAULT_URL,
                 timeout: float = 180.0, retries: int = 1, num_ctx: int = 8192):
        self.model, self.url, self.timeout, self.retries, self.num_ctx = model, url, timeout, retries, num_ctx

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "seed": 7, "num_ctx": self.num_ctx},
        }).encode()
        last_err: Exception | None = None
        for attempt in range(self.retries + 1):  # chat has no side effects, so a retry is safe
            try:
                req = urllib.request.Request(f"{self.url}/api/chat", data=body,
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read())
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_err = e
                if attempt < self.retries:
                    time.sleep(1.5)
        else:
            raise LLMError(f"Ollama unreachable at {self.url}: {last_err}")
        msg = data.get("message") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_malformed": args}
            calls.append(ToolCall(name=str(fn.get("name", "")), arguments=args if isinstance(args, dict) else {}))
        return LLMReply(content=msg.get("content") or "", tool_calls=calls, raw=msg)
