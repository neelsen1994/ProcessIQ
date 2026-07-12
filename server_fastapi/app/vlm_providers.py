"""
VLM (vision-language model) provider layer backing the chatbot's image-attach
feature (POST /vision/chat, see app/routers/vision.py). Mirrors
llm_providers.py's structure: a VLM_PROVIDER env var switches between
providers, and every path streams the same
`data: {"type": "token"/"done"/"error", ...}` SSE envelope that
ChatbotBox.jsx already parses for /chat/v2 — so the frontend needed no new
parsing logic, only a new place to POST from when an image is attached.

Supported VLM_PROVIDER values:
  "groq"   (default) — free tier, no local download. OpenAI-compatible
             /chat/completions with multimodal image_url content parts.
             Reuses GROQ_API_KEY / GROQ_BASE_URL from llm_providers.py's
             .env if already set. Get a free key:
             https://console.groq.com/keys
  "ollama" — fully local/on-prem, no cloud dependency, but needs a
             vision-capable model pulled first (e.g.
             `ollama pull llama3.2-vision`) — the project's demo model
             (llama3.2:1b / kinchi-demo, see docker-compose.yml) is NOT
             vision-capable. Multi-GB download, so this is opt-in, not
             the default.

Env vars:
  VLM_PROVIDER     "groq" (default) or "ollama".
  GROQ_VLM_MODEL   vision-capable Groq model id — verify against
                    https://console.groq.com/docs/models, ids drift.
  OLLAMA_VLM_MODEL vision-capable Ollama model id (only used when
                    VLM_PROVIDER=ollama).
"""
from __future__ import annotations

import json
import os
from typing import AsyncIterator

import httpx

VLM_PROVIDER = os.getenv("VLM_PROVIDER", "groq").lower()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_VLM_MODEL = os.getenv("GROQ_VLM_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "")
OLLAMA_VLM_MODEL = os.getenv("OLLAMA_VLM_MODEL", "llama3.2-vision")

_SYSTEM_PROMPTS = {
    "de": (
        "Du bist ein hilfreicher Assistent, der Bilder im Kontext eines "
        "Process-Mining- und BI-Dashboards für ein KMU-ERP-System analysiert "
        "(z. B. Screenshots, Fotos von Dokumenten oder Diagrammen). "
        "Antworte klar, präzise und auf Deutsch."
    ),
    "en": (
        "You are a helpful assistant analyzing images in the context of a "
        "process-mining and BI dashboard for an SME ERP system (e.g. "
        "screenshots, photos of documents or diagrams). Answer clearly and "
        "concisely in English."
    ),
}

_DEFAULT_QUESTION = {
    "de": "Beschreibe dieses Bild und was darauf zu sehen ist.",
    "en": "Describe this image and what it shows.",
}


def _lang(language: str) -> str:
    code = (language or "de").lower()[:2]
    return code if code in _SYSTEM_PROMPTS else "de"


def _done_event(full_text: str) -> str:
    return "data: " + json.dumps(
        {
            "type": "done",
            "response_type": "text",
            "content": full_text,
            "data": None,
            "visualization_spec": None,
        }
    ) + "\n\n"


def _token_event(content: str) -> str:
    return f"data: {json.dumps({'type': 'token', 'content': content})}\n\n"


async def stream_vision_chat(
    image_b64: str,
    mime_type: str,
    question: str,
    language: str = "de",
) -> AsyncIterator[str]:
    """Entry point used by app/routers/vision.py. Dispatches to the active
    VLM_PROVIDER and yields SSE lines; any failure (missing API key, bad
    model id, network error, unknown provider) is caught and surfaced as a
    `type: error` SSE event rather than raising, matching chat_v2.py's
    established error-event convention."""
    try:
        if VLM_PROVIDER == "groq":
            async for event in _stream_groq(image_b64, mime_type, question, language):
                yield event
        elif VLM_PROVIDER == "ollama":
            async for event in _stream_ollama(image_b64, question, language):
                yield event
        else:
            raise RuntimeError(
                f"Unknown VLM_PROVIDER={VLM_PROVIDER!r}. Supported: 'groq', 'ollama'."
            )
    except Exception as exc:  # noqa: BLE001 - surfaced to the user as a chat bubble, not a 500
        yield f"data: {json.dumps({'type': 'error', 'content': str(exc)})}\n\n"


async def _stream_groq(
    image_b64: str, mime_type: str, question: str, language: str
) -> AsyncIterator[str]:
    if not GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Get a free key at https://console.groq.com/keys "
            "and set it in .env to use image analysis (VLM_PROVIDER=groq)."
        )
    lang = _lang(language)
    payload = {
        "model": GROQ_VLM_MODEL,
        "stream": True,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPTS[lang]},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question.strip() or _DEFAULT_QUESTION[lang]},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                ],
            },
        ],
    }
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    full_text = ""
    async with httpx.AsyncClient(timeout=120.0) as http:
        async with http.stream(
            "POST", f"{GROQ_BASE_URL}/chat/completions", headers=headers, json=payload
        ) as resp:
            if not resp.is_success:
                body = await resp.aread()
                try:
                    detail = json.loads(body).get("error", {}).get("message", body.decode(errors="replace"))
                except Exception:
                    detail = body.decode(errors="replace")
                raise RuntimeError(f"{resp.status_code} from Groq: {detail}")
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
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                content = choices[0].get("delta", {}).get("content") or ""
                if content:
                    full_text += content
                    yield _token_event(content)
    yield _done_event(full_text)


def _content_from_ollama_chunk(chunk) -> str:
    """Ollama's AsyncClient yields typed ChatResponse objects, not plain
    dicts, so attribute access is the primary path here (unlike
    llm_providers.py's OpenAICompatibleAsyncClient, which yields plain
    dicts and is consumed by chat_v2.py's dict-first helpers)."""
    if isinstance(chunk, dict):
        return chunk.get("message", {}).get("content", "") or ""
    msg = getattr(chunk, "message", None)
    return getattr(msg, "content", "") or ""


async def _stream_ollama(image_b64: str, question: str, language: str) -> AsyncIterator[str]:
    from ollama import AsyncClient

    lang = _lang(language)
    client = AsyncClient(host=OLLAMA_HOST) if OLLAMA_HOST else AsyncClient()
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPTS[lang]},
        {
            "role": "user",
            "content": question.strip() or _DEFAULT_QUESTION[lang],
            "images": [image_b64],
        },
    ]
    full_text = ""
    stream = await client.chat(model=OLLAMA_VLM_MODEL, messages=messages, stream=True)
    async for chunk in stream:
        content = _content_from_ollama_chunk(chunk)
        if content:
            full_text += content
            yield _token_event(content)
    yield _done_event(full_text)
