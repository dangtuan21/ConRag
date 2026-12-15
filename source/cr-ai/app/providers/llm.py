from __future__ import annotations

import re
import json
import time
from typing import Callable, Iterator, Optional, Protocol

import httpx

from app.textutil import content_tokens

SOURCE_RE = re.compile(r'<source id="(\d+)"[^>]*>(.*?)</source>', re.S)
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


class LLMError(Exception):
    pass


class LLM(Protocol):
    def stream(self, system: str, prompt: str, usage: Optional[dict] = None) -> Iterator[str]: ...
    # When `usage` is given, implementations fill it with prompt_tokens / completion_tokens if known.


class OpenRouterLLM:
    """Any chat model on OpenRouter (OpenAI-compatible streaming API), including `:free` models.

    Free models are rate limited and may log prompts, so use them with non-sensitive data only.
    """

    URL = "https://openrouter.ai/api/v1/chat/completions"
    RETRY_STATUS = {429, 502, 503, 504}

    def __init__(self, api_key: str, model: str, http: Optional[httpx.Client] = None, max_tokens: int = 2048,
                 max_retries: int = 3, sleep: Callable[[float], None] = time.sleep):
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self.model = model
        self.http = http or httpx.Client(timeout=120)
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self._sleep = sleep

    def stream(self, system: str, prompt: str, usage: Optional[dict] = None) -> Iterator[str]:
        payload = {
            "model": self.model, "stream": True, "temperature": 0, "max_tokens": self.max_tokens,
            "usage": {"include": True},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }
        for attempt in range(self.max_retries + 1):
            with self.http.stream("POST", self.URL, headers=self._headers, json=payload) as resp:
                if resp.status_code in self.RETRY_STATUS and attempt < self.max_retries:
                    retry_after = resp.headers.get("Retry-After")
                    self._sleep(float(retry_after) if retry_after else 1.0 * 2 ** attempt)
                    continue
                if resp.status_code >= 400:
                    resp.read()
                    raise LLMError(f"OpenRouter returned {resp.status_code}: {resp.text[:300]}")
                yield from self._read_stream(resp, usage)
                return

    def _read_stream(self, resp: httpx.Response, usage: Optional[dict] = None) -> Iterator[str]:
        produced = False
        for line in resp.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            event = json.loads(data)
            if "error" in event:
                raise LLMError(f"OpenRouter error: {event['error']}")
            if usage is not None and event.get("usage"):
                usage.update(prompt_tokens=event["usage"].get("prompt_tokens"),
                             completion_tokens=event["usage"].get("completion_tokens"))
            for choice in event.get("choices", []):
                text = (choice.get("delta") or {}).get("content")
                if text:
                    produced = True
                    yield text
        if not produced:
            raise LLMError(f"{self.model} returned no answer text; a reasoning model may have used all "
                           f"{self.max_tokens} max_tokens thinking. Try another model.")


class BedrockClaudeLLM:
    """Claude on Bedrock through the Converse API. Needs `boto3` and AWS credentials."""

    def __init__(self, model_id: str, region: str = "us-east-1", client=None, max_tokens: int = 1024):
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime", region_name=region)
        self.client = client
        self.model_id = model_id
        self.max_tokens = max_tokens

    def stream(self, system: str, prompt: str, usage: Optional[dict] = None) -> Iterator[str]:
        resp = self.client.converse_stream(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": self.max_tokens, "temperature": 0.0},
        )
        for event in resp["stream"]:
            if usage is not None and "metadata" in event:
                meta = event["metadata"].get("usage", {})
                usage.update(prompt_tokens=meta.get("inputTokens"), completion_tokens=meta.get("outputTokens"))
            delta = event.get("contentBlockDelta", {}).get("delta", {})
            if delta.get("text"):
                yield delta["text"]


class ExtractiveLLM:
    """Local stand-in that answers by quoting the sources sentences that best match the question.

    It reads the prompt built by `generation.prompt`, so it only works with that format.
    """

    def __init__(self, max_sentences: int = 3):
        self.max_sentences = max_sentences

    def stream(self, system: str, prompt: str, usage: Optional[dict] = None) -> Iterator[str]:
        question = prompt.rsplit("Question:", 1)[-1].strip()
        terms = set(content_tokens(question))
        candidates = []
        for source_id, body in SOURCE_RE.findall(prompt):
            for sentence in SENTENCE_RE.split(body.strip("\n").split("\n", 1)[-1]):  # first line is the breadcrumb header
                sentence = sentence.strip(" -|>*#")
                found = len(terms & set(content_tokens(sentence)))
                if found and len(sentence) > 20:
                    candidates.append((found, -len(candidates), source_id, sentence))
        if not candidates:
            yield "I couldn't find this in the documentation."
            return
        candidates.sort(reverse=True)
        picked, seen = [], set()
        for _, _, source_id, sentence in candidates:
            if sentence not in seen:
                seen.add(sentence)
                picked.append(f"{sentence.rstrip('.')}. [{source_id}]")
            if len(picked) == self.max_sentences:
                break
        for word in " ".join(picked).split(" "):
            yield word + " "
