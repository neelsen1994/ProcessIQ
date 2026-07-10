"""
Cloud, OpenAI-compatible LLM providers — an alternate backend for the
chatbot (/chat/v2) and the KI-Bericht/report narrative endpoints
(/pm-report/, /bi-report/, /client-b-bi-report/), selected via LLM_PROVIDER.
Free-tier, cloud-hosted, no local GPU/CPU inference.

The existing Ollama code paths (ollama.AsyncClient in chat_v2.py, the
httpx-based /api/generate streaming in main.py) are untouched by design —
this module is purely additive. OpenAICompatibleAsyncClient mimics just
enough of the `ollama.AsyncClient` interface that chat_v2.py's tool-calling
logic works unmodified once the client instance is swapped;
stream_cloud_narrative() yields the exact same "data: ...\n\n" SSE format
main.py's Ollama narrative_stream() functions already produce, so the
frontend needs no changes either.

Supported LLM_PROVIDER values:
  "ollama"   (default, unchanged behaviour) — talks to OLLAMA_HOST.
  "groq"     — https://console.groq.com/keys. Free tier: 8000 TPM for the
               gpt-oss models, easy to hit with this app's large per-request
               context (schema + business glossary + PM reference).
  "cerebras" — https://cloud.cerebras.ai/ . Free tier: 64k TPM for gpt-oss,
               enough headroom for this app's context in one request.
Add another OpenAI-compatible provider by extending _PROVIDER_ENV below —
the client/streaming code is fully provider-agnostic.

Env vars (per provider, {P} = GROQ or CEREBRAS):
  {P}_API_KEY    required to use that provider.
  {P}_MODEL      model id — verify against the provider's current catalog,
                 ids drift. Defaults assume "openai/gpt-oss-120b" on Groq
                 and "gpt-oss-120b" on Cerebras (no vendor prefix there).
  {P}_BASE_URL   defaults to that provider's OpenAI-compatible endpoint.
"""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()

# Per-provider config: (api_key, model, base_url, key_url_for_error_message)
_PROVIDER_ENV: Dict[str, Dict[str, str]] = {
    "groq": {
        "api_key":  os.getenv("GROQ_API_KEY", ""),
        "model":    os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        "base_url": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "key_url":  "https://console.groq.com/keys",
    },
    "cerebras": {
        "api_key":  os.getenv("CEREBRAS_API_KEY", ""),
        "model":    os.getenv("CEREBRAS_MODEL", "gpt-oss-120b"),
        "base_url": os.getenv("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1"),
        "key_url":  "https://cloud.cerebras.ai/",
    },
}


def _active_provider_cfg() -> Dict[str, str]:
    cfg = _PROVIDER_ENV.get(LLM_PROVIDER)
    if cfg is None:
        raise RuntimeError(
            f"Unknown LLM_PROVIDER={LLM_PROVIDER!r}. "
            f"Supported cloud providers: {', '.join(_PROVIDER_ENV)} (or 'ollama')."
        )
    return cfg


# Module-level constants kept for backwards compatibility with call sites
# that read GROQ_MODEL directly (e.g. chat_v2.py's default-model resolution).
GROQ_MODEL = _PROVIDER_ENV["groq"]["model"]
CEREBRAS_MODEL = _PROVIDER_ENV["cerebras"]["model"]


def _headers(cfg: Dict[str, str]) -> Dict[str, str]:
    if not cfg["api_key"]:
        raise RuntimeError(
            f"{LLM_PROVIDER.upper()}_API_KEY is not set. Get a free key at "
            f"{cfg['key_url']} and set it in .env before using LLM_PROVIDER={LLM_PROVIDER}."
        )
    return {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}


