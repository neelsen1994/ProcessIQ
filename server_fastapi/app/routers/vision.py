"""
/vision/ — image-understanding chat endpoint backing the chatbot's
attach-image feature (see ki_frontend/src/components/ChatbotBox.jsx).

POST /vision/chat
    Multipart form: image (file), question (str, optional), language
    ("de"/"en", default "de"). Streams the same
    `data: {"type": "token"/"done"/"error", ...}` SSE envelope /chat/v2
    already produces, so the frontend reuses its existing streaming-read
    loop unchanged. See app/vlm_providers.py for the provider switch
    (VLM_PROVIDER=groq by default, ollama optional).
"""
from __future__ import annotations

import base64

from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.vlm_providers import stream_vision_chat

router = APIRouter(prefix="/vision", tags=["vision"])

_MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8MB


@router.post("/chat")
async def vision_chat(
    image: UploadFile,
    question: str = Form(""),
    language: str = Form("de"),
):
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Uploaded file must be an image.")

    image_bytes = await image.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")
    if len(image_bytes) > _MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 8MB size limit.")

    image_b64 = base64.b64encode(image_bytes).decode()

    async def event_stream():
        async for chunk in stream_vision_chat(image_b64, image.content_type, question, language):
            yield chunk

    return StreamingResponse(event_stream(), media_type="text/event-stream")
