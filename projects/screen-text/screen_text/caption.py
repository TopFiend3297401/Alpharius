"""Caption a frame with a separate small vision model, for visuals that carry no text or DOM.

Optional, and model-agnostic: any OpenAI-compatible endpoint that accepts image_url content
(llama-server with --mmproj, on the CPU if the GPU is busy; LM Studio; a hub). Set
SCREEN_TEXT_CAPTION_URL (e.g. http://127.0.0.1:18493/v1) and optionally SCREEN_TEXT_CAPTION_MODEL.
Standard library only. The caption is the captioner's opinion, so the report labels it as such.
"""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.request

from PIL import Image

PROMPT = (
    "Describe this screenshot for someone who cannot see it. List every piece of visible text, "
    "the main shapes and their colours, and where each thing is (top-left, centre, bottom-right "
    "and so on). Say what kind of screen it is. Be factual and brief; do not guess at what is not shown."
)


class CaptionUnavailable(RuntimeError):
    pass


def caption(img: Image.Image, url: str | None = None, model: str | None = None,
            max_side: int = 1024, timeout: int = 180) -> str:
    url = url or os.environ.get("SCREEN_TEXT_CAPTION_URL")
    if not url:
        raise CaptionUnavailable("No captioner: set SCREEN_TEXT_CAPTION_URL to a vision model's /v1 endpoint.")
    im = img.convert("RGB")
    if max(im.size) > max_side:
        s = max_side / max(im.size)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    body = {
        "model": model or os.environ.get("SCREEN_TEXT_CAPTION_MODEL", "local"),
        "temperature": 0, "max_tokens": 350,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
            {"type": "text", "text": PROMPT}]}],
    }
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except Exception as e:
        raise CaptionUnavailable(f"The captioner at {url} did not answer: {type(e).__name__}: {e}") from e
    return (d["choices"][0]["message"].get("content") or "").strip()


def caption_text(img: Image.Image) -> str:
    return "A vision model's description (an opinion, not a measurement):\n" + caption(img)