def _options_to_openai(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Map the Ollama-shaped options dict (num_ctx/num_predict/temperature)
    onto OpenAI-compatible request fields. num_ctx has no equivalent here
    (context length is fixed per hosted model) so it's dropped."""
    options = options or {}
    out: Dict[str, Any] = {}
    if "temperature" in options:
        out["temperature"] = options["temperature"]
    if options.get("num_predict"):
        out["max_tokens"] = options["num_predict"]
    return out


async def _raise_with_body(resp: httpx.Response) -> None:
    """Like resp.raise_for_status(), but includes the response body — these
    providers' error messages (bad model id, invalid message schema, rate
    limits) are in the JSON body, which plain raise_for_status() discards."""
    if resp.is_success:
        return
    body = await resp.aread()
    try:
        detail = json.loads(body).get("error", {}).get("message", body.decode(errors="replace"))
    except Exception:
        detail = body.decode(errors="replace")
    raise httpx.HTTPStatusError(
        f"{resp.status_code} from {LLM_PROVIDER}: {detail}", request=resp.request, response=resp
    )


def _normalize_messages_for_openai(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ollama's tool-calling message format omits the `id` / `tool_call_id`
    fields OpenAI-compatible APIs require to link a `tool`-role message back
    to the specific tool_call that produced it, and represents `arguments`
    as an already-parsed dict rather than a JSON string. chat_v2.py builds
    messages in Ollama's relaxed shape — this repairs them without touching
    that shared, provider-agnostic message-building code.
    """
    out: List[Dict[str, Any]] = []
    pending_ids: List[str] = []
    call_counter = 0
    for msg in messages:
        msg = dict(msg)
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            new_calls = []
            pending_ids = []
            for tc in msg["tool_calls"]:
                call_id = f"call_{call_counter}"
                call_counter += 1
                pending_ids.append(call_id)
                tc = dict(tc)
                tc["id"] = call_id
                tc["type"] = "function"
                fn = dict(tc.get("function", {}))
                if isinstance(fn.get("arguments"), (dict, list)):
                    fn["arguments"] = json.dumps(fn["arguments"])
                tc["function"] = fn
                new_calls.append(tc)
            msg["tool_calls"] = new_calls
        elif msg.get("role") == "tool" and "tool_call_id" not in msg:
            if pending_ids:
                msg["tool_call_id"] = pending_ids.pop(0)
        out.append(msg)
    return out


def _tool_calls_from_openai(raw: Optional[List[Dict[str, Any]]]) -> Optional[List[SimpleNamespace]]:
    if not raw:
        return None
    out = []
    for tc in raw:
        fn = tc.get("function", {})
        raw_args = fn.get("arguments", "{}")
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
        except json.JSONDecodeError:
            args = {}
        out.append(SimpleNamespace(function=SimpleNamespace(name=fn.get("name", ""), arguments=args)))
    return out


class OpenAICompatibleAsyncClient:
    """Minimal async client mimicking the subset of ollama.AsyncClient used by
    app/routers/chat_v2.py:

        step1 = await client.chat(model=, messages=, tools=, stream=False, options=, keep_alive=)
        step1.message.tool_calls[i].function.name / .arguments   # arguments is a dict

        async for chunk in await client.chat(model=, messages=, stream=True, options=, keep_alive=):
            ...  # chunk is a dict {"message": {"content": ...}, "done": bool, ...}

    chat_v2.py's _chunk_token/_chunk_done/_chunk_stats/_msg_content helpers
    already fall back to dict-style access when the response isn't an
    ollama-library object, so streaming chunks are yielded as plain dicts.
    Works against any OpenAI-compatible /chat/completions endpoint (Groq,
    Cerebras, OpenRouter, ...) — the provider is resolved from LLM_PROVIDER
    once at construction time.
    """

    def __init__(self, timeout: float = 180.0) -> None:
        self._timeout = timeout
        self._cfg = _active_provider_cfg()

    async def chat(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
        options: Optional[Dict[str, Any]] = None,
        keep_alive: Optional[str] = None,  # no-op: nothing to keep resident on a cloud API
    ):
        payload: Dict[str, Any] = {
            "model": model,
            "messages": _normalize_messages_for_openai(messages),
            "stream": stream,
            **_options_to_openai(options),
        }
        if tools:
            payload["tools"] = tools

        base_url = self._cfg["base_url"]
        headers = _headers(self._cfg)

        if not stream:
            async with httpx.AsyncClient(timeout=self._timeout) as http:
                resp = await http.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                await _raise_with_body(resp)
                data = resp.json()
            msg = data["choices"][0].get("message", {})
            return SimpleNamespace(
                message=SimpleNamespace(
                    content=msg.get("content") or "",
                    tool_calls=_tool_calls_from_openai(msg.get("tool_calls")),
                ),
                model=data.get("model", model),
            )

        return self._stream(payload, base_url, headers)

    async def _stream(
        self, payload: Dict[str, Any], base_url: str, headers: Dict[str, str]
    ) -> AsyncIterator[Dict[str, Any]]:
        payload = {**payload, "stream_options": {"include_usage": True}}
        start = time.monotonic()
        completion_tokens = 0
        async with httpx.AsyncClient(timeout=self._timeout) as http:
            async with http.stream("POST", f"{base_url}/chat/completions", headers=headers, json=payload) as resp:
                await _raise_with_body(resp)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[len("data:"):].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    usage = chunk.get("usage")
                    if usage:
                        completion_tokens = usage.get("completion_tokens", completion_tokens)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta", {})
                    content = delta.get("content") or ""
                    if content:
                        yield {"message": {"content": content}, "done": False}
                    if choices[0].get("finish_reason"):
                        yield {
                            "message": {"content": ""},
                            "done": True,
                            "model": chunk.get("model", payload["model"]),
                            "eval_count": completion_tokens,
                            "eval_duration": max(time.monotonic() - start, 1e-6) * 1e9,
                        }


def get_chat_client():
    """Factory used by chat_v2.py in place of `ollama.AsyncClient(...)`.
    Returns the real ollama client (unchanged behaviour) unless
    LLM_PROVIDER names a cloud provider (groq, cerebras, ...)."""
    if LLM_PROVIDER in _PROVIDER_ENV:
        return OpenAICompatibleAsyncClient()
    from ollama import AsyncClient
    ollama_host = os.getenv("OLLAMA_HOST", "")
    return AsyncClient(host=ollama_host) if ollama_host else AsyncClient()


def default_cloud_model() -> str:
    """The default model id for the active cloud provider, used by
    chat_v2.py when resolving the request's model default."""
    return _PROVIDER_ENV.get(LLM_PROVIDER, {}).get("model", "")


async def stream_cloud_narrative(
    prompt: str,
    options: Optional[Dict[str, Any]] = None,
    model: Optional[str] = None,
) -> AsyncIterator[str]:
    """SSE-formatted completion stream matching exactly the `data: ...`
    format main.py's Ollama-based narrative_stream() functions yield
    (including the same newline-escaping), so the frontend needs no changes.
    Used by /pm-report/, /bi-report/, /client-b-bi-report/ when
    LLM_PROVIDER names a cloud provider."""
    cfg = _active_provider_cfg()
    payload = {
        "model": model or cfg["model"],
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        **_options_to_openai(options),
    }
    try:
        async with httpx.AsyncClient(timeout=None) as http:
            async with http.stream(
                "POST", f"{cfg['base_url']}/chat/completions", headers=_headers(cfg), json=payload
            ) as resp:
                await _raise_with_body(resp)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[len("data:"):].strip()
                    if data_str == "[DONE]":
                        yield "data: [DONE]\n\n"
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    content = choices[0].get("delta", {}).get("content") or ""
                    if content:
                        yield f"data: {content.replace(chr(10), chr(92) + 'n')}\n\n"
    except Exception as exc:  # noqa: BLE001 - surface as an SSE error event, matching Ollama path
        yield f"data: [ERROR] {exc}\n\n"


# Backwards-compatible aliases (module was Groq-only before Cerebras support
# was added) — kept in case anything still imports the old names.
GroqAsyncClient = OpenAICompatibleAsyncClient
stream_groq_narrative = stream_cloud_narrative
